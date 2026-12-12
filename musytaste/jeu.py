"""Actions de jeu qui touchent aux données d'un joueur."""

import math
import random
import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from musytaste import booster_ecoute, collection, deblocages, maitrise, parcours, progression, recapitulatif, resistance, sessions, stickers, vinyles
from musytaste import pseudo as pseudos
from musytaste.admin import AccesRefuse, est_admin
from musytaste.booster import atteint_rarete_visee, bonus_pitie, tirer_booster
from musytaste.catalogue import Carte, cartes, cartes_d_une_ecoute, lot_depuis_ecoutes
from musytaste.booster_ecoute import BoosterEcoute
from musytaste.depot import PREFIXE_OFFERT, BoosterEnCours, ImportConcurrent  # noqa: F401 — BoosterEnCours : levée par le dépôt, attrapée par l'app
from musytaste.ecoutes import Ecoute, EcouteHistorique, absentes_de_l_historique, ecoutes_valides
from musytaste.stats_joueur import stat_joueur
from musytaste.suppression import Bilan, CarteRetiree, CompteAdministrateur  # noqa: F401 — CarteRetiree : levée par le dépôt


# Boosters horaires : le joueur en choisit UN par créneau de recharge. Les deux partagent la même clé de
# booster (`cle_du_creneau`) : la base refuse le second, même ouvert au même instant.
MON_CATALOGUE = "mon_catalogue"        # cartes que le joueur a écoutées
CATALOGUE_COMMUN = "catalogue_commun"  # tout le catalogue
TYPES_QUOTIDIENS = (MON_CATALOGUE, CATALOGUE_COMMUN)
ANCIEN_QUOTIDIEN = "quotidien"  # booster unique d'avant le choix : il compte encore pour son jour
ECOUTE = "ecoute"  # booster d'écoute : un par tranche d'écoute (musytaste.booster_ecoute), en plus des horaires
# Réglage technique, pas une règle de jeu : un import refait son calcul si un autre import du même joueur
# passe au même moment (deux onglets) ; au-delà, l'erreur remonte et l'import suivant reprendra.
TENTATIVES_IMPORT = 3
# Noms internes : « quotidien » et « du jour » (fonctions, clés des réglages, valeurs en base) désignent le
# booster horaire, son ancien nom. Ils restent tels quels pour l'instant (section 11 du document de conception).


class BoosterDejaOuvert(Exception):
    pass


class TypeDeBoosterInconnu(ValueError):
    pass


class CatalogueTropPetit(Exception):
    """« Mon catalogue » : le joueur n'a pas encore écouté assez de cartes du catalogue."""

    def __init__(self, ecoutees: int, minimum: int):
        super().__init__(f"{ecoutees} cartes écoutées sur les {minimum} nécessaires.")
        self.ecoutees = ecoutees
        self.minimum = minimum


class CatalogueVide(Exception):
    pass


class BoosterOuvert(list):
    """Les cartes tirées (une liste, comme avant), plus le booster enregistré, ses Vinyles, l'XP de
    ses cartes mise de côté (donnée quand le joueur les retourne) et les taps pour retourner chacune."""

    def __init__(self, cartes_tirees: list[Carte], booster_id: int | None = None,
                 mouvements: list[vinyles.MouvementVinyles] | None = None,
                 xp_reservee: list[progression.XPReservee] | None = None,
                 type_booster: str | None = None, hors_perimetre: set[int] | None = None,
                 premiers_tirages: list[str] | None = None, taps: list[int] | None = None):
        super().__init__(cartes_tirees)
        self.booster_id = booster_id
        self.vinyles = mouvements or []
        self.xp_reservee = xp_reservee or []
        self.type_booster = type_booster
        self.hors_perimetre = hors_perimetre or set()  # positions venues du repli, hors du périmètre
        self.premiers_tirages = set(premiers_tirages or ())  # cartes tirées pour la 1re fois du jeu ici
        self.taps = resistance.taps_par_position(taps, len(self))  # 1 pour un booster enregistré sans taps

    @property
    def total_vinyles(self) -> int:
        return sum(m.montant for m in self.vinyles)

    @property
    def xp_par_carte(self) -> list[int]:
        """XP que rapporte chaque carte quand on la retourne, dans l'ordre du booster."""
        return progression.xp_par_position(self.xp_reservee, len(self))

    @property
    def positions_premier_tirage(self) -> set[int]:
        """Cartes dont ce booster est le premier tirage du jeu (gommette « 1er »). Une carte sortie deux fois
        n'est marquée qu'à sa première position ; retirée plus tard, même par ce joueur, elle ne l'est plus."""
        premieres = {}
        for position, carte in enumerate(self):
            premieres.setdefault(carte.id, position)
        return {p for carte_id, p in premieres.items() if carte_id in self.premiers_tirages}

    @property
    def positions_nouvelles(self) -> set[int]:
        """Cartes qui entrent pour la première fois dans la collection (elles ont une XP de nouvelle carte)."""
        return {r.position for r in self.xp_reservee if r.gain.source == "nouvelle_carte"}


class BoosterDeDemo(list):
    """Booster de démo du visiteur : les cartes fictives et les taps pour retourner chacune, sans rien en base."""

    def __init__(self, cartes_tirees: list[Carte], taps: list[int] | None = None):
        super().__init__(cartes_tirees)
        self.taps = resistance.taps_par_position(taps, len(self))


def ouvrir_booster_demo(jeu_de_demo: list[Carte], reglages: dict, rng: random.Random) -> BoosterDeDemo:
    """Tire le booster de démo dans le jeu fictif (`demo.jeu_de_demo`), avec ses taps comme un vrai booster.
    Rien n'est lu ni écrit dans la base : ni XP, ni Vinyles, ni compteur de tirages, ni « premier tirage »."""
    tirees = tirer_booster("demo", jeu_de_demo, reglages, rng)
    return BoosterDeDemo(tirees, resistance.taps_du_booster(tirees, reglages, rng))


@dataclass(frozen=True)
class ResultatImport:
    elements_crees: int      # artistes, albums et morceaux entrés dans le catalogue
    ecoutes_ajoutees: int    # écoutes valides nouvelles dans l'historique du joueur
    ecoutes_ignorees: int = 0  # écoutes valides de morceaux nouveaux, pendant que la création de cartes est suspendue
    ecoutes_au_dela_du_plafond: int = 0  # écoutes qui auraient dépassé les cartes créées par jour du joueur
    cartes_obtenues: tuple[str, ...] = ()  # cartes créées par le joueur et reçues aussitôt dans sa collection
    boosters_ecoute_gagnes: int = 0   # boosters d'écoute gagnés grâce à ces écoutes


def creation_active(reglages: dict) -> bool:
    """Faux quand l'administrateur a suspendu la création de cartes (`catalogue.creation_cartes_active`)."""
    return bool(reglages["catalogue"]["creation_cartes_active"])


def importer_ecoutes(
    depot, joueur_id: str, ecoutes: list[Ecoute], reglages: dict, maintenant: datetime,
    rng: random.Random | None = None,
) -> ResultatImport:
    """Ajoute au catalogue les artistes, albums et morceaux des écoutes valides, puis garde ces
    écoutes dans l'historique du joueur (elles font monter la maîtrise).

    Un élément déjà présent n'est pas recréé : il garde son créateur. Une écoute déjà dans
    l'historique (même morceau, même fin) n'est pas comptée deux fois.
    `rng` tire la rareté des éléments nouveaux.

    Création de cartes suspendue par l'administrateur : rien n'entre dans le catalogue. Les écoutes des
    morceaux déjà présents sont gardées (maîtrise et pré-maîtrise continuent) ; celles des morceaux
    nouveaux sont ignorées, sans être gardées pour plus tard.

    Plafond (statistique `cartes_creees_par_jour`, section 6.6) : cartes créées par le joueur dans le jour
    de jeu. Écoute par écoute, en tout ou rien : une écoute dont les cartes nouvelles dépasseraient le plafond
    est ignorée (ni catalogue ni historique) ; elle sera reprise si la source la renvoie plus tard.
    Chance (statistique `chance_obtenir_creation_pct`) : chaque carte créée par le joueur entre aussitôt
    dans sa collection avec cette probabilité ; son XP de nouvelle carte vient de `synchroniser_xp`.
    Booster d'écoute : les minutes des écoutes gardées et les boosters gagnés sont enregistrés dans la même
    opération que ces écoutes (`enregistrer_avec_boosters`).
    """
    valides = ecoutes_valides(ecoutes, reglages)
    if not valides:
        return ResultatImport(0, 0)
    niveau = niveau_du_joueur(depot, joueur_id, reglages)
    if not creation_active(reglages):
        connus = {e.id for e in depot.entites_catalogue() if e.categorie == "morceau"}
        gardees = [e for e in valides if e.morceau.id in connus]
        ajoutees, gagnes = enregistrer_avec_boosters(
            depot, joueur_id, [EcouteHistorique.depuis(e) for e in gardees], niveau, reglages, maintenant
        )
        return ResultatImport(0, ajoutees, len(valides) - len(gardees), boosters_ecoute_gagnes=gagnes)
    rng = rng or random.Random()
    avant = depot.entites_catalogue()
    connues = {e.carte_id for e in avant}
    jour = jour_de_jeu(maintenant, reglages)
    place = stat_joueur("cartes_creees_par_jour", niveau, reglages) - sum(
        1 for e in avant if e.cree_par == joueur_id and e.cree_le is not None and jour_de_jeu(e.cree_le, reglages) == jour
    )
    acceptees, prevues = [], set()
    for e in valides:
        nouvelles = [c for c in cartes_d_une_ecoute(e) if c not in connues and c not in prevues]
        if len(nouvelles) <= place:
            acceptees.append(e)
            prevues.update(nouvelles)
            place -= len(nouvelles)
    crees = depot.enregistrer_lot(lot_depuis_ecoutes(acceptees, reglages, rng), joueur_id, maintenant) if acceptees else 0
    ajoutees, gagnes = enregistrer_avec_boosters(
        depot, joueur_id, [EcouteHistorique.depuis(e) for e in acceptees], niveau, reglages, maintenant
    )
    obtenues = obtenir_a_la_creation(depot, joueur_id, prevues, niveau, reglages, rng, maintenant) if crees else ()
    return ResultatImport(crees, ajoutees, 0, len(valides) - len(acceptees), obtenues, gagnes)


def enregistrer_avec_boosters(
    depot, joueur_id: str, ecoutes: list[EcouteHistorique], niveau: int, reglages: dict, maintenant: datetime,
) -> tuple[int, int]:
    """Garde les écoutes nouvelles et, si le booster d'écoute est débloqué, compte leurs minutes : tout est
    enregistré en une opération. Un autre import passé au même moment : le calcul est refait.
    Rend (écoutes ajoutées, boosters d'écoute gagnés)."""
    for tentative in range(TENTATIVES_IMPORT):
        etat = depot.etat_ecoute(joueur_id)
        historique = depot.historique(joueur_id)
        nouvelles = absentes_de_l_historique(ecoutes, historique)
        if not nouvelles:
            return 0, 0
        if deblocages.est_debloque("booster_ecoute", niveau, reglages):
            gains = booster_ecoute.calculer_gains(
                etat, nouvelles, historique, depot.boosters_ecoute(joueur_id), niveau, reglages
            )
        else:
            gains = booster_ecoute.Gains(etat, ())
        try:
            ajoutees = depot.enregistrer_ecoutes_et_boosters(
                joueur_id, nouvelles, maintenant, etat, gains.etat, list(gains.boosters)
            )
            return ajoutees, len(gains.boosters)
        except ImportConcurrent:
            if tentative == TENTATIVES_IMPORT - 1:
                raise
    return 0, 0


def obtenir_a_la_creation(
    depot, joueur_id: str, candidates: set[str], niveau: int, reglages: dict, rng: random.Random, maintenant: datetime,
) -> tuple[str, ...]:
    """Parmi `candidates`, les cartes que le joueur a vraiment créées (un autre joueur a pu les créer au même
    moment) : chacune entre dans sa collection avec la probabilité `chance_obtenir_creation_pct`."""
    chance = stat_joueur("chance_obtenir_creation_pct", niveau, reglages) / 100
    creees = sorted(e.carte_id for e in depot.entites_catalogue() if e.carte_id in candidates and e.cree_par == joueur_id)
    obtenues = tuple(c for c in creees if rng.random() < chance)
    for carte_id in obtenues:
        depot.ajouter_carte(joueur_id, carte_id, exemplaires_max(reglages), maintenant)
    return obtenues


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


def debut_du_creneau(moment: datetime, niveau: int, reglages: dict) -> datetime:
    """Début du créneau des boosters horaires qui contient `moment` : la journée du fuseau du jeu est découpée
    en créneaux de `recharge.boosters_du_jour` heures (statistique du joueur), à partir de minuit."""
    recharge = stat_joueur("recharge.boosters_du_jour", niveau, reglages)
    local = moment.astimezone(ZoneInfo(reglages["temps"]["fuseau_horaire"]))
    return datetime.combine(local.date(), time(local.hour - local.hour % recharge), local.tzinfo)


def cle_du_creneau(debut: datetime) -> str:
    """Clé commune aux deux boosters d'un créneau, unique par joueur en base : « quotidien:<jour> » pour le
    créneau de minuit (la clé d'un booster par jour), « quotidien:<jour>T<heure> » pour les suivants."""
    cle = f"quotidien:{debut.date().isoformat()}"
    return cle if debut.hour == 0 else f"{cle}T{debut.hour:02d}"


def creneaux_ouvrables(maintenant: datetime, niveau: int, reglages: dict) -> list[datetime]:
    """Les `reserve.boosters_du_jour` derniers créneaux (statistique du joueur), du plus ancien au courant."""
    reserve = stat_joueur("reserve.boosters_du_jour", niveau, reglages)
    creneaux = [debut_du_creneau(maintenant, niveau, reglages)]
    while len(creneaux) < reserve:  # le créneau d'avant : celui qui contient la minute précédente
        creneaux.insert(0, debut_du_creneau(creneaux[0] - timedelta(minutes=1), niveau, reglages))
    return creneaux


def boosters_du_jour_a_ouvrir(depot, joueur_id: str, maintenant: datetime, reglages: dict) -> list[str]:
    """Clés des créneaux de la réserve pas encore ouverts, du plus ancien au plus récent."""
    niveau = niveau_du_joueur(depot, joueur_id, reglages)
    cles = [cle_du_creneau(d) for d in creneaux_ouvrables(maintenant, niveau, reglages)]
    return [c for c in dict.fromkeys(cles) if depot.type_du_booster(joueur_id, c) is None]


def prochain_booster_quotidien(maintenant: datetime, niveau: int, reglages: dict) -> datetime:
    """Moment où le créneau suivant des boosters horaires commence (statistique `recharge.boosters_du_jour`)."""
    recharge = stat_joueur("recharge.boosters_du_jour", niveau, reglages)
    debut = debut_du_creneau(maintenant, niveau, reglages)
    jours, heure = divmod(debut.hour + recharge, 24)  # en heures locales : juste aux changements d'heure
    return datetime.combine(debut.date() + timedelta(days=jours), time(heure), debut.tzinfo)


def boosters_en_attente(
    depot, joueur_id: str, maintenant: datetime, reglages: dict, depuis: datetime | None = None,
) -> recapitulatif.BoostersPrets | None:
    """Ce qui attend le joueur dans la section Boosters (récapitulatif d'absence), ou None si les boosters
    horaires ne sont pas encore débloqués. `nouveaux` : un créneau prêt a commencé après `depuis`, ou un booster
    d'écoute a été gagné depuis.
    Quelques lectures en tout (une par créneau de la réserve), quel que soit le nombre de cartes."""
    niveau = niveau_du_joueur(depot, joueur_id, reglages)
    if not deblocages.est_debloque("booster_quotidien", niveau, reglages):
        return None
    prets = [d for d in creneaux_ouvrables(maintenant, niveau, reglages)
             if depot.type_du_booster(joueur_id, cle_du_creneau(d)) is None]
    prets = list({cle_du_creneau(d): d for d in prets}.values())
    ecoute, reserve_ecoute, gagnes = 0, 0, 0
    if deblocages.est_debloque("booster_ecoute", niveau, reglages):
        boosters = depot.boosters_ecoute(joueur_id)
        ecoute = sum(1 for b in boosters if not b.ouvert)
        reserve_ecoute = stat_joueur("reserve.ecoute", niveau, reglages)
        gagnes = sum(1 for b in boosters if depuis is not None and b.gagne_le is not None and b.gagne_le > depuis)
    return recapitulatif.BoostersPrets(
        len(prets),
        stat_joueur("reserve.boosters_du_jour", niveau, reglages),
        prochain_booster_quotidien(maintenant, niveau, reglages),
        len(depot.boosters_offerts(joueur_id)),
        depuis is not None and (any(d > depuis for d in prets) or gagnes > 0),
        ecoute, reserve_ecoute, gagnes,
    )


def choix_du_jour(depot, joueur_id: str, maintenant: datetime, reglages: dict) -> str | None:
    """Type du booster horaire ouvert dans le créneau courant, ou None s'il ne l'est pas encore.
    Lu par la clé du créneau : un booster offert ou un booster de test ne compte pas."""
    niveau = niveau_du_joueur(depot, joueur_id, reglages)
    return depot.type_du_booster(joueur_id, cle_du_creneau(debut_du_creneau(maintenant, niveau, reglages)))


def offrir_booster_a_tous(depot, joueur_id: str | None, admin_id: str | None, maintenant: datetime) -> int:
    """L'administrateur offre un booster horaire de plus à chaque joueur inscrit, sans changer leur
    booster horaire ni son compte à rebours. Rend le nombre de joueurs servis.
    Lève AccesRefuse pour tout autre joueur (la base vérifie aussi, avec sa table `administrateur`)."""
    if not est_admin(joueur_id, admin_id):
        raise AccesRefuse("Seul l'administrateur peut offrir un booster à tous les joueurs.")
    return depot.offrir_booster_a_tous(joueur_id, maintenant)


def offrir_booster(depot, admin_connecte: str | None, joueur_id: str, admin_id: str | None, maintenant: datetime) -> int:
    """L'administrateur offre un booster à un seul joueur (section « Joueurs » de l'onglet Administrateur) :
    le même booster offert que pour tous (section 4.1). Rend l'identifiant du don.
    Lève AccesRefuse pour tout autre joueur (la base vérifie aussi), JoueurInconnu si le joueur n'existe plus."""
    if not est_admin(admin_connecte, admin_id):
        raise AccesRefuse("Seul l'administrateur peut offrir un booster.")
    return depot.offrir_booster(admin_connecte, joueur_id, maintenant)


def boosters_ecoute_a_ouvrir(depot, joueur_id: str) -> list[BoosterEcoute]:
    """Boosters d'écoute gagnés et pas encore ouverts, du plus ancien au plus récent."""
    return [b for b in depot.boosters_ecoute(joueur_id) if not b.ouvert]


@dataclass(frozen=True)
class JaugeEcoute:
    """Ce que montre l'onglet « Écoute » : boosters prêts, réserve, minutes vers le prochain et blocage."""

    disponibles: int
    reserve: int
    minutes: int          # minutes acquises vers le prochain booster
    minutes_par_booster: int
    bloque: str | None    # "reserve" (réserve pleine), "jour" (plafond du jour atteint) ou None
    par_jour: int         # boosters d'écoute gagnés au plus par jour


def jauge_ecoute(depot, joueur_id: str, maintenant: datetime, reglages: dict) -> JaugeEcoute:
    niveau = niveau_du_joueur(depot, joueur_id, reglages)
    etat, boosters = depot.etat_ecoute(joueur_id), depot.boosters_ecoute(joueur_id)
    return JaugeEcoute(
        sum(1 for b in boosters if not b.ouvert),
        stat_joueur("reserve.ecoute", niveau, reglages),
        etat.secondes // 60,
        stat_joueur("recharge.ecoute", niveau, reglages),
        booster_ecoute.bloque(etat, boosters, niveau, maintenant, reglages),
        stat_joueur("boosters_par_jour.ecoute", niveau, reglages),
    )


def ouvrir_booster_ecoute(
    depot, joueur_id: str, catalogue: list[Carte], reglages: dict, rng: random.Random, maintenant: datetime,
    entites: list | None = None,
) -> BoosterOuvert:
    """Ouvre le plus ancien booster d'écoute gagné et pas encore ouvert (clé « ecoute:<numéro> »).

    Même ouverture que les boosters horaires (`ouvrir_booster_quotidien`) : nombre de cartes (statistique
    `cartes_par_booster.ecoute`), garanties, pitié, compteur de tirages, premier tirage, Vinyles, taps et XP
    des cartes mise de côté, en une seule opération. La réserve « Ton écoute » est faite des écoutes de la
    tranche qui a donné ce booster. XP du booster : `booster_ecoute.gain_xp_du_booster`. Il ne touche pas au
    booster horaire du créneau.
    Lève NiveauInsuffisant sous le niveau du booster d'écoute, CatalogueVide, BoosterDejaOuvert s'il n'y a
    rien à ouvrir, BoosterEnCours si une ouverture est déjà en cours.
    """
    niveau = niveau_du_joueur(depot, joueur_id, reglages)
    deblocages.exiger("booster_ecoute", niveau, reglages)
    if not catalogue:
        raise CatalogueVide("Le catalogue est vide : il se construit avec les écoutes des joueurs.")
    tous = depot.boosters_ecoute(joueur_id)
    a_ouvrir = [b for b in tous if not b.ouvert]
    if not a_ouvrir:
        raise BoosterDejaOuvert("Aucun booster d'écoute à ouvrir.")
    gagne = a_ouvrir[0]
    entites = entites if entites is not None else depot.entites_catalogue()
    ton_ecoute = booster_ecoute.perimetre_ton_ecoute(gagne, depot.historique(joueur_id), entites, reglages)
    pitie = bonus_pitie(boosters_sans_rarete_visee(depot, joueur_id, catalogue, reglages), reglages)
    tirees = tirer_booster(ECOUTE, catalogue, reglages, rng, pitie, None, niveau, ton_ecoute,
                           set(depot.collection(joueur_id)))
    maitrises_a_l_obtention = maitrises_une_fois_obtenues(depot, joueur_id, [c.id for c in tirees], entites,
                                                          reglages, maintenant)
    reservees = progression.gains_par_carte(
        [c.id for c in tirees], {c.id: c.rarete for c in tirees}, maitrises_a_l_obtention, reglages
    )
    bonus = vinyles.tirer_bonus(ECOUTE, reglages, rng)
    taps = resistance.taps_du_booster(tirees, reglages, rng)  # en dernier, comme les boosters horaires
    ouverture = depot.ouvrir_booster(
        joueur_id, ECOUTE, gagne.cle, [c.id for c in tirees], exemplaires_max(reglages),
        vinyles.valeurs_doublon(tirees, reglages), bonus, maintenant,
        booster_ecoute.gain_xp_du_booster(gagne, tous, reglages), reservees, taps,
    )
    if ouverture is None:
        raise BoosterDejaOuvert("Ce booster d'écoute a déjà été ouvert.")
    return BoosterOuvert(tirees, ouverture.booster_id, ouverture.mouvements, ouverture.xp_reservee, ECOUTE, set(),
                         ouverture.premiers_tirages, ouverture.taps)


def niveau_du_joueur(depot, joueur_id: str, reglages: dict) -> int:
    return progression.etat_niveau(depot.xp_joueur(joueur_id), reglages).niveau


def booster_quotidien_disponible(depot, joueur_id: str, maintenant: datetime, reglages: dict) -> bool:
    """Vrai s'il reste au moins un créneau de la réserve à ouvrir."""
    return bool(boosters_du_jour_a_ouvrir(depot, joueur_id, maintenant, reglages))


def perimetre_mon_catalogue(depot, joueur_id: str, catalogue: list[Carte], entites: list, reglages: dict) -> dict[str, int]:
    """Cartes du catalogue que le joueur a écoutées, avec leur nombre d'écoutes valides."""
    ecoutees = maitrise.cartes_ecoutees(depot.historique(joueur_id), entites, reglages)
    ids = {c.id for c in catalogue}
    return {carte_id: n for carte_id, n in ecoutees.items() if carte_id in ids}


def cartes_manquantes(perimetre: dict[str, int], reglages: dict) -> int:
    """Cartes écoutées qui manquent encore pour ouvrir « Mon catalogue » (0 : il peut s'ouvrir)."""
    return max(0, reglages["boosters"][MON_CATALOGUE]["cartes_min"] - len(perimetre))


def stickers_du_jour(
    type_booster: str, joueur_id: str, catalogue: list[Carte], perimetre: dict[str, int], possedees: dict,
    maitrises: dict, maintenant: datetime, reglages: dict,
) -> list[stickers.Sticker]:
    """Stickers de l'emballage : les cartes écoutées, pondérées par leurs écoutes (« Mon catalogue »), ou
    tout le catalogue, pondéré par le compteur de tirages.

    Masquées : les cartes « à obtenir » et toutes celles que le joueur a écoutées sans les avoir. Seules
    ses cartes et celles qu'il n'a jamais écoutées (l'écoute des autres) montrent leur nom.
    `perimetre` : cartes écoutées par le joueur (`perimetre_mon_catalogue`) ; `possedees` : sa collection."""
    masquees = collection.ids_a_obtenir(catalogue, possedees, maitrises) | (set(perimetre) - set(possedees))
    if type_booster == MON_CATALOGUE:
        cartes_du_perimetre, poids = [c for c in catalogue if c.id in perimetre], perimetre
    else:
        cartes_du_perimetre, poids = catalogue, {c.id: 1 + c.tirages for c in catalogue}
    graine = stickers.graine_du_jour(joueur_id, jour_de_jeu(maintenant, reglages), type_booster)
    return stickers.choisir(cartes_du_perimetre, poids, reglages["boosters"][type_booster]["stickers"], graine, masquees)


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
    entites: list | None = None,
    type_booster: str = CATALOGUE_COMMUN,
    offert: int | None = None,
) -> BoosterOuvert:
    """Tire le booster horaire choisi (`type_booster`), l'enregistre et ajoute ses cartes à la collection.

    Un seul des deux boosters horaires par créneau de recharge (statistique `recharge.boosters_du_jour`) ;
    le joueur ouvre le plus ancien des créneaux de sa réserve (`reserve.boosters_du_jour`) pas encore ouvert.
    Plus aucun créneau à ouvrir : lève BoosterDejaOuvert.
    « Mon catalogue » tire d'abord dans les cartes écoutées par le joueur (repli : `booster.reserve_de_repli`) ;
    s'il en a écouté moins que `cartes_min`, lève CatalogueTropPetit et rien n'est ouvert.

    Nombre de cartes : statistique du joueur (`cartes_par_booster`) à son niveau au moment de l'ouverture.
    Applique la pitié du joueur, augmente le compteur de tirages de chaque carte et marque le
    « premier tirage » des cartes que personne n'avait encore tirées.
    Tout est enregistré en une seule opération (`depot.ouvrir_booster`) : cartes, Vinyles (doublons
    et éventuel bonus), compteurs de tirages, premier tirage et XP. Une coupure ne peut donc pas en
    laisser une partie de côté, et un booster relancé ne rapporte rien de plus.
    Un seul booster à la fois par joueur : lève BoosterEnCours si une ouverture est déjà en cours.
    Taps (section 4.5) : le nombre de taps pour retourner chaque carte est tiré ici, après tout le reste
    (même graine, mêmes cartes et mêmes Vinyles qu'avant), et enregistré dans la même opération.
    XP : celle du booster horaire (une fois par jour) est donnée tout de suite. Celle de chaque carte
    (nouvelle carte et, si `entites` est fourni, paliers de maîtrise atteints dès l'obtention) est mise
    de côté dans la même opération : elle est donnée quand le joueur retourne la carte
    (`crediter_cartes_retournees`), ou plus tard s'il ne la retourne pas (`crediter_xp_en_attente`).
    Sans `entites`, les paliers atteints à l'obtention sont donnés par `synchroniser_xp`.
    Catalogue vide : lève CatalogueVide, et le booster horaire reste disponible.
    Sous le niveau du booster horaire (`deblocages`), lève deblocages.NiveauInsuffisant et rien n'est ouvert ;
    un booster offert et un booster de test (`ignorer_limite`) s'ouvrent à tout niveau.
    `ignorer_limite` sert uniquement aux outils de test de l'aperçu.
    `offert` : identifiant d'un booster offert par l'administrateur (`depot.boosters_offerts`). Il s'ouvre
    en plus du booster horaire, sans le consommer ni changer son compte à rebours, et sans l'XP du booster
    horaire ; ouvert une fois seulement (BoosterDejaOuvert ensuite).
    """
    if type_booster not in TYPES_QUOTIDIENS:
        raise TypeDeBoosterInconnu(f"Booster horaire inconnu : {type_booster!r}.")
    niveau = niveau_du_joueur(depot, joueur_id, reglages)  # donne aussi le nombre de cartes (statistique du joueur)
    if offert is None and not ignorer_limite:
        deblocages.exiger("booster_quotidien", niveau, reglages)
    if not catalogue:
        raise CatalogueVide("Le catalogue est vide : il se construit avec les écoutes des joueurs.")
    if offert is not None and offert not in depot.boosters_offerts(joueur_id):
        raise BoosterDejaOuvert("Ce booster offert a déjà été ouvert.")
    a_ouvrir = [] if offert is not None or ignorer_limite else boosters_du_jour_a_ouvrir(depot, joueur_id, maintenant, reglages)
    if offert is None and not ignorer_limite and not a_ouvrir:
        raise BoosterDejaOuvert("Booster horaire déjà ouvert pour ce créneau.")
    perimetre = None
    if type_booster == MON_CATALOGUE:
        ecoutees = perimetre_mon_catalogue(
            depot, joueur_id, catalogue, entites if entites is not None else depot.entites_catalogue(), reglages
        )
        if cartes_manquantes(ecoutees, reglages):
            raise CatalogueTropPetit(len(ecoutees), reglages["boosters"][MON_CATALOGUE]["cartes_min"])
        perimetre = set(ecoutees)
    pitie = bonus_pitie(boosters_sans_rarete_visee(depot, joueur_id, catalogue, reglages), reglages)
    tirees = tirer_booster(type_booster, catalogue, reglages, rng, pitie, perimetre, niveau)
    # Clé du booster : celle du créneau, la même pour les deux boosters horaires ; chaque booster de test est distinct.
    # Booster offert : sa propre clé (une ouverture par don).
    if offert is not None:
        cle = f"{PREFIXE_OFFERT}{offert}"
    else:
        cle = f"apercu:{uuid.uuid4()}" if ignorer_limite else a_ouvrir[0]
    maitrises_a_l_obtention = (
        maitrises_une_fois_obtenues(depot, joueur_id, [c.id for c in tirees], entites, reglages, maintenant)
        if entites is not None else {}
    )
    reservees = progression.gains_par_carte(
        [c.id for c in tirees], {c.id: c.rarete for c in tirees}, maitrises_a_l_obtention, reglages
    )
    gains = [] if ignorer_limite or offert is not None else [progression.gain_booster_quotidien(jour_de_jeu(maintenant, reglages), reglages)]
    bonus = vinyles.tirer_bonus(type_booster, reglages, rng)
    taps = resistance.taps_du_booster(tirees, reglages, rng)  # en dernier : ne décale aucun autre tirage
    ouverture = depot.ouvrir_booster(
        joueur_id, type_booster, cle, [c.id for c in tirees], exemplaires_max(reglages),
        vinyles.valeurs_doublon(tirees, reglages), bonus, maintenant, gains, reservees, taps,
    )
    if ouverture is None:
        raise BoosterDejaOuvert("Ce booster offert a déjà été ouvert." if offert is not None
                                else "Booster horaire déjà ouvert pour ce créneau.")
    hors = {i for i, c in enumerate(tirees) if perimetre is not None and c.id not in perimetre}
    return BoosterOuvert(tirees, ouverture.booster_id, ouverture.mouvements, ouverture.xp_reservee, type_booster, hors,
                         ouverture.premiers_tirages, ouverture.taps)


def maitrises_une_fois_obtenues(
    depot, joueur_id: str, carte_ids: list[str], entites: list, reglages: dict, maintenant: datetime,
) -> dict[str, maitrise.Maitrise]:
    """Maîtrise de ces cartes telle qu'elle sera après le booster : une carte pas encore possédée est
    obtenue `maintenant`, avec sa pré-maîtrise (plafonnée). Sert à mettre de côté l'XP de ses paliers."""
    obtentions = depot.obtentions(joueur_id)
    for carte_id in carte_ids:
        obtentions.setdefault(carte_id, maintenant)
    toutes = maitrise.calculer(depot.historique(joueur_id), entites, obtentions, reglages)
    return {c: toutes[c] for c in carte_ids if c in toutes}


def positions_valides(positions) -> list[int]:
    """Positions de cartes envoyées par l'interface : seuls les entiers positifs sont gardés, sans doublon."""
    if not isinstance(positions, (list, tuple, set)):
        return []
    return sorted({p for p in positions if isinstance(p, int) and not isinstance(p, bool) and p >= 0})


def crediter_cartes_retournees(
    depot, joueur_id: str, booster_id: int, positions, maintenant: datetime,
) -> int:
    """Le joueur a retourné ces cartes du booster : leur XP mise de côté à l'ouverture lui est donnée.

    Seules des positions viennent de l'interface, jamais des montants : ils sont lus dans la réserve.
    Une carte déjà créditée, ou une position qui n'existe pas, ne rapporte rien. Rend l'XP totale.
    """
    positions = positions_valides(positions)
    if not positions:
        return depot.xp_joueur(joueur_id)
    return depot.crediter_xp_reservee(joueur_id, booster_id, positions, maintenant)


def crediter_xp_en_attente(depot, joueur_id: str, maintenant: datetime, sauf_booster: int | None = None) -> int:
    """Donne l'XP des cartes jamais retournées (page rechargée, app fermée, autre booster ouvert…), sauf
    celle du booster encore affiché (`sauf_booster`), que le joueur peut toujours retourner.

    Rend l'XP ainsi donnée (0 s'il n'y avait rien en attente)."""
    attente = [r for r in depot.xp_reservee(joueur_id) if r.booster_id != sauf_booster]
    for booster_id in sorted({r.booster_id for r in attente}):
        depot.crediter_xp_reservee(joueur_id, booster_id, None, maintenant)
    return sum(r.gain.montant for r in attente)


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
    # L'XP des cartes pas encore retournées est déjà de côté : elle arrivera au retournement.
    deja |= {r.gain.cle for r in depot.xp_reservee(joueur_id)}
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


# --- Parcours d'arrivée (section 6.5 du document de conception) ---


def avancer_parcours(depot, joueur_id: str, evenement: str) -> str:
    """Applique l'événement à l'étape du joueur et l'enregistre si elle change. Rend la nouvelle étape.

    Rejouer l'événement ne change rien : si l'enregistrement de l'étape échoue après un gain (coupure),
    le joueur refait simplement le geste (fenêtre rouverte, booster suivant) sans rien gagner deux fois."""
    etape = depot.etape_parcours(joueur_id)
    suivante = parcours.avancer(etape, evenement)
    if suivante != etape:
        depot.fixer_etape_parcours(joueur_id, suivante)
    return suivante


def terminer_tutoriel(depot, joueur_id: str, reglages: dict, maintenant: datetime) -> tuple[int, int]:
    """Fenêtre explicative fermée : XP de tutoriel (une seule fois, clé unique) et étape suivante.
    Rend (XP avant, XP après) : égales si l'XP avait déjà été donnée."""
    avant = depot.xp_joueur(joueur_id)
    apres = depot.gagner_xp(joueur_id, [progression.gain_tutoriel(reglages)], maintenant)
    avancer_parcours(depot, joueur_id, parcours.FENETRE_FERMEE)
    return avant, apres


def rattraper_xp_tutoriel(depot, joueur_id: str, reglages: dict, maintenant: datetime) -> int:
    """Donne l'XP de tutoriel à un joueur qui a passé la fenêtre explicative sans la recevoir (joueurs placés
    à l'étape finale par la migration du parcours) : sans elle, il resterait sous le niveau du booster
    horaire. Une seule fois (clé unique). Rend l'XP totale."""
    if parcours.rang(depot.etape_parcours(joueur_id)) < parcours.rang(parcours.CARTE_EXPLIQUEE):
        return depot.xp_joueur(joueur_id)
    return depot.gagner_xp(joueur_id, [progression.gain_tutoriel(reglages)], maintenant)


def joueur_depuis_spotify(depot, spotify_id: str, nom: str | None) -> str:
    """Joueur lié à ce compte Spotify : retrouvé s'il existe, créé à sa première connexion (étape
    « compte validé » du parcours). Un compte Spotify = un joueur, même si la connexion est refaite.

    Pas de demande de compte : pendant la phase de test, seuls les comptes Spotify ajoutés par
    l'administrateur chez Spotify (User Management) passent la connexion ; les autres sont refusés par
    Spotify avant d'arriver ici (`spotify.ErreurSpotify`)."""
    return depot.joueur_par_spotify(spotify_id, nom)  # met aussi le nom à jour


def supprimer_mon_compte(
    depot, joueur_id: str, jeton_session: str | None, confirmation: str, admin_id: str | None, maintenant: datetime
) -> Bilan:
    """Le joueur connecté supprime son compte (section 7.3). `jeton_session` : le jeton de son cookie ;
    la base vérifie qu'il ouvre une session valide de ce joueur. `confirmation` : son pseudo, tapé.

    Lève CompteAdministrateur pour l'administrateur désigné (secret ADMIN_JOUEUR_ID), AccesRefuse sans
    session, et les refus du dépôt (session d'un autre, confirmation incorrecte, booster en cours)."""
    if est_admin(joueur_id, admin_id):
        raise CompteAdministrateur("Le compte administrateur ne peut pas être supprimé.")
    if not jeton_session:
        raise AccesRefuse("Session invalide : seul le joueur connecté peut supprimer son compte.")
    return depot.supprimer_compte(joueur_id, sessions.empreinte(jeton_session), confirmation, maintenant)


def supprimer_un_joueur(
    depot, admin_connecte: str | None, joueur_id: str, confirmation: str, admin_id: str | None, maintenant: datetime
) -> Bilan:
    """L'administrateur supprime un joueur (section « Joueurs » de l'onglet Administrateur), avec les mêmes
    règles que pour le joueur lui-même. `confirmation` : le pseudo du joueur, tapé.

    Lève AccesRefuse si `admin_connecte` n'est pas l'administrateur, CompteAdministrateur s'il vise son
    propre compte ; la base vérifie aussi les deux."""
    if not est_admin(admin_connecte, admin_id):
        raise AccesRefuse("Ce joueur n'est pas l'administrateur des réglages.")
    if joueur_id == admin_connecte:
        raise CompteAdministrateur("Le compte administrateur ne peut pas être supprimé.")
    return depot.supprimer_joueur_par_admin(admin_connecte, joueur_id, confirmation, maintenant)


def placer_dans_le_parcours(depot, joueur_id: str, etape: str, reglages: dict, maintenant: datetime) -> None:
    """Outil d'aperçu : place le joueur à cette étape (ou le remet au début, étape « compte validé »).
    À partir de l'étape « carte expliquée », l'XP de tutoriel est donnée si elle ne l'a pas été, sinon le
    booster resterait verrouillé ; remis au début, le joueur ne la reçoit pas une seconde fois."""
    if parcours.rang(etape) >= parcours.rang(parcours.CARTE_EXPLIQUEE):
        depot.gagner_xp(joueur_id, [progression.gain_tutoriel(reglages)], maintenant)
    depot.fixer_etape_parcours(joueur_id, etape)
