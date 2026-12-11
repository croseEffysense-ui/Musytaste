"""Aides partagées par les tests : joueurs fictifs dans l'état voulu."""

import copy
from datetime import datetime, timezone

from musytaste import progression

DEBUT = datetime(2026, 1, 1, tzinfo=timezone.utc)  # avant toutes les dates des tests


def debloquer_boosters(depot, joueur_id: str, reglages: dict) -> str:
    """Le joueur reçoit l'XP de tutoriel, comme après la fenêtre explicative du parcours : il atteint le
    niveau du booster quotidien (règle de cohérence `coherence.parcours`). Rend `joueur_id`."""
    depot.gagner_xp(joueur_id, [progression.gain_tutoriel(reglages)], DEBUT)
    return joueur_id


def boosters_des_le_niveau_1(reglages: dict) -> dict:
    """Copie des réglages où le booster du jour est débloqué dès le niveau 1. Pour les tests qui comptent
    l'XP au point près avec des joueurs neufs ; le niveau requis est testé dans `test_deblocages.py`."""
    copie = copy.deepcopy(reglages)
    copie["progression"]["deblocages"]["booster_quotidien"] = 1
    return copie


def cartes_attendues(depot, joueur_id: str, type_booster: str, reglages: dict) -> int:
    """Cartes d'un booster de ce joueur : sa statistique `cartes_par_booster` à son niveau actuel."""
    from musytaste import jeu
    from musytaste.booster import nombre_de_cartes

    return nombre_de_cartes(type_booster, jeu.niveau_du_joueur(depot, joueur_id, reglages), reglages)


def minutes_d_ecoute(profil: dict, reglages: dict) -> float:
    """Minutes d'écoute par jour d'un profil de simulation : celles qui lui donnent, au niveau 1, ses
    `boosters_ecoute_par_jour` (section 4.1 : recharge du plein rendement, puis `minutes_par_booster_au_dela`)."""
    from musytaste.stats_joueur import stat_joueur

    conf = reglages["boosters"]["ecoute"]
    n = min(profil["boosters_ecoute_par_jour"], conf["max_par_jour"])
    pleins = min(n, conf["plein_rendement_par_jour"])
    return pleins * stat_joueur("recharge.ecoute", 1, reglages) + (n - pleins) * conf["minutes_par_booster_au_dela"]


def boosters_ecoute_par_jour(minutes: float, niveau: int, reglages: dict) -> int:
    """Boosters d'écoute gagnés en `minutes` d'écoute au niveau donné (le booster d'écoute n'est pas encore
    codé : modèle de la section 4.1, avec la recharge du joueur)."""
    from musytaste.stats_joueur import stat_joueur

    conf = reglages["boosters"]["ecoute"]
    recharge = stat_joueur("recharge.ecoute", niveau, reglages)
    pleins = min(conf["plein_rendement_par_jour"], int(minutes // recharge))
    reste = minutes - pleins * recharge
    au_dela = int(reste // conf["minutes_par_booster_au_dela"]) if pleins == conf["plein_rendement_par_jour"] else 0
    return min(conf["max_par_jour"], pleins + au_dela)


def mettre_au_niveau(depot, joueur_id: str, niveau: int, reglages: dict) -> str:
    """Le joueur reçoit l'XP qui lui manque pour atteindre `niveau` (gain de test, clé unique). Rend `joueur_id`."""
    manque = progression.xp_pour_niveau(niveau, reglages) - depot.xp_joueur(joueur_id)
    if manque > 0:
        depot.gagner_xp(joueur_id, [progression.GainXP("test", f"test:niveau:{niveau}", manque)], DEBUT)
    return joueur_id
