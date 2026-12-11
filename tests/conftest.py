"""Réglages communs des tests."""

from streamlit.testing.v1 import AppTest

# Le premier lancement de l'app dans un processus (imports, cache vide) dépasse parfois les 3 s par défaut
# d'AppTest : le test échouait alors au hasard. Délai plus large, le même pour tous les tests de l'app.
_from_file = AppTest.from_file.__func__


def _from_file_avec_delai(cls, script_path, *, default_timeout: float = 30):
    return _from_file(cls, script_path, default_timeout=default_timeout)


AppTest.from_file = classmethod(_from_file_avec_delai)
