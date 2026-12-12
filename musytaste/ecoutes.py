"""Écoutes au format commun (section 7.2 du document de conception), quelle que soit leur source.

Contient aussi le générateur d'écoutes simulées, avec des noms inventés, pour l'aperçu et les tests.
"""

import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta

MOTS_A = [
    "Néon", "Velours", "Cobalt", "Minuit", "Orage", "Satellite", "Lagune", "Ambre",
    "Écho", "Cristal", "Fauve", "Polaris", "Aurore", "Sirocco", "Vinyle", "Comète",
]
MOTS_B = [
    "Club", "Collectif", "Express", "Paradis", "Machine", "Rivage", "Station", "Boulevard",
    "Lumière", "Tempête", "Mirage", "Atlas", "Galaxie", "Tropique", "Pulsar", "Horizon",
]

SOURCE_SIMULATION = "simulation"
GRAINE_CATALOGUE_FICTIF = 2026  # même univers fictif pour tous les joueurs simulés


@dataclass(frozen=True)
class ArtisteSource:
    id: str  # identifiant préfixé par la source, ex. "spotify:artist:…"
    nom: str


@dataclass(frozen=True)
class AlbumSource:
    id: str
    nom: str
    artistes: tuple[ArtisteSource, ...]  # artiste principal en premier


@dataclass(frozen=True)
class MorceauSource:
    id: str
    nom: str
    duree_ms: int
    artistes: tuple[ArtisteSource, ...]  # artiste principal en premier
    isrc: str | None = None


@dataclass(frozen=True)
class Ecoute:
    """Une écoute : morceau (avec ses artistes), album, début, durée écoutée, source, confiance."""

    morceau: MorceauSource
    album: AlbumSource
    debut: datetime
    duree_ecoutee_s: float | None  # None : durée inconnue
    source: str
    confiance: str
    duree_estimee: bool = False  # True quand la source ne donne pas la durée (Spotify)


@dataclass(frozen=True)
class EcouteHistorique:
    """Une écoute valide gardée dans l'historique d'un joueur : de quoi calculer la maîtrise.

    Le morceau renvoie au catalogue (son album et ses artistes y sont). Une même écoute importée
    deux fois (Spotify rend les 50 dernières à chaque import) est reconnue par (morceau, fin).
    `importee_le` : moment où elle est entrée dans l'historique (récapitulatif d'absence, `recapitulatif`) ;
    rempli par le dépôt, ignoré dans les comparaisons.
    """

    morceau_id: str
    debut: datetime
    duree_ecoutee_s: float
    source: str
    confiance: str
    duree_estimee: bool = False
    importee_le: datetime | None = field(default=None, compare=False)

    @property
    def fin(self) -> datetime:
        return self.debut + timedelta(seconds=self.duree_ecoutee_s)

    @classmethod
    def depuis(cls, ecoute: Ecoute) -> "EcouteHistorique":
        return cls(ecoute.morceau.id, ecoute.debut, ecoute.duree_ecoutee_s, ecoute.source, ecoute.confiance,
                   ecoute.duree_estimee)


def confiance_de(source: str, reglages: dict) -> str:
    for niveau, info in reglages["anti_triche"]["confiance"].items():
        if source in info["sources"]:
            return niveau
    raise ValueError(f"Source d'écoute inconnue : {source}")


def ecoutes_valides(ecoutes: list[Ecoute], reglages: dict) -> list[Ecoute]:
    """Garde les écoutes d'au moins `ecoute_valide_secondes` ; une durée inconnue est exclue."""
    seuil = reglages["anti_triche"]["ecoute_valide_secondes"]
    return [e for e in ecoutes if e.duree_ecoutee_s is not None and e.duree_ecoutee_s >= seuil]


def _nom(rng: random.Random) -> str:
    return f"{rng.choice(MOTS_A)} {rng.choice(MOTS_B)}"


def univers_fictif(reglages: dict) -> list[tuple[MorceauSource, AlbumSource]]:
    """Artistes, albums et morceaux inventés, toujours les mêmes : deux joueurs simulés se recoupent."""
    conf = reglages["apercu"]
    rng = random.Random(GRAINE_CATALOGUE_FICTIF)
    artistes = [ArtisteSource(f"sim:artist:{i}", _nom(rng)) for i in range(conf["artistes_fictifs"])]
    albums = []
    for i in range(conf["albums_fictifs"]):
        # Un album sur trois est une collaboration de deux artistes.
        nb = 2 if i % 3 == 0 else 1
        albums.append(AlbumSource(f"sim:album:{i}", _nom(rng), tuple(rng.sample(artistes, nb))))
    seuil_ms = reglages["anti_triche"]["ecoute_valide_secondes"] * 1000
    morceaux = []
    for i in range(conf["morceaux_fictifs"]):
        album = albums[i % len(albums)]
        invites = [a for a in artistes if a not in album.artistes]
        # Un morceau sur quatre a un artiste invité (featuring).
        artistes_morceau = album.artistes + ((rng.choice(invites),) if i % 4 == 0 else ())
        duree_ms = rng.randint(2 * seuil_ms, 12 * seuil_ms)
        morceaux.append((MorceauSource(f"sim:track:{i}", _nom(rng), duree_ms, artistes_morceau), album))
    return morceaux


def ecoutes_simulees(reglages: dict, rng: random.Random, maintenant: datetime) -> list[Ecoute]:
    """Écoutes fictives récentes, dont une part trop courtes pour être valides."""
    conf = reglages["apercu"]
    seuil = reglages["anti_triche"]["ecoute_valide_secondes"]
    univers = univers_fictif(reglages)
    confiance = confiance_de(SOURCE_SIMULATION, reglages)
    ecoutes, fin = [], maintenant
    for _ in range(conf["ecoutes_simulees"]):
        morceau, album = rng.choice(univers)
        if rng.random() * 100 < conf["part_ecoutes_courtes_pct"]:
            duree = rng.uniform(1, seuil - 1)
        else:
            duree = rng.uniform(seuil, morceau.duree_ms / 1000)
        debut = fin - timedelta(seconds=duree)
        ecoutes.append(Ecoute(morceau, album, debut, duree, SOURCE_SIMULATION, confiance))
        fin = debut
    return ecoutes
