"""Maîtrise des cartes : points gagnés par l'écoute réelle (section 2.3 du document de conception).

La maîtrise n'est pas stockée : elle est recalculée à partir de l'historique d'écoute du joueur et
des dates d'obtention de ses cartes. Le calcul reste ainsi juste même quand une écoute est importée
en retard, et une règle corrigée s'applique à tout l'historique.

Règles appliquées :
- Artiste : points par écoute valide d'un morceau où il est crédité (featurings compris).
- Morceau : points par écoute qui dépasse une part de sa durée.
- Album : points par morceau distinct écouté (une seule fois par morceau).
- Seuils : ceux de la catégorie, multipliés selon la rareté de la carte (`multiplicateur_rarete`),
  arrondis à l'entier supérieur. Plus une carte est rare, plus ses paliers demandent de points.
- Pré-maîtrise : les points gagnés avant d'obtenir la carte sont gardés, puis appliqués à
  l'obtention, plafonnés au palier `pre_maitrise_plafond` (Or). Les points suivants s'ajoutent sans plafond.

Pas encore appliqués : bonus « album en entier », plafond quotidien par carte, limite de 3 écoutes
d'un même morceau par heure, bonus des doublons.
"""

import math
from dataclasses import dataclass
from datetime import datetime

from musytaste.catalogue import Entite, id_carte
from musytaste.ecoutes import EcouteHistorique


@dataclass(frozen=True)
class Maitrise:
    points: int                  # carte obtenue : points de maîtrise ; sinon : pré-maîtrise qui sera appliquée
    palier: str | None           # None : carte pas encore obtenue
    seuil_suivant: int | None    # None : dernier palier atteint
    palier_suivant: str | None
    en_attente: int = 0          # carte pas encore obtenue : tous les points gagnés, avant plafond

    @property
    def obtenue(self) -> bool:
        return self.palier is not None


def seuils(categorie: str, rarete: str, reglages: dict) -> list[int]:
    """Seuils des paliers d'une carte : ceux de sa catégorie (« album_label_genre_producteur » couvre
    album, label, genre…), multipliés selon sa rareté et arrondis à l'entier supérieur."""
    conf = reglages["maitrise"]
    multiplicateur = conf["multiplicateur_rarete"][rarete]
    for cle, valeurs in conf["seuils"].items():
        if categorie in cle.split("_"):
            return [math.ceil(v * multiplicateur) for v in valeurs]
    raise KeyError(f"Pas de seuils de maîtrise pour la catégorie {categorie}")


def plafond_pre_maitrise(categorie: str, rarete: str, reglages: dict) -> int:
    conf = reglages["maitrise"]
    return seuils(categorie, rarete, reglages)[conf["paliers"].index(conf["pre_maitrise_plafond"])]


def palier_de(categorie: str, rarete: str, points: int, reglages: dict) -> Maitrise:
    """Palier atteint par une carte obtenue avec ce nombre de points (premier palier, Vierge, dès 0)."""
    paliers, valeurs = reglages["maitrise"]["paliers"], seuils(categorie, rarete, reglages)
    rang = max(i for i, seuil in enumerate(valeurs) if points >= seuil)
    if rang + 1 < len(paliers):
        return Maitrise(points, paliers[rang], valeurs[rang + 1], paliers[rang + 1])
    return Maitrise(points, paliers[rang], None, None)


def points_gagnes(
    historique: list[EcouteHistorique], entites: list[Entite], reglages: dict
) -> dict[str, list[tuple[datetime, int]]]:
    """Pour chaque carte, les points gagnés par l'écoute : (moment, points), dans l'ordre des écoutes."""
    conf = reglages["maitrise"]
    points = conf["points"]
    seuil_valide = reglages["anti_triche"]["ecoute_valide_secondes"]
    morceaux = {e.id: e for e in entites if e.categorie == "morceau"}
    gains: dict[str, list[tuple[datetime, int]]] = {}
    morceaux_deja_ecoutes: set[str] = set()

    def gagner(carte_id: str, moment: datetime, n: int) -> None:
        gains.setdefault(carte_id, []).append((moment, n))

    for ecoute in sorted(historique, key=lambda e: e.fin):
        morceau = morceaux.get(ecoute.morceau_id)
        if morceau is None or ecoute.duree_ecoutee_s < seuil_valide:
            continue
        moment = ecoute.fin
        for artiste in dict.fromkeys(morceau.artistes):
            gagner(id_carte("artiste", artiste), moment, points["artiste_par_ecoute"])
        if morceau.duree_ms and ecoute.duree_ecoutee_s * 1000 > morceau.duree_ms * conf["morceau_part_ecoutee_min_pct"] / 100:
            gagner(morceau.carte_id, moment, points["morceau_par_ecoute"])
        if morceau.album_id and morceau.id not in morceaux_deja_ecoutes:
            gagner(id_carte("album", morceau.album_id), moment, points["album_par_morceau_distinct"])
        morceaux_deja_ecoutes.add(morceau.id)
    return gains


def cartes_ecoutees(historique: list[EcouteHistorique], entites: list[Entite], reglages: dict) -> dict[str, int]:
    """Cartes que le joueur a écoutées (périmètre du booster « Mon catalogue ») et leur nombre d'écoutes
    valides : le morceau, son album et tous ses artistes, featurings compris, quelle que soit la part écoutée."""
    seuil_valide = reglages["anti_triche"]["ecoute_valide_secondes"]
    morceaux = {e.id: e for e in entites if e.categorie == "morceau"}
    ecoutes: dict[str, int] = {}
    for ecoute in historique:
        morceau = morceaux.get(ecoute.morceau_id)
        if morceau is None or ecoute.duree_ecoutee_s < seuil_valide:
            continue
        ids = [morceau.carte_id, *(id_carte("artiste", a) for a in dict.fromkeys(morceau.artistes))]
        if morceau.album_id:
            ids.append(id_carte("album", morceau.album_id))
        for carte_id in ids:
            ecoutes[carte_id] = ecoutes.get(carte_id, 0) + 1
    return ecoutes


def calculer(
    historique: list[EcouteHistorique],
    entites: list[Entite],
    obtentions: dict[str, datetime],
    reglages: dict,
) -> dict[str, Maitrise]:
    """Maîtrise de chaque carte obtenue, et pré-maîtrise des cartes écoutées mais pas encore obtenues.

    `obtentions` : date de première obtention de chaque carte du joueur.
    """
    gains = points_gagnes(historique, entites, reglages)
    raretes = {e.carte_id: e.rarete for e in entites}
    sans_rarete = reglages["raretes"]["ordre"][0]  # carte absente du catalogue : seuils de base
    resultat = {}
    for carte_id in set(gains) | set(obtentions):
        categorie = carte_id.split(":", 1)[0]
        rarete = raretes.get(carte_id, sans_rarete)
        plafond = plafond_pre_maitrise(categorie, rarete, reglages)
        obtenue_le = obtentions.get(carte_id)
        evenements = gains.get(carte_id, [])
        if obtenue_le is None:
            total = sum(n for _, n in evenements)
            resultat[carte_id] = Maitrise(min(total, plafond), None, None, None, en_attente=total)
            continue
        avant = sum(n for moment, n in evenements if moment < obtenue_le)
        apres = sum(n for moment, n in evenements if moment >= obtenue_le)
        resultat[carte_id] = palier_de(categorie, rarete, min(avant, plafond) + apres, reglages)
    return resultat
