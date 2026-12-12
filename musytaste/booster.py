"""Tirage d'un booster : une rareté par emplacement, puis une carte de cette rareté.

Périmètre : un booster peut ne tirer que dans une partie du catalogue (« Mon catalogue » : les cartes
que le joueur a écoutées). Les réserves liées à l'écoute (Ton écoute, Affinité, Écoute ami, Découverte)
se calculeront à l'intérieur de ce périmètre. Seule « Ton écoute » est branchée, pour le booster d'écoute
(`ton_ecoute` : les cartes de sa tranche d'écoute) : chaque carte y est tirée avec sa part
(`tirage.reserves.ton_ecoute`), sinon dans tout le périmètre (repli des autres réserves, pas encore codées).

Repli, sans jamais réduire la rareté tant que le catalogue en a de quoi (`reserve_de_repli`) :
1. le périmètre, à la rareté tirée ;
2. tout le catalogue, à la rareté tirée ;
3. tout le catalogue, à la rareté supérieure la plus proche qui a des cartes ;
4. dernier recours (catalogue sans cette rareté ni mieux) : tout le catalogue.
Un catalogue vide donne un booster vide.

Emplacements : un booster de N cartes (statistique du joueur `cartes_par_booster`, fixe pour la démo) a
N − (nombre de garanties) emplacements au taux standard, puis ses garanties de rareté en dernier.

Usure : à l'intérieur de sa rareté, une carte souvent tirée (tous joueurs confondus) pèse moins.
Pitié : chaque booster sans carte de la rareté visée (Épique) augmente un peu ses chances au suivant.
"""

import random

from musytaste import stats_joueur
from musytaste.catalogue import Carte

STANDARD = {"taux": "standard"}
DEMO = "demo"  # le booster de démo a un nombre de cartes fixe (pas de joueur, donc pas de niveau)


def taux_emplacement(emplacement: dict, reglages: dict) -> dict:
    taux = emplacement["taux"]
    return reglages["raretes"]["taux_standard"] if taux == "standard" else taux


def nombre_de_cartes(type_booster: str, niveau: int | None, reglages: dict) -> int:
    """Cartes d'un booster : la statistique du joueur à son niveau ; nombre fixe pour la démo."""
    if type_booster == DEMO:
        return reglages["boosters"][DEMO]["cartes"]
    if niveau is None:
        raise ValueError(f"Booster {type_booster!r} : le niveau du joueur est nécessaire pour compter ses cartes.")
    return stats_joueur.stat_joueur(f"cartes_par_booster.{type_booster}", niveau, reglages)


def emplacements(type_booster: str, niveau: int | None, reglages: dict) -> list[dict]:
    """Emplacements au taux standard, puis les garanties du booster dans l'ordre. Plus de cartes : plus
    d'emplacements standard ; les garanties ne changent pas."""
    garanties = reglages["boosters"][type_booster]["garanties"]
    standard = max(0, nombre_de_cartes(type_booster, niveau, reglages) - len(garanties))
    return [STANDARD] * standard + list(garanties)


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


def part_ton_ecoute(reglages: dict) -> float:
    """Chance (0 à 1) qu'une carte soit tirée dans la réserve « Ton écoute »."""
    reserves = reglages["tirage"]["reserves"]
    return reserves["ton_ecoute"] / sum(reserves.values())


def tirer_booster(
    type_booster: str, catalogue: list[Carte], reglages: dict, rng: random.Random, bonus: float = 0,
    perimetre: set[str] | None = None, niveau: int | None = None,
    ton_ecoute: set[str] | None = None, possedees: set[str] = frozenset(),
) -> list[Carte]:
    """`bonus` : points de pitié du joueur (voir `bonus_pitie`) ; 0 pour le booster de démonstration.
    `perimetre` : identifiants des cartes où tirer d'abord ; None : tout le catalogue.
    `niveau` : niveau du joueur, qui donne le nombre de cartes (inutile pour la démo).
    `ton_ecoute` : réserve « Ton écoute » (booster d'écoute), où une carte déjà possédée (`possedees`) pèse
    moins (fraîcheur) ; sans carte de la rareté tirée, repli sur le périmètre. None : réserve non branchée,
    et le tirage est exactement celui d'avant (mêmes appels au hasard)."""
    if not catalogue:
        return []
    groupes = par_rarete(catalogue)
    dans_perimetre = groupes if perimetre is None else par_rarete([c for c in catalogue if c.id in perimetre])
    dans_ton_ecoute = None if ton_ecoute is None else par_rarete([c for c in catalogue if c.id in ton_ecoute])

    cartes = []
    for emplacement in emplacements(type_booster, niveau, reglages):
        rarete = tirer_rarete(taux_avec_pitie(taux_emplacement(emplacement, reglages), bonus, reglages), rng)
        if dans_ton_ecoute is not None and rng.random() < part_ton_ecoute(reglages) and dans_ton_ecoute.get(rarete):
            reserve = dans_ton_ecoute[rarete]
            poids = [poids_carte(c, reglages, possedee=c.id in possedees) for c in reserve]
        else:
            reserve = reserve_de_repli(rarete, dans_perimetre, groupes, catalogue, reglages)
            poids = [poids_carte(c, reglages) for c in reserve]
        cartes.append(rng.choices(reserve, weights=poids, k=1)[0])
    return cartes
