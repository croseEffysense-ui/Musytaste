"""Actions de jeu qui touchent aux données d'un joueur."""

import math
import random
import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from musytaste import maitrise, progression, vinyles
from musytaste import pseudo as pseudos
from musytaste.booster import atteint_rarete_visee, bonus_pitie, tirer_booster
from musytaste.catalogue import Carte, cartes, lot_depuis_ecoutes
from musytaste.depot import BoosterEnCours  # noqa: F401 — levée par le dépôt, attrapée par l'app
from musytaste.ecoutes import Ecoute, EcouteHistorique, ecoutes_valides


class BoosterDejaOuvert(Exception):
    pass


class CatalogueVide(Exception):
    pass


class BoosterOuvert(list):
    """Les cartes tirées (une liste, comme avant), plus le booster enregistré et ses Vinyles."""

    def __init__(self, cartes_tirees: list[Carte], booster_id: int | None = None,
                 mouvements: list[vinyles.MouvementVinyles] | None = None):
        super().__init__(cartes_tirees)
        self.booster_id = booster_id
        self.vinyles = mouvements or []

    @property
    def total_vinyles(self) -> int:
        return sum(m.montant for m in self.vinyles)


@dataclass(frozen=True)
class ResultatImport:
    elements_crees: int      # artistes, albums et morceaux entrés dans le catalogue
    ecoutes_ajoutees: int    # écoutes valides nouvelles dans l'historique du joueur


def importer_ecoutes(
    depot, joueur_id: str, ecoutes: list[Ecoute], reglages: dict, maintenant: datetime,
    rng: random.Random | None = None,
) -> ResultatImport:
    """Ajoute au catalogue les artistes, albums et morceaux des écoutes valides, puis garde ces
    écoutes dans l'historique du joueur (elles font monter la maîtrise).

    Un élément déjà présent n'est pas recréé : il garde son créateur. Une écoute déjà dans
    l'historique (même morceau, même fin) n'est pas comptée deux fois.
    `rng` tire la rareté des éléments nouveaux.
    """
    valides = ecoutes_valides(ecoutes, reglages)
    if not valides:
        return ResultatImport(0, 0)
    crees = depot.enregistrer_lot(lot_depuis_ecoutes(valides, reglages, rng), joueur_id, maintenant)
    ajoutees = depot.enregistrer_ecoutes(joueur_id, [EcouteHistorique.depuis(e) for e in valides])
    return ResultatImport(crees, ajoutees)


def import_spotify_du(dernier_import: datetime | None, maintenant: datetime, reglages: dict) -> bool:
    """Les écoutes Spotify sont réimportées à chaque visite, au plus toutes les `import_intervalle_minutes`."""
    intervalle = timedelta(minutes=reglages["catalogue"]["import_intervalle_minutes"])
    return dernier_import is None or maintenant - dernier_import >= intervalle


def maitrises(
    depot, joueur_id: str, entites: list, reglages: dict, obtentions: dict[str, datetime] | None = None,
) -> dict[str, maitrise.Maitrise]:
    """Maîtrise des cartes du joueur et pré-maîtrise des cartes écoutées qu'il n'a pas encore."""
    if obtentions is None:  # l'appelant peut les passer s'il a déjà lu la collection
        obtentions = depot.obtentions(joueur_id)
    return maitrise.calculer(depot.historique(joueur_id), entites, obtentions, reglages)


def catalogue_du_jeu(depot, reglages: dict) -> list[Carte]:
    return cartes(depot.entites_catalogue(), reglages)


def jour_de_jeu(moment: datetime, reglages: dict) -> date:
    """Le jour change à minuit dans le fuseau horaire du jeu, pas à minuit UTC."""
    return moment.astimezone(ZoneInfo(reglages["temps"]["fuseau_horaire"])).date()


def prochain_booster_quotidien(maintenant: datetime, reglages: dict) -> datetime:
    """Moment où le booster quotidien suivant devient disponible : le prochain minuit du fuseau du jeu."""
    lendemain = jour_de_jeu(maintenant, reglages) + timedelta(days=1)
    return datetime.combine(lendemain, time(0), ZoneInfo(reglages["temps"]["fuseau_horaire"]))


def booster_quotidien_disponible(depot, joueur_id: str, maintenant: datetime, reglages: dict) -> bool:
    dernier = depot.dernier_booster(joueur_id, "quotidien")
    return dernier is None or jour_de_jeu(dernier, reglages) < jour_de_jeu(maintenant, reglages)


def exemplaires_max(reglages: dict) -> int:
    return 1 + reglages["doublons"]["stock_max_par_carte"]


def boosters_sans_rarete_visee(depot, joueur_id: str, catalogue: list[Carte], reglages: dict) -> int:
    """Nombre de boosters consécutifs (les plus récents, tous types) sans carte de la rareté visée par la pitié.

    Recalculé à partir des boosters enregistrés : rien de plus à stocker. On ne lit que les boosters
    utiles : au-delà de `max_pct / pas_pct`, le bonus est déjà plafonné.
    """
    conf = reglages["tirage"]["pitie"]
    utiles = math.ceil(conf["max_pct"] / conf["pas_pct"])
    raretes = {c.id: c.rarete for c in catalogue}
    n = 0
    for cartes_booster in depot.derniers_boosters(joueur_id, utiles):
        if any(c in raretes and atteint_rarete_visee(raretes[c], reglages) for c in cartes_booster):
            break
        n += 1
    return n


def ouvrir_booster_quotidien(
    depot,
    joueur_id: str,
    catalogue: list[Carte],
    reglages: dict,
    rng: random.Random,
    maintenant: datetime,
    ignorer_limite: bool = False,
) -> BoosterOuvert:
    """Tire le booster quotidien, l'enregistre et ajoute ses cartes à la collection.

    Applique la pitié du joueur, augmente le compteur de tirages de chaque carte et marque le
    « premier tirage » des cartes que personne n'avait encore tirées.
    Tout est enregistré en une seule opération (`depot.ouvrir_booster`) : cartes, Vinyles (doublons
    et éventuel bonus), compteurs de tirages, premier tirage et XP. Une coupure ne peut donc pas en
    laisser une partie de côté, et un booster relancé ne rapporte rien de plus.
    Un seul booster à la fois par joueur : lève BoosterEnCours si une ouverture est déjà en cours.
    XP : celle du booster du jour (une fois par jour) et celle des cartes nouvelles. Les paliers de
    maîtrise atteints à l'obtention sont donnés par `synchroniser_xp`.
    Catalogue vide : lève CatalogueVide, et le booster du jour reste disponible.
    `ignorer_limite` sert uniquement aux outils de test de l'aperçu.
    """
    if not catalogue:
        raise CatalogueVide("Le catalogue est vide : il se construit avec les écoutes des joueurs.")
    if not ignorer_limite and not booster_quotidien_disponible(depot, joueur_id, maintenant, reglages):
        raise BoosterDejaOuvert("Booster quotidien déjà ouvert aujourd'hui.")
    pitie = bonus_pitie(boosters_sans_rarete_visee(depot, joueur_id, catalogue, reglages), reglages)
    tirees = tirer_booster("quotidien", catalogue, reglages, rng, pitie)
    # Clé du booster : un seul booster du jour par jour de jeu ; chaque booster de test est distinct.
    cle = f"apercu:{uuid.uuid4()}" if ignorer_limite else f"quotidien:{jour_de_jeu(maintenant, reglages).isoformat()}"
    gains = progression.gains_nouvelles_cartes({c.id: c.rarete for c in tirees}, reglages)
    if not ignorer_limite:
        gains.append(progression.gain_booster_quotidien(jour_de_jeu(maintenant, reglages), reglages))
    ouverture = depot.ouvrir_booster(
        joueur_id, "quotidien", cle, [c.id for c in tirees], exemplaires_max(reglages),
        vinyles.valeurs_doublon(tirees, reglages), vinyles.tirer_bonus("quotidien", reglages, rng), maintenant,
        gains,
    )
    if ouverture is None:
        raise BoosterDejaOuvert("Booster quotidien déjà ouvert aujourd'hui.")
    return BoosterOuvert(tirees, ouverture.booster_id, ouverture.mouvements)


def depenser_vinyles(depot, joueur_id: str, montant: int, source: str, cle: str, maintenant: datetime) -> int:
    """Débite `montant` Vinyles (pour la fabrication, plus tard). Rend le nouveau solde.

    `cle` identifie la dépense : relancée, elle n'est pas débitée deux fois.
    Lève SoldeInsuffisant si le joueur n'a pas assez de Vinyles : rien n'est débité.
    """
    return depot.mouvementer_vinyles(joueur_id, [vinyles.mouvement_depense(montant, source, cle)], maintenant)


def crediter_vinyles_apercu(depot, joueur_id: str, montant: int, maintenant: datetime) -> int:
    """Outil d'aperçu : ajoute (ou retire) des Vinyles, sans jamais passer sous zéro. Rend le solde."""
    return depot.mouvementer_vinyles(joueur_id, [vinyles.mouvement_apercu(montant)], maintenant)


def fixer_vinyles_apercu(depot, joueur_id: str, cible: int, maintenant: datetime) -> int:
    """Outil d'aperçu : amène le solde à `cible`, par un mouvement gardé dans le journal. Rend le solde."""
    ecart = vinyles.ecart_pour_fixer(depot.vinyles_joueur(joueur_id), cible)
    return crediter_vinyles_apercu(depot, joueur_id, ecart, maintenant) if ecart else cible


def synchroniser_xp(
    depot, joueur_id: str, entites: list, reglages: dict, maintenant: datetime,
    maitrises_joueur: dict[str, maitrise.Maitrise] | None = None,
) -> int:
    """Donne l'XP des cartes possédées et des paliers de maîtrise atteints qui n'a pas encore été donnée.

    À appeler quand la collection ou la maîtrise a pu changer (connexion, import d'écoutes, booster).
    Rattrape aussi les joueurs qui avaient des cartes avant l'arrivée de l'XP.
    `maitrises_joueur` évite de recalculer la maîtrise si l'appelant l'a déjà. Rend l'XP totale.
    """
    raretes = {e.carte_id: e.rarete for e in entites}
    if maitrises_joueur is None:
        maitrises_joueur = maitrises(depot, joueur_id, entites, reglages)
    possedees = {c: raretes[c] for c in depot.collection(joueur_id) if c in raretes}
    deja = {gain.cle for gain, _ in depot.journal_xp(joueur_id)}
    gains = progression.gains_nouvelles_cartes(possedees, reglages) + progression.gains_paliers(maitrises_joueur, reglages)
    manquants = [g for g in gains if g.cle not in deja]
    if not manquants:
        return depot.xp_joueur(joueur_id)
    return depot.gagner_xp(joueur_id, manquants, maintenant)


def choisir_pseudo(depot, joueur_id: str, texte: str, reglages: dict) -> str:
    """Enregistre le pseudo du joueur. Lève PseudoInvalide (message à afficher) ou PseudoPris."""
    pseudo = pseudos.nettoyer(texte)
    if raison := pseudos.erreur(pseudo, reglages):
        raise pseudos.PseudoInvalide(raison)
    if depot.pseudo_pris(pseudo, sauf=joueur_id):
        raise pseudos.PseudoPris(f"« {pseudo} » est déjà pris.")
    depot.definir_pseudo(joueur_id, pseudo)  # lève aussi PseudoPris si un autre joueur vient de le prendre
    return pseudo


def suggerer_pseudo(depot, joueur_id: str, nom: str | None, reglages: dict) -> str:
    return pseudos.suggerer(nom, lambda p: depot.pseudo_pris(p, sauf=joueur_id), reglages)


def donner_pseudo_par_defaut(depot, joueur_id: str, nom: str | None, reglages: dict) -> str | None:
    """Joueur sans pseudo (nouveau, ou inscrit avant les pseudos) : il reçoit son nom sur la plateforme
    d'écoute liée, sans les caractères refusés et rendu unique par un numéro. Rend ce pseudo, ou None
    si le joueur en avait déjà un."""
    if depot.pseudo_joueur(joueur_id):
        return None
    pseudo = suggerer_pseudo(depot, joueur_id, nom, reglages)
    depot.definir_pseudo(joueur_id, pseudo)
    return pseudo
