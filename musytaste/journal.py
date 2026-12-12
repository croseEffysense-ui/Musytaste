"""Journal des cartes créées, pour l'administrateur : qui a fait entrer quelle carte dans le catalogue, et quand.

Python pur : aucune dépendance à Streamlit. Les filtres, le tri (plus récente d'abord) et la pagination sont
les mêmes pour les deux dépôts : DepotMemoire s'appuie sur les fonctions de ce module, DepotSupabase sur les
fonctions SQL `journal_cartes_creees` et `totaux_creations`, qui suivent les mêmes règles.
Réservé à l'administrateur : vérifié ici (`page`, `totaux`, `export_csv`) et par la base.
"""

import csv
import io
import math
from dataclasses import dataclass
from datetime import datetime

from musytaste.admin import AccesRefuse, est_admin
from musytaste.catalogue import Entite


@dataclass(frozen=True)
class Filtres:
    """Tous facultatifs. Période : `du` compris, `au` exclu (dates avec fuseau)."""

    joueur: str | None = None
    categorie: str | None = None   # artiste, album ou morceau
    rarete: str | None = None
    du: datetime | None = None
    au: datetime | None = None


@dataclass(frozen=True)
class Creation:
    """Une ligne du journal. `createur_id` vide : créateur supprimé (« joueur supprimé »)."""

    cree_le: datetime | None
    createur_id: str | None
    createur: str | None   # pseudo, sinon nom Spotify
    categorie: str
    id: str
    nom: str
    rarete: str


@dataclass(frozen=True)
class Total:
    createur_id: str | None
    createur: str | None
    cartes: int


@dataclass(frozen=True)
class Page:
    creations: list[Creation]
    numero: int      # à partir de 1, ramené dans [1, pages]
    pages: int       # au moins 1, même sans résultat
    total: int       # cartes correspondant aux filtres, toutes pages confondues


def retient(entite: Entite, filtres: Filtres) -> bool:
    if filtres.joueur is not None and entite.cree_par != filtres.joueur:
        return False
    if filtres.categorie is not None and entite.categorie != filtres.categorie:
        return False
    if filtres.rarete is not None and entite.rarete != filtres.rarete:
        return False
    if filtres.du is not None and (entite.cree_le is None or entite.cree_le < filtres.du):
        return False
    if filtres.au is not None and (entite.cree_le is None or entite.cree_le >= filtres.au):
        return False
    return True


def trier(entites: list[Entite]) -> list[Entite]:
    """Plus récente d'abord ; à date égale, ordre stable par type puis identifiant (comme la base)."""
    par_cle = sorted(entites, key=lambda e: (e.categorie, e.id))
    return sorted(par_cle, key=lambda e: e.cree_le.timestamp() if e.cree_le else float("-inf"), reverse=True)


def creations(entites: list[Entite], filtres: Filtres, noms: dict[str, str | None]) -> list[Creation]:
    """Cartes retenues par les filtres, triées. `noms` : identifiant joueur -> pseudo (ou nom Spotify)."""
    return [
        Creation(e.cree_le, e.cree_par, noms.get(e.cree_par) if e.cree_par else None, e.categorie, e.id, e.nom, e.rarete)
        for e in trier([e for e in entites if retient(e, filtres)])
    ]


def totaux_par_joueur(liste: list[Creation]) -> list[Total]:
    """Cartes créées par joueur, du plus grand nombre au plus petit (puis par nom)."""
    comptes: dict[str | None, Total] = {}
    for c in liste:
        avant = comptes.get(c.createur_id)
        comptes[c.createur_id] = Total(c.createur_id, c.createur, (avant.cartes if avant else 0) + 1)
    return sorted(comptes.values(), key=lambda t: (-t.cartes, (t.createur or "").casefold(), t.createur_id or ""))


def nombre_de_pages(total: int, par_page: int) -> int:
    return max(1, math.ceil(total / par_page))


def numero_valide(numero: int, total: int, par_page: int) -> int:
    """Page demandée ramenée entre la première et la dernière (filtres changés, cartes supprimées...)."""
    return min(max(1, numero), nombre_de_pages(total, par_page))


def _verifier(joueur_id: str | None, admin_id: str | None) -> None:
    if not est_admin(joueur_id, admin_id):
        raise AccesRefuse("Le journal des cartes créées est réservé à l'administrateur.")


def totaux(depot, joueur_id: str | None, admin_id: str | None, filtres: Filtres) -> list[Total]:
    _verifier(joueur_id, admin_id)
    return depot.totaux_creations(joueur_id, filtres)


def page(depot, joueur_id: str | None, admin_id: str | None, filtres: Filtres, numero: int,
         reglages: dict) -> tuple[Page, list[Total]]:
    """Une page du journal et les totaux par joueur pour les mêmes filtres. Lève AccesRefuse sauf pour
    l'administrateur."""
    _verifier(joueur_id, admin_id)
    par_page = reglages["administration"]["journal_cartes_par_page"]
    liste_totaux = depot.totaux_creations(joueur_id, filtres)
    total = sum(t.cartes for t in liste_totaux)
    numero = numero_valide(numero, total, par_page)
    lignes = depot.journal_cartes_creees(joueur_id, filtres, par_page, (numero - 1) * par_page)
    return Page(lignes, numero, nombre_de_pages(total, par_page), total), liste_totaux


def en_csv(liste: list[Creation], noms_categories: dict[str, str], noms_raretes: dict[str, str],
           fuseau) -> str:
    """Le journal en CSV (séparateur « ; », lisible par un tableur français), dates dans `fuseau`."""
    tampon = io.StringIO()
    ecrivain = csv.writer(tampon, delimiter=";")
    ecrivain.writerow(["Date", "Créateur", "Type", "Nom", "Rareté", "Identifiant"])
    for c in liste:
        ecrivain.writerow([
            c.cree_le.astimezone(fuseau).strftime("%d/%m/%Y %H:%M") if c.cree_le else "",
            c.createur or ("joueur supprimé" if c.createur_id is None else c.createur_id),
            noms_categories.get(c.categorie, c.categorie), c.nom, noms_raretes.get(c.rarete, c.rarete), c.id,
        ])
    return tampon.getvalue()


def export_csv(depot, joueur_id: str | None, admin_id: str | None, filtres: Filtres, reglages: dict, fuseau,
               noms_categories: dict[str, str], noms_raretes: dict[str, str]) -> tuple[str, int]:
    """(CSV, nombre de lignes) des cartes retenues par les filtres, au plus `journal_export_max`."""
    _verifier(joueur_id, admin_id)
    liste = depot.journal_cartes_creees(joueur_id, filtres, reglages["administration"]["journal_export_max"], 0)
    return en_csv(liste, noms_categories, noms_raretes, fuseau), len(liste)
