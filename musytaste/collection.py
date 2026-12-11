"""Écran Collection : cartes possédées, cartes inconnues et filtres (section 2.3 du document de conception).

Une carte inconnue est une carte que le joueur n'a pas encore, mais sur laquelle son écoute lui a déjà
donné des points de pré-maîtrise. Elle est montrée masquée : sa catégorie et sa rareté restent visibles,
ses noms (carte, album, artiste) sont remplacés par `MASQUE` et son identifiant, qui contient celui de la
source d'écoute, par une clé opaque. Le masquage se fait ici, avant tout affichage : la vraie carte ne
quitte jamais Python.

Ce module donne aussi ce que la grille affiche de la maîtrise : palier qui colore le nom, palier qui
colore la jauge, pourcentage d'une carte inconnue, et album et morceau phares de chaque artiste.
"""

from dataclasses import dataclass, replace

from musytaste.catalogue import CATEGORIES_DYNAMIQUES, Carte, Entite, id_carte
from musytaste.maitrise import Maitrise, plafond_pre_maitrise

MASQUE = "???"
TOUS = "tous"      # filtres Type et Palier sans restriction
TOUTES = "toutes"  # filtre Rareté sans restriction


@dataclass(frozen=True)
class Compteurs:
    possedees: int  # cartes du joueur qui passent les filtres
    total: int      # cartes du catalogue qui passent les filtres


@dataclass(frozen=True)
class CarteInconnue:
    carte: Carte        # masquée : la seule à afficher
    carte_id: str       # vrai identifiant, gardé côté Python pour ouvrir la fiche au toucher
    progression: float  # part du plafond de pré-maîtrise déjà atteinte, de 0 à 1


def masquer(carte: Carte, cle: str) -> Carte:
    """La carte sans rien qui permette de la reconnaître : seules catégorie et rareté restent."""
    return replace(
        carte,
        id=cle,
        nom=MASQUE,
        sous_titre=MASQUE if carte.sous_titre else "",
        album=MASQUE if carte.album else "",
        tirages=0,
    )


def progression_maitrise(maitrise: Maitrise | None) -> float:
    """Carte obtenue : part des points déjà gagnés vers le palier suivant, de 0 à 1 (pleine au dernier
    palier). Même lecture que la jauge d'une carte inconnue : un pourcentage, jamais un nombre de points."""
    if maitrise is None or not maitrise.obtenue:
        return 0.0
    if maitrise.seuil_suivant is None:
        return 1.0
    return min(1.0, maitrise.points / maitrise.seuil_suivant)


def palier_du_nom(maitrise: Maitrise | None) -> str | None:
    """Palier qui colore le nom de la carte ; None : carte pas encore obtenue (« sans palier »)."""
    return maitrise.palier if maitrise is not None and maitrise.obtenue else None


def palier_des_points(maitrise: Maitrise | None, reglages: dict) -> str:
    """Palier qui colore la jauge et son texte : le palier visé. Pour une carte pas encore obtenue, le
    deuxième palier (Bronze) : le premier (Vierge) est donné à l'obtention. Pour une carte obtenue, le
    palier suivant, ou le dernier quand il est atteint."""
    if maitrise is None or not maitrise.obtenue:
        return reglages["maitrise"]["paliers"][1]
    return maitrise.palier_suivant or maitrise.palier  # pas de palier suivant : le dernier est atteint


def pourcentage(progression: float) -> int:
    """Texte de la jauge : 1 % dès le premier point, 100 % seulement quand la jauge est pleine."""
    if progression <= 0:
        return 0
    if progression >= 1:
        return 100
    return min(99, max(1, round(progression * 100)))


def progression_pre_maitrise(carte: Carte, maitrise: Maitrise | None, reglages: dict) -> float:
    if maitrise is None:
        return 0.0
    plafond = plafond_pre_maitrise(carte.categorie, carte.rarete, reglages)
    return min(1.0, maitrise.points / plafond) if plafond else 1.0


def options_type() -> list[str]:
    """Valeurs du filtre Type : « tous », puis chaque catégorie du catalogue dynamique."""
    return [TOUS, *CATEGORIES_DYNAMIQUES]


def options_rarete(reglages: dict) -> list[str]:
    """Valeurs du filtre Rareté : « toutes », puis chaque rareté, de la plus commune à la plus rare."""
    return [TOUTES, *reglages["raretes"]["ordre"]]


def options_palier(reglages: dict) -> list[str]:
    """Valeurs du filtre Palier : « tous », puis chaque palier de maîtrise, du premier (Vierge) au dernier."""
    return [TOUS, *reglages["maitrise"]["paliers"]]


def choix_valide(valeur: str, options: list[str]) -> str:
    """Un seul choix par ligne de filtre : la valeur si elle est dans la ligne, sinon le premier choix
    (« tous », « toutes ») ; une valeur devenue invalide (rareté ou palier retiré des réglages) y revient."""
    return valeur if valeur in options else options[0]


def paliers_atteints(exemplaires: dict, maitrises: dict[str, Maitrise], reglages: dict) -> dict[str, str]:
    """Palier de chaque carte possédée, pour le filtre Palier. Une carte possédée sans aucun point n'a pas
    de maîtrise calculée : elle est au premier palier (Vierge), donné à l'obtention. Une carte non
    possédée n'y est pas : elle n'a pas de palier."""
    premier = reglages["maitrise"]["paliers"][0]
    return {carte_id: palier_du_nom(maitrises.get(carte_id)) or premier for carte_id in exemplaires}


def filtrer(
    cartes: list[Carte], type_carte: str, rarete: str, reglages: dict,
    palier: str = TOUS, paliers: dict[str, str] | None = None,
) -> list[Carte]:
    """Cartes qui passent les trois filtres à la fois, dans l'ordre reçu.

    `paliers` : palier de chaque carte possédée (`paliers_atteints`) ; une carte qui n'y est pas ne passe
    aucun filtre de palier autre que « tous »."""
    if type_carte not in options_type():
        raise ValueError(f"Type inconnu : {type_carte}")
    if rarete not in options_rarete(reglages):
        raise ValueError(f"Rareté inconnue : {rarete}")
    if palier not in options_palier(reglages):
        raise ValueError(f"Palier inconnu : {palier}")
    paliers = paliers or {}
    return [
        c for c in cartes
        if type_carte in (TOUS, c.categorie) and rarete in (TOUTES, c.rarete)
        and (palier == TOUS or paliers.get(c.id) == palier)
    ]


def compter(
    cartes: list[Carte], exemplaires: dict, type_carte: str, rarete: str, reglages: dict,
    palier: str = TOUS, paliers: dict[str, str] | None = None,
) -> Compteurs:
    """« Possédées : X / Y » : cartes du joueur et cartes du catalogue qui passent les filtres. Avec un
    palier choisi, seules les cartes possédées ont un palier : Y vaut alors X (l'écran Collection affiche
    plutôt « au palier » parmi les possédées)."""
    choisies = filtrer(cartes, type_carte, rarete, reglages, palier, paliers)
    return Compteurs(sum(c.id in exemplaires for c in choisies), len(choisies))


# Onglets de « Ma collection » : d'où viennent les cartes possédées.
ONGLET_TOUTES = "toutes"
ONGLET_CREATIONS = "creations"      # cartes que le joueur a fait entrer dans le catalogue
ONGLET_ECOUTES = "ecoutes"          # cartes qu'il a écoutées, créations comprises
ONGLET_BAC = "bac"                  # cartes qu'il n'a jamais écoutées : le Bac (catalogue public)
ONGLETS = (ONGLET_TOUTES, ONGLET_CREATIONS, ONGLET_ECOUTES, ONGLET_BAC)


def creees_par(entites: list, joueur_id: str | None) -> set[str]:
    """Cartes que ce joueur a fait entrer dans le catalogue par ses écoutes (`Entite.cree_par`)."""
    if joueur_id is None:
        return set()
    return {e.carte_id for e in entites if e.cree_par == joueur_id}


def dans_l_onglet(cartes: list[Carte], onglet: str, creees: set[str], ecoutees: set[str]) -> list[Carte]:
    """Cartes d'un onglet de « Ma collection », dans l'ordre reçu.

    Créations : créées par le joueur (`creees_par`). Écoutes : écoutées par lui, créations comprises
    (périmètre du booster « Mon catalogue », `maitrise.cartes_ecoutees`). Bac : ni créées ni écoutées.
    """
    if onglet == ONGLET_TOUTES:
        return list(cartes)
    if onglet == ONGLET_CREATIONS:
        return [c for c in cartes if c.id in creees]
    if onglet == ONGLET_ECOUTES:
        return [c for c in cartes if c.id in ecoutees or c.id in creees]
    if onglet == ONGLET_BAC:
        return [c for c in cartes if c.id not in ecoutees and c.id not in creees]
    raise ValueError(f"Onglet inconnu : {onglet}")


def possedees(cartes: list[Carte], exemplaires: dict, reglages: dict) -> list[Carte]:
    """Cartes du joueur, de la plus rare à la plus commune, puis par nom."""
    ordre = reglages["raretes"]["ordre"]
    return sorted((c for c in cartes if c.id in exemplaires), key=lambda c: (-ordre.index(c.rarete), c.nom))


def masquer_cartes(
    cartes: list[Carte], maitrises: dict[str, Maitrise], reglages: dict, prefixe: str
) -> list[CarteInconnue]:
    """Masque des cartes non possédées et les trie : points de pré-maîtrise décroissants, puis rareté
    décroissante, puis identifiant. Pas de tri par nom : l'ordre trahirait une partie du nom caché."""
    ordre = reglages["raretes"]["ordre"]

    def points(carte: Carte) -> int:
        m = maitrises.get(carte.id)
        return m.en_attente if m is not None else 0

    triees = sorted(cartes, key=lambda c: (-points(c), -ordre.index(c.rarete), c.id))
    return [
        CarteInconnue(
            masquer(carte, f"{prefixe}{rang}"),
            carte.id,
            progression_pre_maitrise(carte, maitrises.get(carte.id), reglages),
        )
        for rang, carte in enumerate(triees)
    ]


def inconnues(
    cartes: list[Carte], exemplaires: dict, maitrises: dict[str, Maitrise], reglages: dict, prefixe: str
) -> list[CarteInconnue]:
    """Cartes non possédées sur lesquelles le joueur a déjà des points ; une carte sans point n'y est pas."""
    a_obtenir = ids_a_obtenir(cartes, exemplaires, maitrises)
    return masquer_cartes([c for c in cartes if c.id in a_obtenir], maitrises, reglages, prefixe)


def ids_a_obtenir(cartes: list[Carte], exemplaires: dict, maitrises: dict[str, Maitrise]) -> set[str]:
    """Identifiants des cartes « à obtenir » : non possédées, avec des points de pré-maîtrise. Leur nom
    est caché partout (collection, fiches, stickers des boosters)."""
    return {
        c.id for c in cartes
        if c.id not in exemplaires and (m := maitrises.get(c.id)) is not None and m.en_attente > 0
    }


def liees_pour_joueur(
    cartes: list[Carte], exemplaires: dict, maitrises: dict[str, Maitrise], reglages: dict, prefixe: str
) -> tuple[list[Carte], list[CarteInconnue]]:
    """Cartes liées de la fiche d'une carte : celles du joueur telles quelles (dans l'ordre reçu),
    puis toutes les autres masquées, avec ou sans points."""
    a_lui = [c for c in cartes if c.id in exemplaires]
    autres = [c for c in cartes if c.id not in exemplaires]
    return a_lui, masquer_cartes(autres, maitrises, reglages, prefixe)


@dataclass(frozen=True)
class Phares:
    """Album et morceau d'un artiste qui ont le plus de points de maîtrise dans la collection du joueur."""

    album: str | None = None
    morceau: str | None = None


def phares_des_artistes(
    entites: list[Entite], exemplaires: dict, maitrises: dict[str, Maitrise], reglages: dict
) -> dict[str, Phares]:
    """Album et morceau phares de chaque artiste, en un seul passage sur le catalogue, pour toute la grille.

    Seules comptent les cartes que le joueur possède, avec au moins un point : la pré-maîtrise d'une
    carte non possédée dévoilerait le nom d'une carte masquée ailleurs. Un album compte pour chaque
    artiste crédité sur l'album, un morceau pour chaque artiste crédité, featurings compris.
    Égalité : la carte la plus rare, puis le nom (ordre alphabétique), puis l'identifiant.
    Résultat indexé par identifiant de carte artiste ; un artiste sans phare n'y est pas.
    """
    ordre = reglages["raretes"]["ordre"]
    meilleurs: dict[tuple[str, str], tuple[tuple, str]] = {}  # (artiste, catégorie) → (clé de tri, nom)
    for entite in entites:
        if entite.categorie not in ("album", "morceau") or entite.carte_id not in exemplaires:
            continue
        maitrise = maitrises.get(entite.carte_id)
        points = maitrise.points if maitrise is not None and maitrise.obtenue else 0
        if points <= 0:
            continue
        cle = (-points, -ordre.index(entite.rarete), entite.nom.casefold(), entite.carte_id)
        for artiste in dict.fromkeys(entite.artistes):
            place = (id_carte("artiste", artiste), entite.categorie)
            if place not in meilleurs or cle < meilleurs[place][0]:
                meilleurs[place] = (cle, entite.nom)
    phares: dict[str, Phares] = {}
    for (artiste, categorie), (_, nom) in meilleurs.items():
        phares[artiste] = replace(phares.get(artiste, Phares()), **{categorie: nom})
    return phares
