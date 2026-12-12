"""Fonctionnalités débloquées par le niveau du joueur (section 6.3 du document de conception).

Point d'entrée unique : toute condition de niveau, dans l'interface comme dans la logique de jeu, passe
par `est_debloque` (ou `exiger`, qui lève une erreur). La table est `progression.deblocages` des réglages :
clé de fonctionnalité → niveau requis.

Le parcours d'arrivée (`parcours.py`) peut seulement masquer en plus un élément pendant la découverte de
l'interface ; il ne débloque jamais ce que le niveau refuse.
"""

from dataclasses import dataclass


class FonctionnaliteInconnue(ValueError):
    """Clé absente de la table : une faute de frappe ne doit pas cacher une fonctionnalité en silence."""


class NiveauInsuffisant(Exception):
    def __init__(self, fonction: str, niveau: int, niveau_requis: int):
        super().__init__(f"« {fonction} » se débloque au niveau {niveau_requis} (joueur au niveau {niveau}).")
        self.fonction = fonction
        self.niveau = niveau
        self.niveau_requis = niveau_requis


@dataclass(frozen=True)
class Deblocage:
    fonction: str
    niveau: int


def table(reglages: dict) -> dict[str, int]:
    return reglages["progression"]["deblocages"]


def niveau_requis(fonction: str, reglages: dict) -> int:
    try:
        return table(reglages)[fonction]
    except KeyError:
        raise FonctionnaliteInconnue(f"Fonctionnalité inconnue : {fonction!r} (absente de progression.deblocages).") from None


def est_debloque(fonction: str, niveau: int, reglages: dict) -> bool:
    return niveau >= niveau_requis(fonction, reglages)


def exiger(fonction: str, niveau: int, reglages: dict) -> None:
    """Lève NiveauInsuffisant si `fonction` n'est pas encore débloquée à ce niveau."""
    if not est_debloque(fonction, niveau, reglages):
        raise NiveauInsuffisant(fonction, niveau, niveau_requis(fonction, reglages))


def _tries(reglages: dict) -> list[Deblocage]:
    # Tri stable : à niveau égal, l'ordre de la table.
    return sorted((Deblocage(f, n) for f, n in table(reglages).items()), key=lambda d: d.niveau)


def etat_deblocages(niveau: int, reglages: dict) -> tuple[list[Deblocage], list[Deblocage]]:
    """(débloqués, à venir), chacun trié par niveau requis."""
    tries = _tries(reglages)
    return [d for d in tries if d.niveau <= niveau], [d for d in tries if d.niveau > niveau]


def nouveaux_deblocages(niveau_avant: int, niveau_apres: int, reglages: dict) -> list[Deblocage]:
    """Ce que le passage du niveau `niveau_avant` à `niveau_apres` débloque (plusieurs niveaux d'un coup
    compris) ; rien si le niveau ne monte pas."""
    return [d for d in _tries(reglages) if niveau_avant < d.niveau <= niveau_apres]
