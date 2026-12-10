"""Jeu de démonstration fictif (section 6.5 du document de conception).

Sert au booster de démo du visiteur, aux cartes d'exemple de « À obtenir » quand le joueur n'a encore
aucune écoute, et à la carte annotée de la fenêtre explicative. Noms inventés, toujours les mêmes
(graine fixe) ; rien n'est lu ni écrit dans la base : ces cartes ne sont pas dans le catalogue.
"""

import random
from dataclasses import dataclass
from datetime import date

from musytaste.catalogue import CATEGORIES_DYNAMIQUES, Carte, id_carte
from musytaste import stickers
from musytaste.collection import CarteInconnue, masquer, progression_maitrise
from musytaste.ecoutes import MOTS_A, MOTS_B
from musytaste.maitrise import Maitrise, seuils

PREFIXE = "demo"  # identifiants « artiste:demo:… » : jamais ceux du catalogue (spotify:…, sim:…)


def _nom(rng: random.Random) -> str:
    return f"{rng.choice(MOTS_A)} {rng.choice(MOTS_B)}"


def jeu_de_demo(reglages: dict) -> list[Carte]:
    """Les cartes du booster de démo : `parcours.demo.cartes_par_rarete` cartes de chaque rareté,
    artistes, albums et morceaux à tour de rôle."""
    conf = reglages["parcours"]["demo"]
    rng = random.Random(conf["graine"])
    artistes = [_nom(rng) for _ in range(conf["artistes"])]
    cartes, numero = [], 0
    for rarete in reglages["raretes"]["ordre"]:
        for _ in range(conf["cartes_par_rarete"][rarete]):
            categorie = CATEGORIES_DYNAMIQUES[numero % len(CATEGORIES_DYNAMIQUES)]
            artiste = rng.choice(artistes)
            cartes.append(Carte(
                id_carte(categorie, f"{PREFIXE}:{numero}"),
                artiste if categorie == "artiste" else _nom(rng),
                categorie,
                reglages["categories"][categorie]["label"],
                rarete,
                sous_titre="" if categorie == "artiste" else artiste,
                album=_nom(rng) if categorie == "morceau" else "",
            ))
            numero += 1
    return cartes


def exemples_a_obtenir(reglages: dict) -> list[CarteInconnue]:
    """Cartes d'exemple, déjà masquées, montrées dans « À obtenir » tant qu'il est vide : de quoi
    toucher une carte même sans écoute récupérée. Une par valeur de `exemples_progression_pct`."""
    conf = reglages["parcours"]
    cartes = jeu_de_demo(reglages)
    ordre = reglages["raretes"]["ordre"]
    # Les plus rares d'abord, comme le tri de « À obtenir » à points égaux.
    choisies = sorted(cartes, key=lambda c: -ordre.index(c.rarete))[: len(conf["exemples_progression_pct"])]
    return [
        CarteInconnue(masquer(carte, f"exemple-{rang}"), carte.id, pct / 100)
        for rang, (carte, pct) in enumerate(zip(choisies, conf["exemples_progression_pct"]))
    ]


def est_exemple(carte_id: str) -> bool:
    return carte_id.split(":", 1)[-1].startswith(f"{PREFIXE}:")


@dataclass(frozen=True)
class CarteExemple:
    """La carte fictive entièrement remplie de la fenêtre explicative, avec sa maîtrise."""

    carte: Carte
    maitrise: Maitrise
    progression: float  # part du chemin vers le palier suivant, de 0 à 1 (jauge)


def carte_exemple(reglages: dict) -> CarteExemple:
    """Un morceau (il a un album et un artiste liés) au palier `parcours.carte_exemple.palier`,
    à `part_vers_suivant_pct` % du palier suivant."""
    conf = reglages["parcours"]["carte_exemple"]
    rng = random.Random(reglages["parcours"]["demo"]["graine"])
    categorie, rarete = conf["categorie"], conf["rarete"]
    carte = Carte(
        id_carte(categorie, f"{PREFIXE}:exemple"), _nom(rng), categorie,
        reglages["categories"][categorie]["label"], rarete, sous_titre=_nom(rng), album=_nom(rng),
    )
    paliers, valeurs = reglages["maitrise"]["paliers"], seuils(categorie, rarete, reglages)
    rang = paliers.index(conf["palier"])
    suivant = valeurs[rang + 1] if rang + 1 < len(paliers) else None
    part = conf["part_vers_suivant_pct"] / 100
    points = valeurs[rang] + round((suivant - valeurs[rang]) * part) if suivant else valeurs[rang]
    maitrise = Maitrise(points, paliers[rang], suivant, paliers[rang + 1] if suivant else None)
    return CarteExemple(carte, maitrise, progression_maitrise(maitrise))


def stickers_de_demo(reglages: dict, jour: date) -> list[stickers.Sticker]:
    """Stickers du booster de démo : pris dans le jeu fictif, les mêmes toute la journée."""
    return stickers.choisir(jeu_de_demo(reglages), {}, reglages["boosters"]["demo"]["stickers"],
                            f"stickers:demo:{jour.isoformat()}")
