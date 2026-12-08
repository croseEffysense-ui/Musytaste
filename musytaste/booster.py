"""Tirage d'un booster : une rareté par emplacement, puis une carte de cette rareté.

Démo : les réserves liées à l'écoute (Ton écoute, Affinité, Écoute ami, Découverte)
ne sont pas encore branchées ; la carte est tirée dans tout le catalogue dynamique.

Repli : si le catalogue n'a aucune carte de la rareté tirée, la carte est tirée dans tout
le catalogue. Un catalogue vide donne un booster vide.
"""

import random

from musytaste.catalogue import Carte


def taux_emplacement(emplacement: dict, reglages: dict) -> dict:
    taux = emplacement["taux"]
    return reglages["raretes"]["taux_standard"] if taux == "standard" else taux


def tirer_rarete(taux: dict, rng: random.Random) -> str:
    raretes = list(taux)
    return rng.choices(raretes, weights=[taux[r] for r in raretes], k=1)[0]


def tirer_booster(type_booster: str, catalogue: list[Carte], reglages: dict, rng: random.Random) -> list[Carte]:
    if not catalogue:
        return []
    par_rarete: dict[str, list[Carte]] = {}
    for carte in catalogue:
        par_rarete.setdefault(carte.rarete, []).append(carte)

    cartes = []
    for emplacement in reglages["boosters"][type_booster]["emplacements"]:
        rarete = tirer_rarete(taux_emplacement(emplacement, reglages), rng)
        cartes.append(rng.choice(par_rarete.get(rarete) or catalogue))
    return cartes
