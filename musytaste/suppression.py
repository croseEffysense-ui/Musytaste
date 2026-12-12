"""Suppression d'un compte joueur (section 7.3 du document de conception).

Toutes les données personnelles du joueur sont effacées. Dans le catalogue partagé :
- « créé par » et « premier tirage » du joueur deviennent vides (affichés « joueur supprimé ») ;
- une carte qu'il a créée est retirée seulement si plus personne n'en a besoin : aucun autre joueur ne
  la possède, ni n'a de points de maîtrise ou de pré-maîtrise dessus, et aucune carte gardée n'y est liée.
Les compteurs de tirages des cartes gardées ne changent pas.

La suppression se fait en une seule opération du dépôt (`supprimer_compte` pour le joueur lui-même,
`supprimer_joueur_par_admin` pour l'administrateur) : tout réussit ou rien ne change.
"""

from collections.abc import Iterable
from dataclasses import dataclass

from musytaste.catalogue import Entite
from musytaste.pseudo import cle as cle_pseudo

MOT_SANS_PSEUDO = "SUPPRIMER"  # à taper pour confirmer quand le joueur n'a pas de pseudo


class CompteAdministrateur(PermissionError):
    """Le compte désigné comme administrateur ne peut pas être supprimé."""


class ConfirmationIncorrecte(ValueError):
    """Le texte tapé pour confirmer n'est pas le pseudo du joueur."""


class JoueurInconnu(LookupError):
    """Ce joueur n'existe pas (ou plus)."""


class CarteRetiree(LookupError):
    """Une carte du booster vient d'être retirée du catalogue : le booster est à tirer de nouveau."""


@dataclass(frozen=True)
class Bilan:
    """Ce que la suppression a fait aux cartes que le joueur avait créées."""

    cartes_retirees: int   # retirées du catalogue
    cartes_gardees: int    # gardées, « créé par » anonymisé


def texte_de_confirmation(pseudo: str | None) -> str:
    """Ce qu'il faut taper pour confirmer : le pseudo, ou MOT_SANS_PSEUDO s'il n'y en a pas."""
    return pseudo or MOT_SANS_PSEUDO


def confirmation_valide(tape: str | None, pseudo: str | None) -> bool:
    """Majuscules et espaces autour ignorés, comme pour l'unicité des pseudos."""
    return cle_pseudo(tape or "") == cle_pseudo(texte_de_confirmation(pseudo))


def cartes_a_retirer(
    joueur_id: str, entites: Iterable[Entite], possedees_par_autres: set[str], morceaux_ecoutes_par_autres: set[str]
) -> set[str]:
    """Cartes créées par le joueur à retirer du catalogue (identifiants de carte).

    Une écoute rapporte des points au morceau, à son album et à ses artistes : une carte qui a des points
    d'un autre joueur est donc toujours liée à un morceau qu'il a écouté. Décider des morceaux, puis des
    albums, puis des artistes suffit, en gardant tout ce dont une carte gardée a besoin :
    - morceau : retiré s'il n'est ni possédé ni écouté par un autre joueur ;
    - album : retiré s'il n'est pas possédé et qu'aucun morceau gardé n'y appartient ;
    - artiste : retiré s'il n'est pas possédé et n'est crédité sur aucun album ni morceau gardé.
    """
    entites = list(entites)
    crees = {e.carte_id for e in entites if e.cree_par == joueur_id}

    def retirable(e: Entite) -> bool:
        return e.carte_id in crees and e.carte_id not in possedees_par_autres

    morceaux = [e for e in entites if e.categorie == "morceau"]
    retires = {m.carte_id for m in morceaux if retirable(m) and m.id not in morceaux_ecoutes_par_autres}
    morceaux_gardes = [m for m in morceaux if m.carte_id not in retires]

    albums_utilises = {m.album_id for m in morceaux_gardes}
    albums = [e for e in entites if e.categorie == "album"]
    retires |= {a.carte_id for a in albums if retirable(a) and a.id not in albums_utilises}
    albums_gardes = [a for a in albums if a.carte_id not in retires]

    artistes_utilises = {a for e in (*morceaux_gardes, *albums_gardes) for a in e.artistes}
    retires |= {
        e.carte_id for e in entites
        if e.categorie == "artiste" and retirable(e) and e.id not in artistes_utilises
    }
    return retires


def crees_par(joueur_id: str, entites: Iterable[Entite]) -> set[str]:
    """Cartes que ce joueur a fait entrer dans le catalogue."""
    return {e.carte_id for e in entites if e.cree_par == joueur_id}

