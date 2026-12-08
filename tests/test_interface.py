from datetime import datetime, timezone

from interface import date_lisible, echapper_markdown, provenance
from musytaste.catalogue import Entite

PARIS = "Europe/Paris"
NOMS = {"j-alice": "Alice", "j-bob": "Bob"}


def morceau(**traces) -> Entite:
    return Entite("morceau", "sim:track:1", "Néon Mirage", "commune", **traces)


def test_date_a_l_heure_de_paris():
    # 13 h 05 UTC le 8 décembre = 14 h 05 à Paris (UTC+1 en hiver).
    assert date_lisible(datetime(2026, 12, 8, 13, 5, tzinfo=timezone.utc), PARIS) == "8 déc. 2026 à 14 h 05"


def test_provenance_avec_createur_et_premier_tirage():
    entite = morceau(
        cree_par="j-alice", cree_le=datetime(2026, 12, 8, 13, 5, tzinfo=timezone.utc),
        premier_tirage_par="j-bob", premier_tirage_le=datetime(2026, 12, 9, 8, 0, tzinfo=timezone.utc),
    )
    creation, tirage = provenance(entite, "j-bob", NOMS.get, PARIS)
    assert creation == "Par **Alice**, le 8 déc. 2026 à 14 h 05."
    assert tirage == "Par **vous**, le 9 déc. 2026 à 9 h 00."


def test_provenance_jamais_tiree_et_createur_supprime():
    creation, tirage = provenance(morceau(cree_le=datetime(2026, 12, 8, tzinfo=timezone.utc)), None, NOMS.get, PARIS)
    assert creation.startswith("Par **un ancien joueur**")
    assert tirage == "Personne ne l'a encore tirée dans un booster."


def test_provenance_joueur_sans_nom():
    entite = morceau(cree_par="j-inconnu", cree_le=datetime(2026, 12, 8, tzinfo=timezone.utc))
    assert provenance(entite, None, NOMS.get, PARIS)[0].startswith("Par **un joueur sans nom**")


def test_nom_de_joueur_lu_comme_du_texte():
    assert echapper_markdown("*Star*_[x](y)") == r"\*Star\*\_\[x\]\(y\)"
    entite = morceau(cree_par="j-x", cree_le=datetime(2026, 12, 8, tzinfo=timezone.utc))
    assert "**\\*Star\\***" in provenance(entite, None, {"j-x": "*Star*"}.get, PARIS)[0]
