import uuid

from streamlit.testing.v1 import AppTest


def test_l_app_affiche_six_cartes_apres_ouverture():
    app = AppTest.from_file("../app.py").run()
    assert not app.exception
    next(b for b in app.button if b.label == "Ouvrir un booster").click().run()
    assert not app.exception
    cartes = [m for m in app.markdown if "border-radius:14px" in m.value]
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
