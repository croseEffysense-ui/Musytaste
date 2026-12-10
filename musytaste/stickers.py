"""Stickers collés sur l'emballage des boosters (section 4.4 du document de conception).

Ici, seulement les données de chaque sticker (catégorie, nom, rareté, rotation) ; le dessin est fait
par l'interface (`composant_booster`), sans aucune image venue du web.

- Choix : au hasard dans le périmètre du booster, pondéré (`poids` : écoutes du joueur pour « Mon
  catalogue », compteur de tirages pour le catalogue commun), sans remise.
- Graine fixe pour un joueur, un jour et un type de booster : les mêmes stickers toute la journée,
  même quand la page est réaffichée. Le tirage du booster a son propre générateur : les stickers ne
  disent rien des cartes qui vont sortir.
- Masqués : les cartes que le joueur a écoutées sans les avoir (dont les « à obtenir », au nom caché
  partout ailleurs) gardent leur catégorie et leur rareté, mais leur nom devient « ??? ».
"""

import random
from dataclasses import dataclass
from datetime import date

from musytaste.catalogue import Carte
from musytaste.collection import MASQUE

# Affichage seulement : inclinaison maximale d'un sticker, d'un côté ou de l'autre.
ROTATION_MAX_DEGRES = 12


@dataclass(frozen=True)
class Sticker:
    categorie: str
    nom: str          # MASQUE pour une carte « à obtenir »
    rarete: str
    rotation: float   # degrés, entre -ROTATION_MAX_DEGRES et +ROTATION_MAX_DEGRES
    masque: bool = False


def graine_du_jour(joueur_id: str, jour: date, type_booster: str) -> str:
    return f"stickers:{joueur_id}:{jour.isoformat()}:{type_booster}"


def choisir(
    cartes: list[Carte], poids: dict[str, float], nombre: int, graine: str, masquees: set[str] = frozenset()
) -> list[Sticker]:
    """`nombre` stickers (moins s'il y a moins de cartes), pris parmi `cartes` selon `poids` (1 par défaut)."""
    rng = random.Random(graine)
    # Ordre fixe avant le hasard : le catalogue peut revenir de la base dans un autre ordre.
    candidats = sorted(cartes, key=lambda c: c.id)
    # Tirage pondéré sans remise : chaque carte reçoit la clé u^(1/poids), on garde les plus grandes.
    cles = {c.id: rng.random() ** (1 / max(poids.get(c.id, 1), 1e-9)) for c in candidats}
    choisies = sorted(candidats, key=lambda c: cles[c.id], reverse=True)[: max(nombre, 0)]
    return [
        Sticker(
            c.categorie,
            MASQUE if c.id in masquees else c.nom,
            c.rarete,
            round(rng.uniform(-ROTATION_MAX_DEGRES, ROTATION_MAX_DEGRES), 1),
            c.id in masquees,
        )
        for c in choisies
    ]
