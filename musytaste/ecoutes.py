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


def absentes_de_l_historique(ecoutes: list[EcouteHistorique], historique: list[EcouteHistorique]) -> list[EcouteHistorique]:
    """Écoutes pas encore dans l'historique, sans doublon : même morceau et fin à moins d'une seconde près
    (la base garde la durée en nombre réel, la fin recalculée peut différer d'une fraction de seconde)."""
    fins: dict[str, list[datetime]] = {}
    for e in historique:
        fins.setdefault(e.morceau_id, []).append(e.fin)
    resultat = []
    for e in ecoutes:
        deja = fins.setdefault(e.morceau_id, [])
        if any(abs((f - e.fin).total_seconds()) < 1 for f in deja):
            continue
        deja.append(e.fin)
        resultat.append(e)
    return resultat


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


def ecoutes_simulees_continues(reglages: dict, rng: random.Random, maintenant: datetime, minutes: float,
                               historique: list[EcouteHistorique] = (), connus: set[str] = frozenset()) -> list[Ecoute]:
    """Écoutes fictives valides, en entier et à la suite, qui durent `minutes` en tout et finissent `maintenant`
    (durées en secondes entières ; la dernière prend le reste s'il serait trop court). Les morceaux viennent de
    l'univers fictif, mélangé, les morceaux `connus` (déjà au catalogue) d'abord : ils ne créent pas de carte, donc
    le plafond de cartes créées par jour ne retient aucune de leurs écoutes. Un morceau n'est pris que s'il a moins de
    `morceau_max_par_heure` écoutes commencées dans l'heure qui précède : toutes les minutes comptent."""
    seuil = reglages["anti_triche"]["ecoute_valide_secondes"]
    maximum = reglages["anti_triche"]["morceau_max_par_heure"]
    confiance = confiance_de(SOURCE_SIMULATION, reglages)
    debuts: dict[str, list[datetime]] = {}
    fins: dict[str, list[datetime]] = {}  # une écoute du même morceau finie à la même seconde serait un doublon
    for e in historique:
        debuts.setdefault(e.morceau_id, []).append(e.debut)
        fins.setdefault(e.morceau_id, []).append(e.fin)
    univers = univers_fictif(reglages)
    rng.shuffle(univers)

    def duree_de(morceau: MorceauSource) -> int:
        duree = min(morceau.duree_ms // 1000, reste)
        return reste if reste - duree < seuil else duree  # un reste trop court pour être valide : celle-ci le prend

    def libre(morceau: MorceauSource, debut: datetime) -> bool:
        fin = debut + timedelta(seconds=duree_de(morceau))
        return (sum(debut - timedelta(hours=1) < d <= debut for d in debuts.get(morceau.id, ())) < maximum
                and all(abs((f - fin).total_seconds()) >= 2 for f in fins.get(morceau.id, ())))

    reste = int(minutes * 60)
    debut, ecoutes = maintenant - timedelta(seconds=reste), []
    while reste >= seuil:
        libres = [(m, a) for m, a in univers if libre(m, debut)] or univers
        morceau, album = min(libres, key=lambda paire: paire[0].id not in connus)  # un morceau connu d'abord
        duree = duree_de(morceau)
        ecoutes.append(Ecoute(morceau, album, debut, duree, SOURCE_SIMULATION, confiance))
        debuts.setdefault(morceau.id, []).append(debut)
        univers.append(univers.pop(univers.index((morceau, album))))  # au bout de la file
        debut, reste = debut + timedelta(seconds=duree), reste - duree
    return ecoutes
