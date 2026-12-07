"""Catalogue fictif pour la démo : noms inventés, aucune vraie donnée musicale."""

import random
from dataclasses import dataclass

MOTS_A = [
    "Néon", "Velours", "Cobalt", "Minuit", "Orage", "Satellite", "Lagune", "Ambre",
    "Écho", "Cristal", "Fauve", "Polaris", "Aurore", "Sirocco", "Vinyle", "Comète",
]
MOTS_B = [
    "Club", "Collectif", "Express", "Paradis", "Machine", "Rivage", "Station", "Boulevard",
    "Lumière", "Tempête", "Mirage", "Atlas", "Galaxie", "Tropique", "Pulsar", "Horizon",
]


@dataclass(frozen=True)
class Carte:
    id: str
    nom: str
    categorie: str
    categorie_label: str
    rarete: str


def catalogue_demo(reglages: dict, cartes_par_rarete: int = 6, graine: int = 2026) -> list[Carte]:
    """Génère toujours le même catalogue fictif, avec les catégories et raretés des réglages."""
    rng = random.Random(graine)
    cartes = []
    for categorie, info in reglages["categories"].items():
        for rarete in info["raretes"]:
            for i in range(cartes_par_rarete):
                nom = f"{rng.choice(MOTS_A)} {rng.choice(MOTS_B)}"
                cartes.append(Carte(f"{categorie}-{rarete}-{i}", nom, categorie, info["label"], rarete))
    return cartes
