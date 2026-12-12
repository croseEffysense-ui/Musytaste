"""Catalogue dynamique : artistes, albums et morceaux créés à partir des écoutes des joueurs.

Le catalogue fictif fixe de la démo a été abandonné : le catalogue est vide au départ.
"""

import random
from dataclasses import dataclass
from datetime import datetime

from musytaste.ecoutes import Ecoute

# Ordre d'enregistrement : un album référence ses artistes, un morceau son album et ses artistes.
CATEGORIES_DYNAMIQUES = ("artiste", "album", "morceau")


@dataclass(frozen=True)
class Carte:
    id: str
    nom: str
    categorie: str
    categorie_label: str
    rarete: str
    sous_titre: str = ""  # artiste principal d'un album ou d'un morceau
    album: str = ""  # morceau seulement : nom de son album
    tirages: int = 0  # nombre de fois où la carte a été tirée, tous joueurs confondus


@dataclass(frozen=True)
class Entite:
    """Un artiste, un album ou un morceau du catalogue, avec ses liens et sa traçabilité."""

    categorie: str
    id: str  # identifiant de la source, ex. "spotify:track:…" ou "sim:track:…"
    nom: str
    rarete: str
    artistes: tuple[str, ...] = ()  # album et morceau : identifiants, artiste principal en premier
    album_id: str | None = None     # morceau seulement
    duree_ms: int | None = None     # morceau seulement
    isrc: str | None = None         # morceau seulement : servira à reconnaître un morceau entre sources
    cree_par: str | None = None
    cree_le: datetime | None = None
    premier_tirage_par: str | None = None
    premier_tirage_le: datetime | None = None
    tirages: int = 0  # compteur global de tirages dans les boosters

    @property
    def carte_id(self) -> str:
        return id_carte(self.categorie, self.id)


def id_carte(categorie: str, id_entite: str) -> str:
    return f"{categorie}:{id_entite}"


def decouper_id_carte(carte_id: str) -> tuple[str, str]:
    """« morceau:spotify:track:x » → (« morceau », « spotify:track:x »)."""
    categorie, id_entite = carte_id.split(":", 1)
    return categorie, id_entite


def rarete_creation(categorie: str, reglages: dict, rng: random.Random) -> str:
    """Rareté tirée au hasard à la création, selon les poids de `catalogue.rarete_creation`.

    Elle est ensuite enregistrée et ne change plus : un élément déjà présent dans le catalogue
    garde la rareté tirée par le joueur qui l'a fait entrer.
    """
    poids = reglages["catalogue"]["rarete_creation"][categorie]
    raretes = list(poids)
    return rng.choices(raretes, weights=[poids[r] for r in raretes], k=1)[0]


def cartes_d_une_ecoute(e: Ecoute) -> list[str]:
    """Identifiants de carte des artistes, de l'album et du morceau d'une écoute, sans doublon."""
    ids = [id_carte("artiste", a.id) for a in (*e.album.artistes, *e.morceau.artistes)]
    return list(dict.fromkeys(ids + [id_carte("album", e.album.id), id_carte("morceau", e.morceau.id)]))


def lot_depuis_ecoutes(ecoutes: list[Ecoute], reglages: dict, rng: random.Random | None = None) -> list[Entite]:
    """Artistes, albums et morceaux des écoutes, sans doublon, dans l'ordre d'enregistrement.

    La rareté de chaque élément est tirée ici ; elle n'est gardée que pour les éléments nouveaux.
    """
    rng = rng or random.Random()
    par_cle: dict[tuple[str, str], Entite] = {}

    def ajouter(categorie: str, id_entite: str, nom: str, **liens) -> None:
        cle = (categorie, id_entite)
        if cle not in par_cle:
            par_cle[cle] = Entite(categorie, id_entite, nom, rarete_creation(categorie, reglages, rng), **liens)

    for e in ecoutes:
        for artiste in (*e.album.artistes, *e.morceau.artistes):
            ajouter("artiste", artiste.id, artiste.nom)
        ajouter("album", e.album.id, e.album.nom, artistes=tuple(a.id for a in e.album.artistes))
        ajouter(
            "morceau", e.morceau.id, e.morceau.nom,
            artistes=tuple(a.id for a in e.morceau.artistes),
            album_id=e.album.id, duree_ms=e.morceau.duree_ms, isrc=e.morceau.isrc,
        )
    return sorted(par_cle.values(), key=lambda ent: CATEGORIES_DYNAMIQUES.index(ent.categorie))


def cartes(entites: list[Entite], reglages: dict) -> list[Carte]:
    """Les cartes tirables, une par élément du catalogue."""
    noms_artistes = {e.id: e.nom for e in entites if e.categorie == "artiste"}
    noms_albums = {e.id: e.nom for e in entites if e.categorie == "album"}
    return [
        Carte(
            e.carte_id, e.nom, e.categorie, reglages["categories"][e.categorie]["label"], e.rarete,
            noms_artistes.get(e.artistes[0], "") if e.artistes else "",
            noms_albums.get(e.album_id, "") if e.album_id else "",
            e.tirages,
        )
        for e in entites
    ]


def cartes_liees(carte_id: str, entites: list[Entite]) -> list[str]:
    """Cartes liées à une carte, sans doublon, pour sa fiche de détail :
    - morceau : son album, puis ses artistes (principal en premier) ;
    - album : ses artistes, puis ses morceaux (par nom) ;
    - artiste : les albums dont il est crédité (par nom).
    """
    par_carte = {e.carte_id: e for e in entites}
    source = par_carte.get(carte_id)
    if source is None:
        return []
    if source.categorie == "morceau":
        liees = ([id_carte("album", source.album_id)] if source.album_id else [])
        liees += [id_carte("artiste", a) for a in source.artistes]
    elif source.categorie == "album":
        morceaux = sorted((e for e in entites if e.categorie == "morceau" and e.album_id == source.id), key=lambda e: e.nom)
        liees = [id_carte("artiste", a) for a in source.artistes] + [e.carte_id for e in morceaux]
    elif source.categorie == "artiste":
        albums = sorted((e for e in entites if e.categorie == "album" and source.id in e.artistes), key=lambda e: e.nom)
        liees = [e.carte_id for e in albums]
    else:
        liees = []
    # Seulement les cartes présentes dans le catalogue, dans l'ordre, sans doublon.
    return [c for c in dict.fromkeys(liees) if c in par_carte and c != carte_id]
