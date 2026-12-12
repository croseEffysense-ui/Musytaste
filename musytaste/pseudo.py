"""Pseudo des joueurs : unique, longueur et caractères autorisés lus dans `joueurs.pseudo` des réglages.

L'unicité ne tient pas compte des majuscules (« Camille » et « camille » sont le même pseudo).
Elle est vérifiée ici pour un message clair, et garantie par un index unique en base.
"""

import re
from collections.abc import Callable


class PseudoInvalide(ValueError):
    pass


class PseudoPris(ValueError):
    pass


def nettoyer(texte: str) -> str:
    return (texte or "").strip()


def cle(pseudo: str) -> str:
    """Forme comparée pour l'unicité."""
    return nettoyer(pseudo).lower()


def erreur(pseudo: str, reglages: dict) -> str | None:
    """Raison du refus d'un pseudo déjà nettoyé, ou None s'il est valide (hors unicité)."""
    conf = reglages["joueurs"]["pseudo"]
    if not conf["longueur_min"] <= len(pseudo) <= conf["longueur_max"]:
        return f"Le pseudo doit faire entre {conf['longueur_min']} et {conf['longueur_max']} caractères."
    if not re.fullmatch(f"[{conf['caracteres_autorises']}]+", pseudo):
        return f"Caractères autorisés : {conf['description_caracteres']}."
    return None


def suggerer(nom: str | None, est_pris: Callable[[str], bool], reglages: dict) -> str:
    """Pseudo libre proposé à partir du nom Spotify : caractères non autorisés retirés,
    espaces remplacés par « _ », puis un numéro (2, 3…) s'il est déjà pris."""
    conf = reglages["joueurs"]["pseudo"]
    base = re.sub(rf"[^\s{conf['caracteres_autorises']}]", "", nom or "")  # \s d'abord : la liste finit par « - »
    base = re.sub(r"\s+", "_", base.strip())[: conf["longueur_max"]]
    if erreur(base, reglages):
        base = conf["par_defaut"]
    proposition, numero = base, 1
    while est_pris(proposition):
        numero += 1
        proposition = base[: conf["longueur_max"] - len(str(numero))] + str(numero)
    return proposition
