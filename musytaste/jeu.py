"""Actions de jeu qui touchent aux données d'un joueur."""

import random
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from musytaste.booster import tirer_booster
from musytaste.catalogue import Carte, cartes, lot_depuis_ecoutes
from musytaste.ecoutes import Ecoute, ecoutes_valides


class BoosterDejaOuvert(Exception):
    pass


class CatalogueVide(Exception):
    pass


def importer_ecoutes(depot, joueur_id: str, ecoutes: list[Ecoute], reglages: dict, maintenant: datetime) -> int:
    """Ajoute au catalogue les artistes, albums et morceaux des écoutes valides.

    Un élément déjà présent n'est pas recréé : il garde son créateur. Rend le nombre d'éléments créés.
    """
    lot = lot_depuis_ecoutes(ecoutes_valides(ecoutes, reglages), reglages)
    return depot.enregistrer_lot(lot, joueur_id, maintenant) if lot else 0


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

    Marque aussi le « premier tirage » des cartes que personne n'avait encore tirées.
    Catalogue vide : lève CatalogueVide, et le booster du jour reste disponible.
    `ignorer_limite` sert uniquement aux outils de test de l'aperçu.
    """
    if not catalogue:
        raise CatalogueVide("Le catalogue est vide : il se construit avec les écoutes des joueurs.")
    if not ignorer_limite and not booster_quotidien_disponible(depot, joueur_id, maintenant, reglages):
        raise BoosterDejaOuvert("Booster quotidien déjà ouvert aujourd'hui.")
    tirees = tirer_booster("quotidien", catalogue, reglages, rng)
    depot.enregistrer_booster(joueur_id, "quotidien", [c.id for c in tirees], maintenant)
    for carte in tirees:
        depot.ajouter_carte(joueur_id, carte.id, exemplaires_max(reglages))
    depot.marquer_premier_tirage([c.id for c in tirees], joueur_id, maintenant)
    return tirees
