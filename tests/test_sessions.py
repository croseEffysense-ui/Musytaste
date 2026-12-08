from datetime import datetime, timedelta, timezone

from musytaste.depot import DepotMemoire
from musytaste.sessions import DUREE_SESSION_JOURS, fermer_session, joueur_de_session, ouvrir_session

MAINTENANT = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)


def nouveau_joueur():
    depot = DepotMemoire()
    return depot, depot.joueur_par_spotify("sp1", "Testeur")


def test_le_jeton_retrouve_le_joueur():
    depot, joueur = nouveau_joueur()
    jeton = ouvrir_session(depot, joueur, MAINTENANT)
    assert joueur_de_session(depot, jeton, MAINTENANT + timedelta(days=1)) == joueur


def test_la_base_ne_garde_pas_le_jeton_en_clair():
    depot, joueur = nouveau_joueur()
    jeton = ouvrir_session(depot, joueur, MAINTENANT)
    assert jeton not in depot._sessions


def test_session_expiree():
    depot, joueur = nouveau_joueur()
    jeton = ouvrir_session(depot, joueur, MAINTENANT)
    assert joueur_de_session(depot, jeton, MAINTENANT + timedelta(days=DUREE_SESSION_JOURS, seconds=1)) is None


def test_jeton_absent_ou_inconnu():
    depot, _ = nouveau_joueur()
    assert joueur_de_session(depot, None, MAINTENANT) is None
    assert joueur_de_session(depot, "inconnu", MAINTENANT) is None


def test_deconnexion_invalide_le_jeton():
    depot, joueur = nouveau_joueur()
    jeton = ouvrir_session(depot, joueur, MAINTENANT)
    fermer_session(depot, jeton)
    assert joueur_de_session(depot, jeton, MAINTENANT) is None


def test_nom_du_joueur():
    depot, joueur = nouveau_joueur()
    assert depot.nom_joueur(joueur) == "Testeur"
    assert depot.nom_joueur("inconnu") is None
