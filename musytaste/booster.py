"""Tirage d'un booster : une rareté par emplacement, puis une carte de cette rareté.

Périmètre : un booster peut ne tirer que dans une partie du catalogue (« Mon catalogue » : les cartes
que le joueur a écoutées). Les réserves liées à l'écoute (Ton écoute, Affinité, Écoute ami, Découverte),
pas encore branchées, se calculeront à l'intérieur de ce périmètre ; d'ici là, la carte est tirée dans
tout le périmètre.

Repli, sans jamais réduire la rareté tant que le catalogue en a de quoi (`reserve_de_repli`) :
1. le périmètre, à la rareté tirée ;
2. tout le catalogue, à la rareté tirée ;
3. tout le catalogue, à la rareté supérieure la plus proche qui a des cartes ;
4. dernier recours (catalogue sans cette rareté ni mieux) : tout le catalogue.
Un catalogue vide donne un booster vide.

Usure : à l'intérieur de sa rareté, une carte souvent tirée (tous joueurs confondus) pèse moins.
Pitié : chaque booster sans carte de la rareté visée (Épique) augmente un peu ses chances au suivant.
"""

import random

from musytaste.catalogue import Carte


def taux_emplacement(emplacement: dict, reglages: dict) -> dict:
    taux = emplacement["taux"]
    return reglages["raretes"]["taux_standard"] if taux == "standard" else taux


def tirer_rarete(taux: dict, rng: random.Random) -> str:
    raretes = list(taux)
    return rng.choices(raretes, weights=[taux[r] for r in raretes], k=1)[0]


def facteur_usure(tirages: int, reglages: dict) -> float:
    """Poids lié au compteur : 1 pour une carte jamais tirée, divisé par deux tous les
    `demi_vie_tirages` tirages au-dessus du plancher, sans jamais descendre sous `plancher`."""
    conf = reglages["tirage"]["usure"]
    plancher = conf["plancher"]
    return plancher + (1 - plancher) * 0.5 ** (tirages / conf["demi_vie_tirages"])


def poids_carte(
    carte: Carte, reglages: dict, possedee: bool = False, souhaitee: bool = False, tendance: bool = False
) -> float:
    """Poids d'une carte dans sa réserve : les règles se multiplient.

    Le plancher ne porte que sur l'usure : une carte usée et possédée reste tirable.
    `possedee`, `souhaitee` et `tendance` serviront quand les réserves seront branchées (section 3).
    """
    conf = reglages["tirage"]
    poids = facteur_usure(carte.tirages, reglages)
    if possedee:
        poids *= conf["poids_carte_possedee"]
    if souhaitee:
        poids *= conf["poids_souhait_ami"]
    if tendance:
        poids *= conf["poids_tendance_groupe"]
    return poids


def bonus_pitie(boosters_sans_rarete_visee: int, reglages: dict) -> float:
    """Points de pourcentage ajoutés à la rareté visée : `pas_pct` par booster raté, plafonné à `max_pct`."""
    conf = reglages["tirage"]["pitie"]
    return min(boosters_sans_rarete_visee * conf["pas_pct"], conf["max_pct"])


def atteint_rarete_visee(rarete: str, reglages: dict) -> bool:
    ordre = reglages["raretes"]["ordre"]
    return ordre.index(rarete) >= ordre.index(reglages["tirage"]["pitie"]["rarete_visee"])


def taux_avec_pitie(taux: dict, bonus: float, reglages: dict) -> dict:
    """Déplace `bonus` points des raretés sous la rareté visée vers la rareté visée et au-dessus,
    chaque groupe au prorata de ses taux. Un emplacement sans les deux groupes ne change pas."""
    hautes = [r for r in taux if atteint_rarete_visee(r, reglages)]
    basses = [r for r in taux if r not in hautes]
    total_hautes, total_basses = sum(taux[r] for r in hautes), sum(taux[r] for r in basses)
    if not bonus or not total_hautes or not total_basses:
        return taux
    bonus = min(bonus, total_basses)
    ajuste = {r: t - bonus * t / total_basses for r, t in taux.items() if r in basses}
    ajuste.update({r: t + bonus * t / total_hautes for r, t in taux.items() if r in hautes})
    return {r: ajuste[r] for r in taux}


def par_rarete(cartes: list[Carte]) -> dict[str, list[Carte]]:
    groupes: dict[str, list[Carte]] = {}
    for carte in cartes:
        groupes.setdefault(carte.rarete, []).append(carte)
    return groupes


def reserve_de_repli(
    rarete: str, perimetre: dict[str, list[Carte]], catalogue: dict[str, list[Carte]], tout: list[Carte],
    reglages: dict,
) -> list[Carte]:
    """Cartes parmi lesquelles tirer une carte de cette rareté (ordre du repli : voir le haut du module).
    `perimetre` et `catalogue` : cartes groupées par rareté ; `tout` : le catalogue entier."""
    if perimetre.get(rarete):
        return perimetre[rarete]
    ordre = reglages["raretes"]["ordre"]
    for superieure in ordre[ordre.index(rarete):]:
        if catalogue.get(superieure):
            return catalogue[superieure]
    return tout


def tirer_booster(
    type_booster: str, catalogue: list[Carte], reglages: dict, rng: random.Random, bonus: float = 0,
    perimetre: set[str] | None = None,
) -> list[Carte]:
    """`bonus` : points de pitié du joueur (voir `bonus_pitie`) ; 0 pour le booster de démonstration.
    `perimetre` : identifiants des cartes où tirer d'abord ; None : tout le catalogue."""
    if not catalogue:
        return []
    groupes = par_rarete(catalogue)
    dans_perimetre = groupes if perimetre is None else par_rarete([c for c in catalogue if c.id in perimetre])

    cartes = []
    for emplacement in reglages["boosters"][type_booster]["emplacements"]:
        rarete = tirer_rarete(taux_avec_pitie(taux_emplacement(emplacement, reglages), bonus, reglages), rng)
        reserve = reserve_de_repli(rarete, dans_perimetre, groupes, catalogue, reglages)
        cartes.append(rng.choices(reserve, weights=[poids_carte(c, reglages) for c in reserve], k=1)[0])
    return cartes
