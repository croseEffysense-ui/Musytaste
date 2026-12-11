"""Vinyles, la monnaie du jeu (sections 2.2 et 4.2 du document de conception).

Fonctions pures : rien ici ne lit ni n'écrit la base. Le dépôt enregistre les mouvements
(`ouvrir_booster`, `mouvementer_vinyles`) et `jeu` s'en sert.

Chaque mouvement a une clé, unique par joueur (ex. « booster:42:doublon:3 », « booster:42:bonus ») :
la base refuse une clé déjà présente, donc les mêmes Vinyles ne sont jamais donnés deux fois.
Le solde du joueur ne descend jamais sous zéro.

Sources branchées : doublon et bonus du booster quotidien, outil d'aperçu. Prévues : bonus du
booster d'écoute (pas encore codé) et fabrication (débit, voir `jeu.depenser_vinyles`).
"""

import random
import uuid
from dataclasses import dataclass, field
from datetime import datetime

from musytaste.catalogue import Carte

SOURCES = ("doublon", "bonus_booster", "apercu", "fabrication")
SOURCES_DEPENSE = ("fabrication",)


class SoldeInsuffisant(Exception):
    pass


@dataclass(frozen=True)
class MouvementVinyles:
    source: str                    # une des SOURCES
    cle: str                       # unique par joueur : un mouvement déjà enregistré n'est pas refait
    montant: int                   # positif : gain ; négatif : dépense (ou outil d'aperçu)
    booster_id: int | None = None  # booster qui a rapporté ces Vinyles
    carte_id: str | None = None    # carte en double, pour un doublon
    moment: datetime | None = None  # date d'enregistrement, rendue par le dépôt


@dataclass(frozen=True)
class Ouverture:
    """Booster enregistré par le dépôt, avec les Vinyles qu'il a rapportés, l'XP de ses cartes mise de
    côté (progression.XPReservee, donnée quand le joueur retourne chaque carte), les cartes dont c'est
    le premier tirage du jeu (personne ne les avait tirées avant ce booster) et le nombre de taps
    enregistré pour retourner chaque carte (musytaste.resistance)."""

    booster_id: int
    mouvements: list[MouvementVinyles]
    xp_reservee: list = field(default_factory=list)
    premiers_tirages: list[str] = field(default_factory=list)
    taps: list[int] = field(default_factory=list)

    @property
    def total(self) -> int:
        return sum(m.montant for m in self.mouvements)


def valeur_doublon(rarete: str, reglages: dict) -> int:
    return reglages["raretes"]["vinyles_doublon"][rarete]


def valeurs_doublon(cartes: list[Carte], reglages: dict) -> dict[str, int]:
    """Vinyles que rapporterait chaque carte si elle sort en double (carte → valeur selon sa rareté).

    C'est le dépôt qui décide si la carte est un doublon : il voit la collection au moment de l'ajout.
    """
    return {c.id: valeur_doublon(c.rarete, reglages) for c in cartes}


def tirer_bonus(type_booster: str, reglages: dict, rng: random.Random) -> int:
    """Bonus en Vinyles d'un booster : un montant tiré selon son poids, avec la chance `probabilite_pct` ;
    sinon le `minimum` (au moins 1), pour qu'un booster rapporte toujours des Vinyles."""
    conf = reglages["vinyles"]["bonus_booster"][type_booster]
    if rng.random() * 100 >= conf["probabilite_pct"]:
        return conf["minimum"]
    montants = conf["montants"]
    return int(rng.choices(list(montants), weights=list(montants.values()), k=1)[0])


def cle_doublon(booster_id: int, position: int) -> str:
    return f"booster:{booster_id}:doublon:{position}"


def cle_bonus(booster_id: int) -> str:
    return f"booster:{booster_id}:bonus"


def mouvement_depense(montant: int, source: str, cle: str) -> MouvementVinyles:
    """Débit de `montant` Vinyles (positif). `cle` identifie la dépense : la même n'est jamais faite deux fois."""
    if montant <= 0:
        raise ValueError(f"Montant à dépenser invalide : {montant}")
    if source not in SOURCES_DEPENSE:
        raise ValueError(f"Source de dépense inconnue : {source}")
    return MouvementVinyles(source, cle, -montant)


def mouvement_apercu(montant: int) -> MouvementVinyles:
    """Outil d'aperçu : chaque crédit (ou retrait) est un mouvement distinct, gardé dans le journal."""
    return MouvementVinyles("apercu", f"apercu:{uuid.uuid4()}", montant)


def ecart_pour_fixer(solde: int, cible: int) -> int:
    """Outil d'aperçu : Vinyles à ajouter (ou retirer) pour arriver à `cible`."""
    if cible < 0:
        raise ValueError("Un solde de Vinyles ne peut pas être négatif.")
    return cible - solde
