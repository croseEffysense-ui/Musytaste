"""Lecture du fichier de réglages : tous les chiffres du jeu viennent d'ici.

`charger` lit `config/reglages.json`, la référence par défaut (seule source des tests et des simulations).
L'administrateur peut modifier des valeurs depuis l'app : elles sont gardées en base et appliquées
par-dessus le fichier par `effectifs`.
"""

import copy
import json
from functools import lru_cache
from pathlib import Path

CHEMIN_REGLAGES = Path(__file__).resolve().parent.parent / "config" / "reglages.json"


@lru_cache
def charger(chemin: Path = CHEMIN_REGLAGES) -> dict:
    return json.loads(Path(chemin).read_text(encoding="utf-8"))


def lire(reglages: dict, chemin: str):
    """Valeur au chemin « a.b.c » ; KeyError s'il n'existe pas."""
    valeur = reglages
    for cle in chemin.split("."):
        if not isinstance(valeur, dict):
            raise KeyError(chemin)
        valeur = valeur[cle]
    return valeur


def appliquer(defauts: dict, modifiees: dict) -> tuple[dict, list[str]]:
    """Copie de `defauts` avec chaque valeur modifiée écrite à son chemin.

    Rend aussi les chemins ignorés parce qu'ils n'existent pas (ou plus) dans `defauts` :
    une valeur modifiée n'ajoute jamais de clé.
    """
    reglages, ignores = copy.deepcopy(defauts), []
    for chemin, valeur in modifiees.items():
        *parents, cle = chemin.split(".")
        try:
            parent = lire(reglages, ".".join(parents)) if parents else reglages
        except KeyError:
            parent = None
        if not isinstance(parent, dict) or cle not in parent:
            ignores.append(chemin)
            continue
        parent[cle] = copy.deepcopy(valeur)
    return reglages, ignores


def effectifs(depot, defauts: dict | None = None) -> tuple[dict, str | None]:
    """Réglages du jeu : `defauts` (le fichier) avec les valeurs modifiées par l'administrateur.

    Rend aussi une alerte, ou None. Ne lève jamais : base injoignable, table absente ou valeurs
    devenues incohérentes (le fichier a changé depuis) → les valeurs par défaut, avec l'alerte.
    """
    from musytaste import admin  # import local : admin s'appuie sur ce module

    defauts = defauts if defauts is not None else charger()
    try:
        modifiees = depot.reglages_modifies()
    except Exception as erreur:  # noqa: BLE001 — toute panne de la base retombe sur le fichier
        return defauts, f"Valeurs modifiées illisibles ({type(erreur).__name__}) : réglages par défaut utilisés."
    if not modifiees:
        return defauts, None
    connues = {c.chemin for c in admin.champs(defauts)}
    inconnues = sorted(set(modifiees) - connues)
    retenues = {chemin: valeur for chemin, valeur in modifiees.items() if chemin in connues}
    if raisons := admin.valider(defauts, retenues):
        return defauts, "Valeurs modifiées refusées, réglages par défaut utilisés : " + " ".join(raisons)
    reglages, _ = appliquer(defauts, retenues)
    alerte = f"Valeurs modifiées ignorées (réglage absent de reglages.json) : {', '.join(inconnues)}." if inconnues else None
    return reglages, alerte
