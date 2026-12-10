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
