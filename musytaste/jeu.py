"""Actions de jeu qui touchent aux données d'un joueur."""

import random
from datetime import date, datetime
from zoneinfo import ZoneInfo

from musytaste.booster import tirer_booster
from musytaste.catalogue import Carte


class BoosterDejaOuvert(Exception):
    pass


def jour_de_jeu(moment: datetime, reglages: dict) -> date:
    """Le jour change à minuit dans le fuseau horaire du jeu, pas à minuit UTC."""
    return moment.astimezone(ZoneInfo(reglages["temps"]["fuseau_horaire"])).date()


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

    `ignorer_limite` sert uniquement aux outils de test de l'aperçu.
    """
    if not ignorer_limite and not booster_quotidien_disponible(depot, joueur_id, maintenant, reglages):
        raise BoosterDejaOuvert("Booster quotidien déjà ouvert aujourd'hui.")
    cartes = tirer_booster("quotidien", catalogue, reglages, rng)
    depot.enregistrer_booster(joueur_id, "quotidien", [c.id for c in cartes], maintenant)
    for carte in cartes:
        depot.ajouter_carte(joueur_id, carte.id, exemplaires_max(reglages))
    return cartes
