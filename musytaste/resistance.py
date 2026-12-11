"""Cartes qui résistent (section 4.5 du document de conception) : selon sa rareté, une carte de booster
peut demander plusieurs taps avant de se retourner.

Table `ouverture.taps_pour_retourner` : une ligne par rareté, une colonne par tap. La case n donne la
chance (%) que la carte se retourne au tap n si elle a résisté avant ; la dernière colonne vaut 100.
Le nombre de taps est tiré à l'ouverture et enregistré avec le booster : recharger ne le change pas.
Il ne change ni les cartes, ni l'XP, ni les Vinyles ; l'avance rapide l'ignore.
"""

import random

from musytaste.catalogue import Carte

TAPS_PAR_DEFAUT = 1  # carte sans nombre enregistré (booster ouvert avant cette règle, carte des Vinyles)


def table(reglages: dict) -> dict[str, list[float]]:
    return reglages["ouverture"]["taps_pour_retourner"]


def tirer_taps(rarete: str, reglages: dict, rng: random.Random) -> int:
    """Nombre de taps qu'il faudra pour retourner une carte de cette rareté (au plus le nombre de colonnes)."""
    ligne = table(reglages)[rarete]
    for tap, chance in enumerate(ligne, start=1):
        if chance >= 100 or rng.random() * 100 < chance:
            return tap
    return len(ligne)  # inatteignable avec une table valide (dernière colonne à 100)


def taps_du_booster(cartes: list[Carte], reglages: dict, rng: random.Random) -> list[int]:
    """Un nombre de taps par carte, dans l'ordre du booster."""
    return [tirer_taps(c.rarete, reglages, rng) for c in cartes]


def taps_par_position(taps: list[int] | None, nombre: int) -> list[int]:
    """`nombre` valeurs : celles enregistrées, et TAPS_PAR_DEFAUT pour une position sans valeur."""
    taps = list(taps or [])[:nombre]
    return taps + [TAPS_PAR_DEFAUT] * (nombre - len(taps))


def loi_taps(ligne: list[float]) -> list[float]:
    """Chance (0 à 1) qu'il faille exactement 1, 2, … taps, d'après une ligne de la table."""
    loi, resiste = [], 1.0
    for chance in ligne:
        p = min(max(chance, 0), 100) / 100
        loi.append(resiste * p)
        resiste *= 1 - p
    return loi


def resume(ligne: list[float]) -> tuple[int, float, int]:
    """(minimum, moyenne, maximum) du nombre de taps d'une ligne valide."""
    loi = loi_taps(ligne)
    possibles = [tap for tap, p in enumerate(loi, start=1) if p > 0]
    return possibles[0], sum(tap * p for tap, p in enumerate(loi, start=1)), possibles[-1]


def erreurs_table(valeur, ordre: list[str], noms: dict[str, str] | None = None) -> list[str]:
    """Raisons de refuser la table (vide si elle est valide) : toutes les raretés de `ordre` et elles
    seules, le même nombre de colonnes (au moins une), des chances entre 0 et 100 %, la dernière à 100 %.
    `noms` : nom affiché de chaque rareté (sinon sa clé)."""
    noms = noms or {r: r.replace("_", " ") for r in ordre}
    titre = "Taps pour retourner une carte"
    if not isinstance(valeur, dict):
        return [f"{titre} : une ligne par rareté est attendue."]
    erreurs = [f"{titre} : il manque la rareté {noms.get(r, r)}." for r in ordre if r not in valeur]
    erreurs += [f"{titre} : rareté inconnue « {r} »." for r in valeur if r not in ordre]
    longueurs = set()
    for rarete, ligne in valeur.items():
        nom = f"{titre}, {noms.get(rarete, rarete)}"
        if not isinstance(ligne, list) or not ligne:
            erreurs.append(f"{nom} : au moins une colonne de tap est attendue.")
            continue
        longueurs.add(len(ligne))
        for tap, chance in enumerate(ligne, start=1):
            if not isinstance(chance, (int, float)) or isinstance(chance, bool) or not 0 <= chance <= 100:
                erreurs.append(f"{nom}, tap {tap} : la chance est entre 0 et 100 %.")
        if ligne[-1] != 100:
            erreurs.append(f"{nom} : la dernière colonne doit valoir 100 % (la carte finit par se retourner).")
    if len(longueurs) > 1:
        erreurs.append(f"{titre} : toutes les raretés doivent avoir le même nombre de colonnes.")
    return erreurs
