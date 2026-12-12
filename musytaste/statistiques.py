"""Statistiques de collection de l'écran Compte (onglet « Collection » de la section « Statistiques »).

Fonctions pures : tout est calculé à partir de données déjà chargées par la page (catalogue, collection,
maîtrise, cartes écoutées), sans requête supplémentaire.

Le catalogue de référence est le catalogue public, celui du booster « Catalogue commun » : toutes les
cartes tirables (`catalogue.cartes`). Une carte possédée qui n'y est plus n'est pas comptée.
"""

from dataclasses import dataclass

from musytaste.catalogue import CATEGORIES_DYNAMIQUES, Carte
from musytaste.maitrise import Maitrise


def completion(n: int, total: int) -> float | None:
    """Part de `n` sur `total`, de 0 à 1 ; None quand le total est nul (rien à compléter)."""
    return n / total if total else None


@dataclass(frozen=True)
class Compte:
    """Cartes possédées parmi un ensemble de cartes du catalogue public."""

    possedees: int
    total: int

    @property
    def completion(self) -> float | None:
        return completion(self.possedees, self.total)


@dataclass(frozen=True)
class StatistiquesCollection:
    possedees: Compte            # cartes possédées / catalogue public
    ecoutees: Compte             # cartes écoutées possédées / cartes écoutées
    creees: int                  # cartes que le joueur a fait entrer dans le catalogue, possédées ou non
    par_rarete_type: dict[tuple[str, str], Compte]  # (rareté, type) → possédées / catalogue
    par_rarete: dict[str, Compte]
    par_type: dict[str, Compte]
    par_palier: dict[str, int]   # palier de maîtrise → cartes possédées à ce palier
    en_double: int               # cartes possédées avec au moins une copie en stock
    copies_en_stock: int         # total des copies en stock (exemplaires au-delà du premier)


def statistiques_collection(
    catalogue: list[Carte],
    exemplaires: dict[str, int],
    maitrises: dict[str, Maitrise],
    ecoutees: set[str],
    creees: set[str],
    reglages: dict,
) -> StatistiquesCollection:
    """Statistiques de la collection d'un joueur.

    `exemplaires` : exemplaires de chaque carte possédée (`depot.collection`) ; `maitrises` : `jeu.maitrises` ;
    `ecoutees` : cartes avec au moins une écoute valide (`jeu.perimetre_mon_catalogue`) ;
    `creees` : `collection.creees_par`.
    """
    raretes, paliers = reglages["raretes"]["ordre"], reglages["maitrise"]["paliers"]
    ids = {c.id for c in catalogue}
    a_lui = [c for c in catalogue if c.id in exemplaires]

    def compte(cartes: list[Carte]) -> Compte:
        return Compte(sum(c.id in exemplaires for c in cartes), len(cartes))

    par_palier = dict.fromkeys(paliers, 0)
    for carte in a_lui:
        maitrise = maitrises.get(carte.id)
        # Une carte possédée a toujours un palier ; sans maîtrise calculée, elle est au premier (Vierge).
        par_palier[maitrise.palier if maitrise is not None and maitrise.obtenue else paliers[0]] += 1
    copies = [exemplaires[c.id] - 1 for c in a_lui if exemplaires[c.id] > 1]

    return StatistiquesCollection(
        possedees=compte(catalogue),
        ecoutees=compte([c for c in catalogue if c.id in ecoutees]),
        creees=len(creees & ids),
        par_rarete_type={
            (r, t): compte([c for c in catalogue if c.rarete == r and c.categorie == t])
            for r in raretes for t in CATEGORIES_DYNAMIQUES
        },
        par_rarete={r: compte([c for c in catalogue if c.rarete == r]) for r in raretes},
        par_type={t: compte([c for c in catalogue if c.categorie == t]) for t in CATEGORIES_DYNAMIQUES},
        par_palier=par_palier,
        en_double=len(copies),
        copies_en_stock=sum(copies),
    )
