"""Booster d'écoute (sections 4.1 et 8 du document de conception) : le joueur en gagne un à chaque tranche de
`recharge.ecoute` minutes d'écoute valide (statistique du joueur, 120 min au niveau 1).

Le gain est calculé à l'import, sur les écoutes nouvelles seulement (une écoute importée deux fois ne compte
qu'une fois), et enregistré dans la même opération que ces écoutes (`depot.enregistrer_ecoutes_et_boosters`).

Une écoute compte si :
- elle est valide (30 s ou plus, filtre fait avant, `ecoutes.ecoutes_valides`) ;
- sa source compte pour le booster d'écoute (`anti_triche.confiance.<c>.compte_pour_booster_ecoute`) ;
- son morceau n'a pas déjà été écouté `anti_triche.morceau_max_par_heure` fois dans l'heure qui précède
  (les écoutes déjà dans l'historique comptent dans ce nombre).
Sa durée est celle de l'écoute (pour Spotify : estimée, au plus la longueur du morceau, section 7.2).

Le reste au-delà d'une tranche est reporté sur la suivante. Bloqué (réserve `reserve.ecoute` pleine, ou
`boosters_par_jour.ecoute` déjà gagnés ce jour de jeu) : les minutes remplissent la jauge jusqu'à une tranche
complète, puis sont perdues ; le booster est donné à la première écoute comptée après la fin du blocage.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from musytaste import maitrise
from musytaste.ecoutes import EcouteHistorique
from musytaste.progression import GainXP
from musytaste.stats_joueur import stat_joueur

PREFIXE = "ecoute:"  # clé d'un booster d'écoute ouvert : « ecoute:<numéro> » (unique par joueur en base)
SOURCE_XP = "booster_ecoute"


@dataclass(frozen=True)
class EtatEcoute:
    """Où en est le joueur vers son prochain booster d'écoute. `version` change à chaque import : deux imports
    au même moment ne peuvent pas compter les mêmes minutes (le second recalcule)."""

    secondes: int = 0                       # acquises vers le prochain booster (report compris)
    tranche_debut: datetime | None = None   # début de la première écoute de la tranche en cours
    version: int = 0


@dataclass(frozen=True)
class BoosterEcoute:
    """Un booster d'écoute gagné : sa tranche d'écoute (« Ton écoute ») et son jour de jeu (plafond par jour)."""

    numero: int            # 1, 2, 3… pour ce joueur ; sa clé d'ouverture est « ecoute:<numero> »
    debut: datetime        # début de la première écoute de la tranche
    fin: datetime          # fin de l'écoute qui a complété la tranche
    jour: date             # jour de jeu de `fin`
    gagne_le: datetime | None = None  # moment de l'import ; rempli par le dépôt
    ouvert: bool = field(default=False, compare=False)

    @property
    def cle(self) -> str:
        return f"{PREFIXE}{self.numero}"


@dataclass(frozen=True)
class Gains:
    etat: EtatEcoute                       # état après l'import (même version : le dépôt l'augmente)
    boosters: tuple[BoosterEcoute, ...]    # boosters gagnés par cet import
    secondes_comptees: int = 0
    secondes_perdues: int = 0              # réserve pleine ou plafond du jour atteint


def jour_de_jeu(moment: datetime, reglages: dict) -> date:
    return moment.astimezone(ZoneInfo(reglages["temps"]["fuseau_horaire"])).date()


def seuil_secondes(niveau: int, reglages: dict) -> int:
    return int(stat_joueur("recharge.ecoute", niveau, reglages) * 60)


def source_compte(confiance: str, reglages: dict) -> bool:
    return bool(reglages["anti_triche"]["confiance"].get(confiance, {}).get("compte_pour_booster_ecoute", False))


def ecoutes_comptees(
    nouvelles: list[EcouteHistorique], historique: list[EcouteHistorique], reglages: dict,
) -> list[EcouteHistorique]:
    """Écoutes nouvelles qui rapportent des minutes, triées par fin : bonne source et au plus
    `morceau_max_par_heure` écoutes du même morceau sur l'heure glissante qui précède son début."""
    maximum = reglages["anti_triche"]["morceau_max_par_heure"]
    debuts: dict[str, list[datetime]] = {}
    for e in historique:
        debuts.setdefault(e.morceau_id, []).append(e.debut)
    comptees = []
    for e in sorted(nouvelles, key=lambda e: e.fin):
        if not source_compte(e.confiance, reglages):
            continue
        avant = debuts.setdefault(e.morceau_id, [])
        if sum(1 for d in avant if e.debut - timedelta(hours=1) < d <= e.debut) >= maximum:
            continue
        avant.append(e.debut)
        comptees.append(e)
    return comptees


def calculer_gains(
    etat: EtatEcoute, nouvelles: list[EcouteHistorique], historique: list[EcouteHistorique],
    deja_gagnes: list[BoosterEcoute], niveau: int, reglages: dict,
) -> Gains:
    """Minutes des écoutes `nouvelles` (absentes de `historique`), tranches complétées, report et blocages.
    `deja_gagnes` : tous les boosters d'écoute du joueur (pour la réserve, le plafond du jour et la numérotation)."""
    seuil = seuil_secondes(niveau, reglages)
    reserve = stat_joueur("reserve.ecoute", niveau, reglages)
    par_jour_max = stat_joueur("boosters_par_jour.ecoute", niveau, reglages)
    disponibles = sum(1 for b in deja_gagnes if not b.ouvert)
    par_jour: dict[date, int] = {}
    for b in deja_gagnes:
        par_jour[b.jour] = par_jour.get(b.jour, 0) + 1
    numero = max((b.numero for b in deja_gagnes), default=0)

    secondes, debut = etat.secondes, etat.tranche_debut
    gagnes, comptees, perdues = [], 0, 0
    for e in ecoutes_comptees(nouvelles, historique, reglages):
        jour = jour_de_jeu(e.fin, reglages)
        duree = int(round(e.duree_ecoutee_s))
        debut = debut or e.debut
        secondes += duree
        comptees += duree
        while secondes >= seuil and disponibles < reserve and par_jour.get(jour, 0) < par_jour_max:
            numero += 1
            gagnes.append(BoosterEcoute(numero, debut, e.fin, jour))
            secondes -= seuil
            disponibles += 1
            par_jour[jour] = par_jour.get(jour, 0) + 1
            debut = e.debut if secondes else None  # le reste vient de cette écoute
        if secondes > seuil:  # bloqué : la jauge s'arrête à une tranche complète
            perdues += secondes - seuil
            comptees -= secondes - seuil
            secondes = seuil
    return Gains(EtatEcoute(secondes, debut, etat.version), tuple(gagnes), comptees, perdues)


def bloque(etat: EtatEcoute, boosters: list[BoosterEcoute], niveau: int, maintenant: datetime, reglages: dict) -> str | None:
    """Pourquoi les minutes ne comptent plus en ce moment : "reserve", "jour", ou None."""
    if sum(1 for b in boosters if not b.ouvert) >= stat_joueur("reserve.ecoute", niveau, reglages):
        return "reserve"
    aujourd_hui = jour_de_jeu(maintenant, reglages)
    if sum(1 for b in boosters if b.jour == aujourd_hui) >= stat_joueur("boosters_par_jour.ecoute", niveau, reglages):
        return "jour"
    return None


def perimetre_ton_ecoute(
    booster: BoosterEcoute, historique: list[EcouteHistorique], entites: list, reglages: dict,
) -> set[str]:
    """Réserve « Ton écoute » du booster : morceaux, albums et artistes des écoutes de sa tranche."""
    tranche = [e for e in historique if booster.debut <= e.debut and e.fin <= booster.fin]
    return set(maitrise.cartes_ecoutees(tranche, entites, reglages))


def gain_xp_du_booster(booster: BoosterEcoute, boosters: list[BoosterEcoute], reglages: dict) -> list[GainXP]:
    """XP du booster d'écoute : seulement pour les `booster_ecoute_max_par_jour` premiers gagnés le même jour.
    Clé unique par booster : rouvrir ou relancer ne la redonne pas."""
    conf = reglages["progression"]["xp"]
    rang = sum(1 for b in boosters if b.jour == booster.jour and b.numero <= booster.numero)
    if rang > conf["booster_ecoute_max_par_jour"]:
        return []
    return [GainXP(SOURCE_XP, f"{SOURCE_XP}:{booster.numero}", conf["booster_ecoute"])]
