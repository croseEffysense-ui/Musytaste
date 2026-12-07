from streamlit.testing.v1 import AppTest


def test_l_app_affiche_six_cartes_apres_ouverture():
    app = AppTest.from_file("../app.py").run()
    assert not app.exception
    app.button[0].click().run()
    assert not app.exception
    cartes = [m for m in app.markdown if "border-radius:14px" in m.value]
    assert len(cartes) == 6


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
