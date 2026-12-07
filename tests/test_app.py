from streamlit.testing.v1 import AppTest


def test_l_app_affiche_six_cartes_apres_ouverture():
    app = AppTest.from_file("../app.py").run()
    assert not app.exception
    app.button[0].click().run()
    assert not app.exception
    cartes = [m for m in app.markdown if "border-radius:14px" in m.value]
    assert len(cartes) == 6
