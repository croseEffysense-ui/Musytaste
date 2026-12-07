"""Lecture du fichier de réglages : tous les chiffres du jeu viennent d'ici."""

import json
from functools import lru_cache
from pathlib import Path

CHEMIN_REGLAGES = Path(__file__).resolve().parent.parent / "config" / "reglages.json"


@lru_cache
def charger(chemin: Path = CHEMIN_REGLAGES) -> dict:
    return json.loads(Path(chemin).read_text(encoding="utf-8"))
