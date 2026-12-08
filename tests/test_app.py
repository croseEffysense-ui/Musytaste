import uuid

from streamlit.runtime.context import ContextProxy
from streamlit.testing.v1 import AppTest

from musytaste.catalogue import catalogue_demo
from musytaste.reglages import charger
from musytaste.sessions import NOM_COOKIE

NB_CARTES_CATALOGUE = len(catalogue_demo(charger()))
SPOTIFY = {"client_id": "abc", "redirect_uri": "http://127.0.0.1:8501"}


def cartes_affichees(bloc) -> list:
    return [m for m in bloc.markdown if "border-radius:14px" in m.value]


def simuler_cookie(monkeypatch, jeton: str) -> None:
    """AppTest ne sait pas envoyer de cookie : on remplace ce que lit st.context.cookies."""
    monkeypatch.setattr(ContextProxy, "cookies", property(lambda self: {NOM_COOKIE: jeton}))


def test_l_app_affiche_six_cartes_apres_ouverture():
    app = AppTest.from_file("../app.py").run()
    assert not app.exception
    next(b for b in app.button if b.label == "Ouvrir un booster").click().run()
    assert not app.exception
    cartes = [m for m in app.tabs[0].markdown if "border-radius:14px" in m.value]
    assert len(cartes) == 6


def test_joueur_connecte_un_seul_booster_par_jour():
    app = AppTest.from_file("../app.py")
    app.session_state["joueur_id"] = f"joueur-{uuid.uuid4()}"
    app.run()
    assert any(b.label == "Ouvrir mon booster du jour" for b in app.button)
    next(b for b in app.button if b.label == "Ouvrir mon booster du jour").click().run()
    assert not app.exception
    assert not any(b.label == "Ouvrir mon booster du jour" for b in app.button)
    assert any("cartes différentes" in m.value and "**0**" not in m.value for m in app.markdown)

    # Nouvelle visite le même jour : plus de bouton, message « déjà ouvert ».
    retour = AppTest.from_file("../app.py")
    retour.session_state["joueur_id"] = app.session_state["joueur_id"]
    retour.run()
    assert any("déjà ouvert" in i.value for i in retour.info)


def test_onglet_spotify_sans_configuration():
    app = AppTest.from_file("../app.py").run()
    assert not app.exception
    assert any("pas configuré" in info.value for info in app.info)


def test_onglet_spotify_configure_propose_la_connexion():
    app = AppTest.from_file("../app.py")
    app.secrets["spotify"] = {"client_id": "abc", "redirect_uri": "http://127.0.0.1:8501"}
    app.run()
    assert not app.exception
    assert any("Reliez votre compte" in m.value for m in app.markdown)


def test_adresse_de_retour_affichee_sans_espaces():
    app = AppTest.from_file("../app.py")
    app.secrets["spotify"] = {"client_id": "abc", "redirect_uri": " http://127.0.0.1:8501 \n"}
    app.run()
    assert [c.value for c in app.code] == ["http://127.0.0.1:8501"]


def test_retour_spotify_avec_demande_inconnue():
    app = AppTest.from_file("../app.py")
    app.secrets["spotify"] = {"client_id": "abc", "redirect_uri": "http://127.0.0.1:8501"}
    app.query_params["code"] = "un-code"
    app.query_params["state"] = "inconnu"
    app.run()
    assert not app.exception
    assert any("expirée" in e.value for e in app.error)


def test_indicateur_sans_base():
    app = AppTest.from_file("../app.py").run()
    assert any("non configurée" in e.label for e in app.expander)


def test_indicateur_adresse_invalide():
    app = AppTest.from_file("../app.py")
    app.secrets["supabase"] = {"url": "pas-une-url", "cle_secrete": "x"}
    app.run()
    assert not app.exception
    assert any(e.label.startswith("🔴") for e in app.expander)
    assert any("Adresse invalide" in e.value for e in app.error)


# --- Rester connecté ---


def test_le_cookie_reconnecte_le_joueur(monkeypatch):
    app = AppTest.from_file("../app.py")
    app.session_state["joueur_id"] = f"joueur-{uuid.uuid4()}"
    app.run()
    jeton = app.session_state["session_jeton"]
    assert any("document.cookie" in h.proto.body for h in app.get("html"))

    simuler_cookie(monkeypatch, jeton)
    retour = AppTest.from_file("../app.py").run()
    assert not retour.exception
    assert retour.session_state["joueur_id"] == app.session_state["joueur_id"]


def test_cookie_inconnu_ne_connecte_personne(monkeypatch):
    simuler_cookie(monkeypatch, "jeton-invente")
    app = AppTest.from_file("../app.py").run()
    assert not app.exception
    assert "joueur_id" not in app.session_state


def test_deconnexion_invalide_le_cookie(monkeypatch):
    app = AppTest.from_file("../app.py")
    app.session_state["joueur_id"] = f"joueur-{uuid.uuid4()}"
    app.run()
    jeton = app.session_state["session_jeton"]

    simuler_cookie(monkeypatch, jeton)
    retour = AppTest.from_file("../app.py")
    retour.secrets["spotify"] = SPOTIFY
    retour.run()
    next(b for b in retour.button if b.label == "Se déconnecter").click().run()
    assert not retour.exception
    assert "joueur_id" not in retour.session_state

    encore = AppTest.from_file("../app.py").run()
    assert "joueur_id" not in encore.session_state


# --- Collection complète ---


def test_tout_le_catalogue_est_consultable():
    app = AppTest.from_file("../app.py").run()
    assert len(cartes_affichees(app.tabs[1])) == NB_CARTES_CATALOGUE


def test_filtre_cartes_possedees():
    app = AppTest.from_file("../app.py")
    app.session_state["joueur_id"] = f"joueur-{uuid.uuid4()}"
    app.run()
    next(b for b in app.button if b.label == "Ouvrir mon booster du jour").click().run()
    app.tabs[1].selectbox[0].select("Possédées").run()
    affichees = cartes_affichees(app.tabs[1])
    assert 1 <= len(affichees) <= 6
    assert not any("grayscale" in m.value for m in affichees)
    app.tabs[1].selectbox[0].select("Manquantes").run()
    assert all("grayscale" in m.value for m in cartes_affichees(app.tabs[1]))


# --- Bouton de debug ---


def ouvrir_booster_du_jour(mode_apercu: bool) -> AppTest:
    app = AppTest.from_file("../app.py")
    app.session_state["joueur_id"] = f"joueur-{uuid.uuid4()}"
    if mode_apercu:
        app.secrets["MODE_APERCU"] = "true"
    app.run()
    next(b for b in app.button if b.label == "Ouvrir mon booster du jour").click().run()
    return app


def test_bouton_debug_cache_hors_apercu():
    app = ouvrir_booster_du_jour(mode_apercu=False)
    assert not any("Debug" in b.label for b in app.button)


def test_bouton_debug_ouvre_un_autre_booster():
    app = ouvrir_booster_du_jour(mode_apercu=True)
    premier = app.session_state["booster"]
    next(b for b in app.button if "Debug" in b.label).click().run()
    assert not app.exception
    assert app.session_state["booster"] is not premier
    assert any("Debug" in b.label for b in app.button)  # toujours disponible pour un 3e booster
