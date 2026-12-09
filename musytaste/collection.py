"""Écran Collection : cartes possédées et cartes inconnues (section 2.3 du document de conception).

Une carte inconnue est une carte que le joueur n'a pas encore, mais sur laquelle son écoute lui a déjà
donné des points de pré-maîtrise. Elle est montrée masquée : sa catégorie et sa rareté restent visibles,
ses noms (carte, album, artiste) sont remplacés par `MASQUE` et son identifiant, qui contient celui de la
source d'écoute, par une clé opaque. Le masquage se fait ici, avant tout affichage : la vraie carte ne
quitte jamais Python.
"""

from dataclasses import dataclass, replace

from musytaste.catalogue import Carte
from musytaste.maitrise import Maitrise, plafond_pre_maitrise

MASQUE = "???"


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
    palier). Même lecture que la jauge d'une carte inconnue : une progression, jamais un nombre."""
    if maitrise is None or not maitrise.obtenue:
        return 0.0
    if maitrise.seuil_suivant is None:
        return 1.0
    return min(1.0, maitrise.points / maitrise.seuil_suivant)


def progression_pre_maitrise(carte: Carte, maitrise: Maitrise | None, reglages: dict) -> float:
    if maitrise is None:
        return 0.0
    plafond = plafond_pre_maitrise(carte.categorie, carte.rarete, reglages)
    return min(1.0, maitrise.points / plafond) if plafond else 1.0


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
    choisies = [
        c for c in cartes
        if c.id not in exemplaires and (m := maitrises.get(c.id)) is not None and m.en_attente > 0
    ]
    return masquer_cartes(choisies, maitrises, reglages, prefixe)


def liees_pour_joueur(
    cartes: list[Carte], exemplaires: dict, maitrises: dict[str, Maitrise], reglages: dict, prefixe: str
) -> tuple[list[Carte], list[CarteInconnue]]:
    """Cartes liées de la fiche d'une carte : celles du joueur telles quelles (dans l'ordre reçu),
    puis toutes les autres masquées, avec ou sans points."""
    a_lui = [c for c in cartes if c.id in exemplaires]
    autres = [c for c in cartes if c.id not in exemplaires]
    return a_lui, masquer_cartes(autres, maitrises, reglages, prefixe)
