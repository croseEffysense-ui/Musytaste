"""Actions de jeu qui touchent aux données d'un joueur."""

import math
import random
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from musytaste import maitrise
from musytaste.booster import atteint_rarete_visee, bonus_pitie, tirer_booster
from musytaste.catalogue import Carte, cartes, lot_depuis_ecoutes
from musytaste.ecoutes import Ecoute, EcouteHistorique, ecoutes_valides


class BoosterDejaOuvert(Exception):
    pass


class CatalogueVide(Exception):
    pass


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


def maitrises(depot, joueur_id: str, entites: list, reglages: dict) -> dict[str, maitrise.Maitrise]:
    """Maîtrise des cartes du joueur et pré-maîtrise des cartes écoutées qu'il n'a pas encore."""
    return maitrise.calculer(depot.historique(joueur_id), entites, depot.obtentions(joueur_id), reglages)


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
) -> list[Carte]:
    """Tire le booster quotidien, l'enregistre et ajoute ses cartes à la collection.

    Applique la pitié du joueur, augmente le compteur de tirages de chaque carte et marque le
    « premier tirage » des cartes que personne n'avait encore tirées.
    Catalogue vide : lève CatalogueVide, et le booster du jour reste disponible.
    `ignorer_limite` sert uniquement aux outils de test de l'aperçu.
    """
    if not catalogue:
        raise CatalogueVide("Le catalogue est vide : il se construit avec les écoutes des joueurs.")
    if not ignorer_limite and not booster_quotidien_disponible(depot, joueur_id, maintenant, reglages):
        raise BoosterDejaOuvert("Booster quotidien déjà ouvert aujourd'hui.")
    bonus = bonus_pitie(boosters_sans_rarete_visee(depot, joueur_id, catalogue, reglages), reglages)
    tirees = tirer_booster("quotidien", catalogue, reglages, rng, bonus)
    depot.enregistrer_booster(joueur_id, "quotidien", [c.id for c in tirees], maintenant)
    for carte in tirees:
        depot.ajouter_carte(joueur_id, carte.id, exemplaires_max(reglages), maintenant)
    depot.compter_tirages([c.id for c in tirees])
    depot.marquer_premier_tirage([c.id for c in tirees], joueur_id, maintenant)
    return tirees
