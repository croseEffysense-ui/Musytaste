import json
import random
import re
import uuid

import pytest
import streamlit as st
from streamlit.runtime.context import ContextProxy
from streamlit.testing.v1 import AppTest

from interface import LIBELLES, nombre, nombre_court
from musytaste.reglages import charger
from musytaste.sessions import NOM_COOKIE

REGLAGES = charger()

SPOTIFY = {"client_id": "abc", "redirect_uri": "http://127.0.0.1:8501"}
BOUTON_SIMULER = "🛠️ Simuler des écoutes fictives"
BOUTON_OUVRIR = "Ouvrir sans glisser"  # même effet que glisser sur le paquet, que AppTest ne sait pas simuler


@pytest.fixture(autouse=True)
def base_neuve():
    """Chaque test part d'un dépôt en mémoire neuf, donc d'un catalogue vide (et sans réglage modifié)."""
    st.cache_resource.clear()
    st.cache_data.clear()


@pytest.fixture(autouse=True)
def pseudo_touchable(monkeypatch):
    """AppTest ne sait pas toucher un composant : `toucher_pseudo` pose un drapeau en session, et cette
    version de composant_bandeau.afficher appelle alors le rappel du pseudo, comme le ferait le navigateur."""
    import composant_bandeau

    vrai = composant_bandeau.afficher

    def afficher(donnees, au_toucher_pseudo):
        if st.session_state.pop("_test_toucher_pseudo", False):
            au_toucher_pseudo()
        vrai(donnees, au_toucher_pseudo)

    monkeypatch.setattr(composant_bandeau, "afficher", afficher)


def toucher_pseudo(app: AppTest) -> AppTest:
    app.session_state["_test_toucher_pseudo"] = True
    return app.run()


def remplir_catalogue() -> AppTest:
    """Outil de l'aperçu : un joueur fictif arrive avec des écoutes simulées."""
    app = AppTest.from_file("../app.py")
    app.secrets["MODE_APERCU"] = "true"
    app.run()
    next(b for b in app.button if b.label == BOUTON_SIMULER).click().run()
    assert not app.exception
    return app


def cartes_affichees(bloc) -> list[str]:
    """Le HTML de chaque carte des grilles cliquables (collection) affichées dans ce bloc."""
    return [
        carte["html"]
        for c in bloc.get("bidi_component") if c.proto.component_name == "musytaste_grille"
        for carte in json.loads(c.proto.json)["cartes"]
    ]


def composants(app: AppTest, nom: str) -> list[dict]:
    """Données passées aux composants st.components.v2 de ce nom."""
    return [json.loads(c.proto.json) for c in app.get("bidi_component") if c.proto.component_name == nom]


def booster(app: AppTest) -> dict:
    """Ce que l'écran Booster passe au composant du paquet : état, et cartes une fois ouvert."""
    return composants(app, "musytaste_booster")[0]


def ouvrir(app: AppTest) -> AppTest:
    next(b for b in app.button if b.label == BOUTON_OUVRIR).click().run()
    assert not app.exception
    return app


def aller(app: AppTest, ecran: str) -> AppTest:
    """Appuie sur un onglet (booster, collection) ; l'écran Compte s'ouvre en touchant son pseudo dans le bandeau."""
    if ecran == "compte":
        toucher_pseudo(app)
    else:
        app.segmented_control(key="onglet").set_value(ecran).run()
    assert not app.exception
    return app


def simuler_cookie(monkeypatch, jeton: str) -> None:
    """AppTest ne sait pas envoyer de cookie : on remplace ce que lit st.context.cookies."""
    monkeypatch.setattr(ContextProxy, "cookies", property(lambda self: {NOM_COOKIE: jeton}))


def test_catalogue_vide_sans_plantage():
    app = AppTest.from_file("../app.py").run()
    assert not app.exception
    assert any("catalogue est vide" in i.value for i in app.info)
    assert not any(b.label == BOUTON_OUVRIR for b in app.button)
    assert not composants(app, "musytaste_booster")  # pas de paquet sans catalogue
    aller(app, "collection")
    assert any("catalogue est vide" in i.value for i in app.info)
    assert cartes_affichees(app) == []


def test_simulation_cachee_hors_apercu():
    app = AppTest.from_file("../app.py").run()
    assert not any(b.label == BOUTON_SIMULER for b in app.button)


def test_simulation_construit_le_catalogue():
    app = remplir_catalogue()
    assert "joueur_id" in app.session_state  # un joueur fictif est créé et connecté
    assert any("écoutes fictives simulées" in s.value for s in app.success)
    assert booster(app)["titre"] == "Booster du jour"
    ouvrir(app)
    assert len(app.session_state["booster"]) == 6
    assert any("1er tirage du jeu" in c for c in booster(app)["cartes"])
    assert cartes_affichees(aller(app, "collection"))


def test_l_app_affiche_six_cartes_apres_ouverture():
    remplir_catalogue()
    app = AppTest.from_file("../app.py").run()
    assert booster(app) == {"etat": "ferme", "titre": "Booster démo", "nombre": 6}
    ouvrir(app)
    contenu = booster(app)
    assert contenu["etat"] == "ouvert"
    assert len(contenu["cartes"]) == 6
    assert all('class="mt-carte' in c for c in contenu["cartes"])


def test_demo_nouveau_booster():
    remplir_catalogue()
    app = ouvrir(AppTest.from_file("../app.py").run())
    premier = app.session_state["booster_id"]
    next(b for b in app.button if b.label == "Nouveau booster (démo)").click().run()
    assert booster(app)["etat"] == "ferme"
    ouvrir(app)
    assert app.session_state["booster_id"] != premier  # nouvelles cartes, à nouveau face cachée


def test_joueur_connecte_un_seul_booster_par_jour():
    remplir_catalogue()
    app = AppTest.from_file("../app.py")
    app.session_state["joueur_id"] = f"joueur-{uuid.uuid4()}"
    app.run()
    assert booster(app)["etat"] == "ferme"
    ouvrir(app)
    assert booster(app)["etat"] == "ouvert"
    assert not any(b.label == BOUTON_OUVRIR for b in app.button)
    aller(app, "collection")
    # Les cartes du booster sont arrivées dans « Ma collection ».
    assert sum(p for p, _ in sections(app)) > 0

    # Nouvelle visite le même jour : paquet vide et compte à rebours jusqu'à minuit (heure de Paris).
    retour = AppTest.from_file("../app.py")
    retour.session_state["joueur_id"] = app.session_state["joueur_id"]
    retour.run()
    contenu = booster(retour)
    assert contenu["etat"] == "vide"
    assert 0 < contenu["secondes"] <= 24 * 3600
    assert not any(b.label == BOUTON_OUVRIR for b in retour.button)


def test_onglet_spotify_sans_configuration():
    app = aller(AppTest.from_file("../app.py").run(), "compte")
    assert any("pas encore disponible" in info.value for info in app.info)


def test_onglet_spotify_configure_propose_la_connexion():
    app = AppTest.from_file("../app.py")
    app.secrets["spotify"] = {"client_id": "abc", "redirect_uri": "http://127.0.0.1:8501"}
    aller(app.run(), "compte")
    assert any("reliez votre compte Spotify" in m.value for m in app.markdown)
    liens = {b.proto.label: b.proto.url for b in app.get("link_button")}
    assert liens["Créer un compte Spotify"] == "https://www.spotify.com/signup"
    assert liens["Retrouver mon e-mail Spotify"].startswith("https://www.spotify.com/account")
    assert liens["Relier mon compte Spotify"].startswith("https://accounts.spotify.com/")
    assert not app.code  # l'adresse de retour technique est réservée à l'aperçu


def test_adresse_de_retour_affichee_sans_espaces():
    app = AppTest.from_file("../app.py")
    app.secrets["MODE_APERCU"] = "true"  # adresse technique affichée seulement dans l'aperçu
    app.secrets["spotify"] = {"client_id": "abc", "redirect_uri": " http://127.0.0.1:8501 \n"}
    aller(app.run(), "compte")
    assert [c.value for c in app.code] == ["http://127.0.0.1:8501"]


def test_retour_spotify_avec_demande_inconnue():
    app = AppTest.from_file("../app.py")
    app.secrets["spotify"] = {"client_id": "abc", "redirect_uri": "http://127.0.0.1:8501"}
    app.query_params["code"] = "un-code"
    app.query_params["state"] = "inconnu"
    app.run()
    assert not app.exception
    assert app.session_state["ecran"] == "compte"  # le retour de Spotify ouvre l'écran Compte
    assert app.segmented_control(key="onglet").value is None
    assert any("expirée" in e.value for e in app.error)


def test_indicateur_sans_base():
    app = AppTest.from_file("../app.py").run()
    assert not app.expander  # l'indicateur est rangé dans l'écran Compte
    aller(app, "compte")
    assert any("non configurée" in e.label for e in app.expander)


def test_indicateur_adresse_invalide():
    app = AppTest.from_file("../app.py")
    app.secrets["supabase"] = {"url": "pas-une-url", "cle_secrete": "x"}
    app.run()
    assert not app.exception
    assert any("Détails dans l'écran Compte" in e.value for e in app.error)  # bandeau visible partout
    aller(app, "compte")
    assert any(e.label.startswith("🔴") for e in app.expander)
    assert any("Adresse invalide" in e.value for e in app.error)


# --- Rester connecté ---


def test_le_cookie_reconnecte_le_joueur(monkeypatch):
    app = AppTest.from_file("../app.py")
    app.session_state["joueur_id"] = f"joueur-{uuid.uuid4()}"
    app.run()
    jeton = app.session_state["session_jeton"]
    ecrit = [c for c in composants(app, "musytaste_cookie") if c["mode"] == "ecrire"]
    assert [(c["valeur"], c["duree"] > 0) for c in ecrit] == [(jeton, True)]

    simuler_cookie(monkeypatch, jeton)
    retour = AppTest.from_file("../app.py").run()
    assert not retour.exception
    assert retour.session_state["joueur_id"] == app.session_state["joueur_id"]


def test_cookie_lu_par_le_navigateur_reconnecte_le_joueur(monkeypatch):
    """Cas de Streamlit Cloud : le serveur ne reçoit pas le cookie, le navigateur le lit et le transmet."""
    import composant_session

    app = AppTest.from_file("../app.py")
    app.session_state["joueur_id"] = f"joueur-{uuid.uuid4()}"
    app.run()
    jeton = app.session_state["session_jeton"]

    monkeypatch.setattr(ContextProxy, "cookies", property(lambda self: {}))  # le serveur ne reçoit rien
    monkeypatch.setattr(composant_session, "jeton_du_navigateur", lambda: jeton)
    retour = aller(AppTest.from_file("../app.py").run(), "compte")
    assert retour.session_state["joueur_id"] == app.session_state["joueur_id"]
    assert any("reçu par le serveur **non**" in c.value and "navigateur **oui**" in c.value for c in retour.caption)


def test_cookie_lu_a_chaque_affichage():
    app = AppTest.from_file("../app.py").run()
    assert composants(app, "musytaste_cookie") == [{"mode": "lire", "nom": NOM_COOKIE}]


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
    aller(retour.run(), "compte")
    next(b for b in retour.button if b.label == "Se déconnecter").click().run()
    assert not retour.exception
    assert "joueur_id" not in retour.session_state

    encore = AppTest.from_file("../app.py").run()
    assert "joueur_id" not in encore.session_state


# --- Collection complète ---


def test_tout_le_catalogue_est_consultable_par_l_invite():
    remplir_catalogue()
    app = aller(AppTest.from_file("../app.py").run(), "collection")
    annonce = next(i.value for i in app.info if "cartes du jeu" in i.value)
    nombre = int(re.search(r"(\d+) cartes du jeu", annonce).group(1))
    assert nombre > 0
    par_type = [cartes_affichees(onglet) for onglet in app.tabs]
    assert sum(len(cartes) for cartes in par_type) == nombre
    assert all("mt-absente" in c for cartes in par_type for c in cartes)
    # Pas de sections pour l'invité, et pas d'onglet « Toutes » : il est réservé à l'administrateur.
    assert not app.expander
    assert [onglet.label.split(" · ")[0] for onglet in app.tabs] == ["Artistes", "Albums", "Morceaux"]


def test_onglet_toutes_reserve_a_l_administrateur():
    remplir_catalogue()
    for joueur, visible in (("joueur-admin", True), ("autre-joueur", False)):
        app = AppTest.from_file("../app.py")
        app.secrets["ADMIN_JOUEUR_ID"] = "joueur-admin"
        app.session_state["joueur_id"] = joueur
        aller(app.run(), "collection")
        assert ("Toutes" in [onglet.label for onglet in app.tabs]) == visible


# --- Cartes possédées et cartes inconnues ---


def textes_de_la_page(app: AppTest) -> str:
    """Tout ce qui est envoyé au navigateur (textes, HTML, données des composants), en clair."""
    from google.protobuf.text_format import MessageToString

    def parcourir(noeud):
        if getattr(noeud, "proto", None) is not None:
            yield MessageToString(noeud.proto, as_utf8=True)
        for enfant in getattr(noeud, "children", {}).values():
            yield from parcourir(enfant)

    return "\n".join(parcourir(app._tree))


@pytest.fixture
def noms_du_catalogue(monkeypatch) -> set:
    """Noms des artistes, albums et morceaux entrés dans le catalogue pendant le test."""
    from musytaste.depot import DepotMemoire

    noms, vrai = set(), DepotMemoire.enregistrer_lot

    def enregistrer_lot(self, entites, joueur_id, moment):
        noms.update(e.nom for e in entites)
        noms.update(e.id for e in entites)
        return vrai(self, entites, joueur_id, moment)

    monkeypatch.setattr(DepotMemoire, "enregistrer_lot", enregistrer_lot)
    return noms


def joueur_qui_a_ecoute() -> AppTest:
    """Un joueur connecté avec des écoutes simulées, sans aucune carte : tout est en pré-maîtrise."""
    app = remplir_catalogue()  # l'outil d'aperçu connecte un joueur fictif
    return aller(app, "collection")


def sections(app: AppTest) -> list[tuple[int, int]]:
    """(possédées, inconnues) annoncées dans les titres des sections, onglet par onglet."""
    resultat = []
    for onglet in app.tabs:
        titres = [e.label for e in onglet.expander]
        assert titres[0].startswith("Ma collection (") and titres[1].startswith("À obtenir (")
        resultat.append(tuple(int(re.search(r"\((\d+)\)", t).group(1)) for t in titres))
    return resultat


def test_deux_sections_par_onglet_ma_collection_ouverte_a_obtenir_fermee():
    app = joueur_qui_a_ecoute()
    assert [onglet.label.split(" · ")[0] for onglet in app.tabs] == ["Artistes", "Albums", "Morceaux"]
    for onglet in app.tabs:
        possedees, inconnues = onglet.expander
        assert possedees.proto.expanded and not inconnues.proto.expanded
        assert len(cartes_affichees(inconnues)) == int(re.search(r"\((\d+)\)", inconnues.label).group(1))
    assert all(p == 0 for p, _ in sections(app))
    assert sum(i for _, i in sections(app)) > 0
    assert any(i.value.startswith("<div class=\"mt-legende\"") for i in app.get("html"))
    # Plus de comptage en haut : « À découvrir » le remplace, sous la dernière section.
    assert not any("cartes différentes sur" in m.value for m in app.markdown)


def test_a_decouvrir_compte_tout_le_catalogue():
    app = joueur_qui_a_ecoute()
    # Les titres d'onglets donnent « possédées/total » par catégorie : leur somme est tout le catalogue.
    total = sum(int(onglet.label.split("/")[1]) for onglet in app.tabs)
    assert total > 0
    assert app.caption[-1].value == f"À découvrir : {nombre(total)}"


def test_cartes_de_ma_collection_ont_la_meme_jauge_que_les_cartes_a_obtenir():
    app = joueur_qui_a_ecoute()
    aller(app, "booster")
    ouvrir(app)
    aller(app, "collection")
    miennes = [c for onglet in app.tabs for c in cartes_affichees(onglet.expander[0])]
    assert miennes
    assert any('class="mt-jauge"' in c for c in miennes)
    assert all("pts" not in c for c in miennes)  # une progression, jamais un nombre de points


def test_aucun_nom_de_carte_inconnue_envoye_au_navigateur(noms_du_catalogue):
    app = joueur_qui_a_ecoute()
    inconnues = [c for onglet in app.tabs for c in cartes_affichees(onglet.expander[1])]
    assert inconnues and all("mt-inconnue" in c and "???" in c for c in inconnues)
    page = textes_de_la_page(app)
    assert noms_du_catalogue
    fuites = [nom for nom in noms_du_catalogue if nom in page]
    assert not fuites


def test_carte_inconnue_passe_dans_possedees_a_l_obtention():
    app = joueur_qui_a_ecoute()
    avant = sections(app)
    aller(app, "booster")
    ouvrir(app)
    apres = sections(aller(app, "collection"))
    assert sum(p for p, _ in apres) >= 1
    possedees = [c for onglet in app.tabs for c in cartes_affichees(onglet.expander[0])]
    assert possedees and not any("mt-inconnue" in c or "???" in c for c in possedees)
    for (p_avant, i_avant), (p_apres, i_apres) in zip(avant, apres):
        # Chaque carte obtenue quitte les inconnues si elle y était ; aucune carte n'apparaît de nulle part.
        assert i_apres <= i_avant and i_apres + p_apres >= i_avant


def test_fiche_d_une_carte_inconnue_sans_nom(monkeypatch, noms_du_catalogue):
    import composant_grille

    vrai = composant_grille.grille_cliquable

    def grille_cliquable(cartes_html, cle, classe="mt-grille"):
        vrai(cartes_html, cle, classe)
        if cle == "grille_inconnues_artiste" and st.session_state.pop("_test_toucher", False):
            return cartes_html[0][0]  # clé opaque de la première carte inconnue
        return None

    monkeypatch.setattr(composant_grille, "grille_cliquable", grille_cliquable)
    app = joueur_qui_a_ecoute()
    cle = composants(app, "musytaste_grille")
    assert all(not c["id"].startswith("artiste:") for g in cle for c in g["cartes"] if "mt-inconnue" in c["html"])
    app.session_state["_test_toucher"] = True
    app.run()
    assert not app.exception
    assert any("Pas encore dans votre collection" in m.value for m in app.markdown)
    assert not any(m.value.startswith("**Entrée dans le catalogue**") for m in app.markdown)
    assert not [nom for nom in noms_du_catalogue if nom in textes_de_la_page(app)]


# --- Bouton de debug ---


def ouvrir_booster_du_jour(mode_apercu: bool) -> AppTest:
    remplir_catalogue()
    app = AppTest.from_file("../app.py")
    app.session_state["joueur_id"] = f"joueur-{uuid.uuid4()}"
    if mode_apercu:
        app.secrets["MODE_APERCU"] = "true"
    app.run()
    ouvrir(app)
    return app


def test_bouton_debug_cache_hors_apercu():
    app = ouvrir_booster_du_jour(mode_apercu=False)
    assert not any("Debug" in b.label for b in app.button)


def test_bouton_debug_reserve_a_l_administrateur():
    remplir_catalogue()
    for joueur, visible in (("joueur-admin", True), ("autre-joueur", False)):
        app = AppTest.from_file("../app.py")
        app.session_state["joueur_id"] = joueur
        app.secrets["MODE_APERCU"] = "true"
        app.secrets["ADMIN_JOUEUR_ID"] = "joueur-admin"
        app.run()
        ouvrir(app)
        assert not app.exception
        assert any("Debug" in b.label for b in app.button) is visible
        assert any(b.label == BOUTON_SIMULER for b in app.button) is visible  # tous les outils de test


def test_bouton_debug_ouvre_un_autre_booster():
    app = ouvrir_booster_du_jour(mode_apercu=True)
    premier = app.session_state["booster"]
    next(b for b in app.button if "Debug" in b.label).click().run()
    assert not app.exception
    assert app.session_state["booster"] is not premier
    assert any("Debug" in b.label for b in app.button)  # toujours disponible pour un 3e booster


# --- Navigation et contenu des cartes ---


def test_navigation_un_seul_ecran_a_la_fois():
    app = AppTest.from_file("../app.py").run()
    assert app.segmented_control(key="onglet").value == "booster"
    assert [t.value for t in app.title] == ["Booster quotidien"]
    aller(app, "compte")
    assert [t.value for t in app.title] == ["Compte"]
    aller(app, "collection")
    assert app.session_state["ecran"] == "collection"
    assert not app.title  # la collection n'a pas de titre


def test_pas_d_onglet_compte():
    """L'écran Compte s'ouvre par le pseudo du bandeau : la navigation n'a que Booster et Collection."""
    app = AppTest.from_file("../app.py").run()
    assert [o.split(": ")[-1] for o in app.segmented_control(key="onglet").options] == ["Booster", "Collection"]
    aller(app, "compte")
    assert app.segmented_control(key="onglet").value is None  # aucun onglet sélectionné sur le Compte
    aller(app, "booster")
    assert [t.value for t in app.title] == ["Booster quotidien"]


def test_outils_de_test_toujours_dans_l_ecran_booster():
    app = AppTest.from_file("../app.py")
    app.secrets["MODE_APERCU"] = "true"
    app.run()
    assert any(b.label == BOUTON_SIMULER for b in app.button)


def test_cartes_avec_icone_et_liens():
    remplir_catalogue()
    app = aller(AppTest.from_file("../app.py").run(), "collection")
    artistes, albums, morceaux = app.tabs  # invité : pas d'onglet « Toutes »
    # Morceau : nom, album lié, artiste lié ; album : artiste lié ; artiste : aucun lien.
    assert cartes_affichees(morceaux) and cartes_affichees(albums) and cartes_affichees(artistes)
    assert all(c.count('class="mt-lien ') == 2 for c in cartes_affichees(morceaux))
    assert all(c.count('class="mt-lien ') == 1 for c in cartes_affichees(albums))
    assert all(c.count('class="mt-lien ') == 0 for c in cartes_affichees(artistes))
    assert all('<svg class="mt-icone"' in c for c in cartes_affichees(app))


# --- Détail d'une carte ---


def test_grille_de_collection_cliquable():
    remplir_catalogue()
    app = aller(AppTest.from_file("../app.py").run(), "collection")
    grilles = [json.loads(c.proto.json) for c in app.get("bidi_component") if c.proto.component_name == "musytaste_grille"]
    assert grilles and all(carte["id"] for g in grilles for carte in g["cartes"])
    assert any("Touchez une carte" in c.value for c in app.caption)


def test_collection_en_grille_4_8_avec_legende_des_raretes():
    remplir_catalogue()
    app = aller(AppTest.from_file("../app.py").run(), "collection")
    grilles = [json.loads(c.proto.json) for c in app.get("bidi_component") if c.proto.component_name == "musytaste_grille"]
    assert grilles and all("mt-collection" in g["classe"] for g in grilles)
    legende = [h.proto.body for h in app.get("html") if "mt-legende" in h.proto.body]
    assert legende and all(LIBELLES[r] in legende[0] for r in REGLAGES["raretes"]["ordre"])


# --- Maîtrise et import automatique ---


def test_cartes_ecoutees_montrent_leur_pre_maitrise_puis_leur_palier():
    app = remplir_catalogue()  # le joueur fictif a un historique d'écoute, mais aucune carte
    aller(app, "collection")
    # Pré-maîtrise : cartes masquées avec une jauge, dans « Cartes inconnues ».
    inconnues = [c for onglet in app.tabs for c in cartes_affichees(onglet.expander[1])]
    assert any('class="mt-jauge"' in c and "mt-inconnue" in c for c in inconnues)
    aller(app, "booster")
    ouvrir(app)
    tirees = [c for c in booster(app)["cartes"] if "mt-carte-vinyles" not in c]  # sans la carte des Vinyles
    assert all('class="mt-badge mt-maitrise"' in c for c in tirees)  # palier des cartes obtenues


def test_compte_affiche_l_historique():
    app = aller(remplir_catalogue(), "compte")
    assert any("écoutes valides enregistrées" in c.value for c in app.caption)


def preparer_import_spotify(monkeypatch, renouvellement):
    """Joueur reconnecté par le cookie, avec un accès Spotify gardé en base ; Spotify est simulé."""
    from datetime import datetime, timezone

    from musytaste import spotify
    from musytaste.depot import DepotMemoire
    from musytaste.ecoutes import ecoutes_simulees
    from musytaste.reglages import charger

    supprimes = []
    monkeypatch.setattr(DepotMemoire, "jeton_spotify", lambda self, joueur: ("r1", None))
    monkeypatch.setattr(DepotMemoire, "supprimer_jeton_spotify", lambda self, joueur: supprimes.append(joueur))
    monkeypatch.setattr(spotify, "renouveler_jeton", renouvellement)
    monkeypatch.setattr(spotify, "profil", lambda jeton: {"id": "sp", "display_name": "Testeur"})
    monkeypatch.setattr(spotify, "ecoutes_recentes", lambda jeton: [])
    ecoutes = ecoutes_simulees(charger(), random.Random(3), datetime.now(timezone.utc))
    monkeypatch.setattr(spotify, "ecoutes_au_format_commun", lambda jeton, reglages: ecoutes)
    app = AppTest.from_file("../app.py")
    app.secrets["spotify"] = SPOTIFY
    app.session_state["joueur_id"] = f"joueur-{uuid.uuid4()}"
    return app, supprimes


def test_import_automatique_avec_l_acces_garde(monkeypatch):
    app, _ = preparer_import_spotify(monkeypatch, lambda client_id, jeton: {"access_token": "t2"})
    app.run()
    assert not app.exception
    assert any("Écoutes Spotify importées" in s.value for s in app.success)
    assert app.session_state["spotify_jeton"] == "t2"
    assert booster(app)["etat"] == "ferme"  # le catalogue s'est rempli


def test_acces_spotify_refuse_est_oublie(monkeypatch):
    from musytaste import spotify

    def refuse(client_id, jeton):
        raise spotify.JetonRefuse("Spotify n'accepte plus l'accès à vos écoutes : reliez à nouveau votre compte.")

    app, supprimes = preparer_import_spotify(monkeypatch, refuse)
    app.run()
    assert not app.exception
    assert supprimes == [app.session_state["joueur_id"]]
    assert any("reliez à nouveau" in w.value for w in app.warning)


# --- Bandeau du joueur, XP et pseudo ---


def bandeau(app: AppTest) -> dict:
    """Données passées au composant du bandeau (pseudo, niveau, XP, cartes, Vinyles)."""
    return composants(app, "musytaste_bandeau")[0]


def pseudo_affiche(app: AppTest) -> str:
    return bandeau(app)["libelle"] if bandeau(app)["invite"] else bandeau(app)["pseudo"]


def joueur_connecte(mode_apercu: bool = False) -> AppTest:
    remplir_catalogue()
    app = AppTest.from_file("../app.py")
    app.session_state["joueur_id"] = f"joueur-{uuid.uuid4()}"
    if mode_apercu:
        app.secrets["MODE_APERCU"] = "true"
    return app.run()


def test_bandeau_sur_tous_les_ecrans():
    app = joueur_connecte()
    for ecran in ("booster", "collection", "compte"):
        aller(app, ecran)
        assert bandeau(app)["niveau"] == 1 and bandeau(app)["seuils"][1] == REGLAGES["progression"]["coefficient"]
        assert pseudo_affiche(app) == REGLAGES["joueurs"]["pseudo"]["par_defaut"]  # sans nom Spotify


def test_bandeau_du_visiteur():
    app = AppTest.from_file("../app.py").run()
    assert pseudo_affiche(app) == "Invité"
    assert "Connectez-vous" in bandeau(app)["message"]


def test_toucher_le_pseudo_ouvre_le_compte():
    app = toucher_pseudo(joueur_connecte())
    assert app.session_state["ecran"] == "compte"
    assert [t.value for t in app.title] == ["Compte"]


def test_xp_du_booster_du_jour_visible_tout_de_suite():
    """À l'ouverture : seule l'XP du booster du jour est donnée, avec son « +N XP » ; celle des cartes attend."""
    app = joueur_connecte()
    assert bandeau(app)["xp_texte"] == "0/6" and bandeau(app)["gain"] is None
    ouvrir(app)
    attendu = REGLAGES["progression"]["xp"]["booster_quotidien"]
    assert bandeau(app)["xp"] == attendu
    assert bandeau(app)["gain"]["depuis"] == 0 and bandeau(app)["gain"]["montant"] == attendu
    assert bandeau(app)["niveau"] > 1  # 0 XP → 50 : plusieurs niveaux d'un coup, animés par le bandeau


def test_pseudo_par_defaut_le_nom_spotify(monkeypatch):
    from musytaste.depot import DepotMemoire

    monkeypatch.setattr(DepotMemoire, "nom_joueur", lambda self, joueur: "Camille Dupont")
    app = AppTest.from_file("../app.py")
    app.session_state["joueur_id"] = f"joueur-{uuid.uuid4()}"
    app.run()
    assert pseudo_affiche(app) == "Camille_Dupont"  # espace remplacé : caractère non autorisé
    assert not app.text_input  # rien à saisir avant de jouer


def test_pseudo_modifiable_dans_le_compte():
    app = aller(joueur_connecte(), "compte")
    app.text_input(key="pseudo_compte").input("ab").run()
    app.button(key="pseudo_compte_valider").click().run()
    assert any("entre" in e.value for e in app.error)  # trop court : refusé
    app.text_input(key="pseudo_compte").input("Camille_B").run()
    app.button(key="pseudo_compte_valider").click().run()
    assert pseudo_affiche(app) == "Camille_B"
    assert any("Pseudo enregistré" in s.value for s in app.success)
    assert any(e.label == "Journal d'XP" for e in app.expander)


def test_joueur_fictif_de_l_apercu_a_deja_un_pseudo():
    app = remplir_catalogue()
    assert pseudo_affiche(app).startswith("Joueur_fictif")


def test_outils_d_xp_caches_hors_apercu():
    app = joueur_connecte()
    assert not any("XP" in b.label or "niveau" in b.label for b in app.button)


def test_outils_d_xp_ajouter_et_fixer_le_niveau():
    app = joueur_connecte(mode_apercu=True)
    next(b for b in app.button if b.label == "🛠️ Ajouter l'XP").click().run()  # par défaut : de quoi monter d'un niveau
    assert bandeau(app)["niveau"] == 2 and bandeau(app)["gain"]["montant"] > 0  # « +N XP » : toutes les sources
    next(n for n in app.number_input if n.label == "Niveau").set_value(REGLAGES["progression"]["niveau_max"]).run()
    next(b for b in app.button if b.label == "🛠️ Fixer le niveau").click().run()
    assert bandeau(app)["niveau"] == 50 and bandeau(app)["xp_texte"] == "MAX"
    next(n for n in app.number_input if n.label == "Niveau").set_value(3).run()
    next(b for b in app.button if b.label == "🛠️ Fixer le niveau").click().run()
    assert bandeau(app)["niveau"] == 3 and bandeau(app)["xp_texte"].startswith("0/")
    assert bandeau(app)["gain"] is None  # une baisse n'est pas animée


# --- XP gagnée carte par carte ---


@pytest.fixture
def retournees(monkeypatch) -> list:
    """Positions que le faux composant des cartes déclare retournées (AppTest ne sait pas toucher une carte).
    Garde aussi ce que l'app lui passe (XP par carte, cartes nouvelles)."""
    import composant_booster

    positions, vrai = [], composant_booster.cartes_a_retourner

    def faux(booster_id, cartes_html, dos_html=None, libelles=None, xp=None, nouvelles=None):
        vrai(booster_id, cartes_html, dos_html, libelles, xp, nouvelles)
        return list(positions)

    monkeypatch.setattr(composant_booster, "cartes_a_retourner", faux)
    return positions


def test_retourner_les_cartes_credite_leur_xp_une_fois(retournees):
    app = ouvrir_booster_du_jour(mode_apercu=False)
    booster = app.session_state["booster"]
    xp = REGLAGES["progression"]["xp"]["booster_quotidien"]
    assert booster.xp_par_carte == booster_contenu(app)["xp"][: len(booster)]  # montants calculés à l'ouverture
    cartes_avant = bandeau(app)["cartes"]
    retournees.append(0)
    app.run()  # le fragment des cartes crédite ; le bandeau l'a déjà animé dans le navigateur
    app.run()  # la même liste renvoyée : rien de plus
    assert bandeau(app)["xp"] == xp + booster.xp_par_carte[0]
    assert bandeau(app)["gain"] is None  # pas de second « +N XP » pour une carte déjà animée
    retournees.extend(range(1, len(booster) + 1))  # avance rapide, carte des Vinyles comprise
    app.run()
    app.run()
    assert not app.exception
    assert bandeau(app)["xp"] == xp + sum(booster.xp_par_carte)
    assert bandeau(app)["gain"] is None  # déjà animée par le navigateur : pas de second « +N XP »
    assert bandeau(app)["cartes"] == cartes_avant + len({booster[p].id for p in booster.positions_nouvelles})


def test_cartes_nouvelles_comptees_au_retournement(retournees):
    app = ouvrir_booster_du_jour(mode_apercu=False)
    booster = app.session_state["booster"]
    assert booster.positions_nouvelles  # premier booster : tout est nouveau
    assert bandeau(app)["cartes"] == 0  # pas encore retournées
    assert booster_contenu(app)["nouvelles"][: len(booster)] == [i in booster.positions_nouvelles for i in range(len(booster))]


def test_xp_restante_creditee_au_rechargement(retournees):
    app = ouvrir_booster_du_jour(mode_apercu=False)
    joueur, booster = app.session_state["joueur_id"], app.session_state["booster"]
    retournees.append(0)
    app.run()
    app.run()
    avant = bandeau(app)["xp"]
    assert avant == REGLAGES["progression"]["xp"]["booster_quotidien"] + booster.xp_par_carte[0]
    retournees.clear()
    recharge = AppTest.from_file("../app.py")  # nouvelle session : le booster n'est plus affiché
    recharge.session_state["joueur_id"] = joueur
    recharge.run()
    assert not recharge.exception
    total = REGLAGES["progression"]["xp"]["booster_quotidien"] + sum(booster.xp_par_carte)
    assert bandeau(recharge)["xp"] == total
    assert bandeau(recharge)["gain"]["depuis"] == avant  # « +N XP » pour le reste
    encore = AppTest.from_file("../app.py")
    encore.session_state["joueur_id"] = joueur
    encore.run()
    assert bandeau(encore)["xp"] == total and bandeau(encore)["gain"] is None  # rien de plus


def test_changer_d_onglet_garde_les_cartes_a_retourner(retournees):
    app = ouvrir_booster_du_jour(mode_apercu=False)
    xp = bandeau(app)["xp"]
    aller(app, "collection")
    aller(app, "booster")
    assert bandeau(app)["xp"] == xp  # rien n'est crédité tant que le booster reste affiché
    assert booster_contenu(app)["etat"] == "ouvert"


def booster_contenu(app: AppTest) -> dict:
    """Données passées au composant des cartes du booster ouvert."""
    return next(c for c in composants(app, "musytaste_booster") if c["etat"] == "ouvert")


# --- Vinyles ---


def solde_affiche(app: AppTest) -> int:
    return bandeau(app)["vinyles"]


def test_bandeau_affiche_le_solde_de_vinyles():
    app = joueur_connecte()
    assert solde_affiche(app) == 0 and bandeau(app)["vinyles_texte"] == "0"


def test_booster_d_un_joueur_connecte_a_une_7e_carte_des_vinyles():
    app = ouvrir_booster_du_jour(mode_apercu=False)
    contenu = booster(app)
    tirees = len(REGLAGES["boosters"]["quotidien"]["emplacements"])
    assert len(contenu["cartes"]) == tirees + 1
    assert "mt-carte-vinyles" in contenu["cartes"][-1]  # face cachée comme les autres, en dernier
    assert contenu["dos"][-1].startswith("<svg") and contenu["dos"][0] == "🎴"
    total = app.session_state["booster"].total_vinyles
    assert solde_affiche(app) == total  # le bandeau est déjà à jour


def test_booster_demo_sans_carte_des_vinyles():
    remplir_catalogue()
    contenu = booster(ouvrir(AppTest.from_file("../app.py").run()))
    assert not any("mt-carte-vinyles" in c for c in contenu["cartes"])


def test_outils_de_vinyles_caches_hors_apercu():
    app = joueur_connecte()
    assert not any("Vinyles" in b.label or "solde" in b.label for b in app.button)


def test_outils_de_vinyles_crediter_et_fixer_le_solde():
    app = joueur_connecte(mode_apercu=True)
    next(n for n in app.number_input if n.label == "Vinyles à créditer").set_value(250).run()
    next(b for b in app.button if b.label == "🛠️ Créditer les Vinyles").click().run()
    assert solde_affiche(app) == 250 and bandeau(app)["vinyles_gagnes"]
    next(n for n in app.number_input if n.label == "Solde de Vinyles").set_value(12_345).run()
    next(b for b in app.button if b.label == "🛠️ Fixer le solde").click().run()
    assert solde_affiche(app) == 12_345 and bandeau(app)["vinyles_texte"] == nombre_court(12_345) == "12,3 k"
    next(n for n in app.number_input if n.label == "Solde de Vinyles").set_value(0).run()
    next(b for b in app.button if b.label == "🛠️ Fixer le solde").click().run()
    assert solde_affiche(app) == 0


# --- Réglages du jeu (administrateur) ---

ADMIN = "joueur-admin"
TITRE_ADMIN = "⚙️ Réglages du jeu"


def compte_de(joueur: str | None, admin: str | None) -> AppTest:
    app = AppTest.from_file("../app.py")
    if admin is not None:
        app.secrets["ADMIN_JOUEUR_ID"] = admin
    if joueur:
        app.session_state["joueur_id"] = joueur
    return aller(app.run(), "compte")


def ecran_admin() -> AppTest:
    app = compte_de(ADMIN, ADMIN)
    app.button(key="aller_admin").click().run()
    assert not app.exception
    return app


def section(app: AppTest, titre: str) -> AppTest:
    app.selectbox(key="admin_section").set_value(titre).run()
    assert not app.exception
    return app


def test_bouton_admin_absent_sans_secret_et_pour_les_autres_joueurs():
    assert not any(b.label == TITRE_ADMIN for b in compte_de(ADMIN, None).button)
    assert not any(b.label == TITRE_ADMIN for b in compte_de(ADMIN, "").button)
    assert not any(b.label == TITRE_ADMIN for b in compte_de("autre-joueur", ADMIN).button)
    assert not any(b.label == TITRE_ADMIN for b in compte_de(None, ADMIN).button)
    assert any(b.label == TITRE_ADMIN for b in compte_de(ADMIN, ADMIN).button)


def test_compte_affiche_l_identifiant_du_joueur():
    assert any(ADMIN in c.value for c in compte_de(ADMIN, None).caption)


def test_ecran_admin_inaccessible_en_forcant_la_navigation():
    app = AppTest.from_file("../app.py")
    app.secrets["ADMIN_JOUEUR_ID"] = ADMIN
    app.session_state["joueur_id"] = "autre-joueur"
    app.session_state["ecran"] = "admin"
    app.run()
    assert not any(t.value == "Réglages du jeu" for t in app.title)
    assert not any(s.key == "admin_section" for s in app.selectbox)


def test_ecran_admin_toutes_les_sections_sans_erreur():
    app = ecran_admin()
    assert any(t.value == "Réglages du jeu" for t in app.title)
    for titre in app.selectbox(key="admin_section").options:
        section(app, titre)
        assert app.number_input or app.toggle or app.selectbox, titre


def test_valeur_refusee_affiche_la_raison_et_n_enregistre_rien():
    app = section(ecran_admin(), "Taux de rareté et garanties")
    app.number_input(key="admin:raretes.taux_standard.commune::0").set_value(60).run()
    assert any("Non enregistré" in c.value for c in app.caption)
    app.button(key="admin_enregistrer").click().run()
    assert any("Rien n'a été enregistré" in e.value and "98 %" in e.value for e in app.error)
    assert any("Aucune modification" in c.value for c in app.caption)


def test_modification_enregistree_appliquee_tout_de_suite_et_historisee():
    remplir_catalogue()
    app = section(ecran_admin(), "Taux de rareté et garanties")
    app.button(key="admin:boosters.quotidien.emplacements:ajouter:0").click().run()
    assert app.session_state["admin_brouillon"]["boosters.quotidien.cartes"] == 7  # suit les emplacements
    assert app.button(key="admin_enregistrer").label == "Enregistrer (2)"
    app.button(key="admin_enregistrer").click().run()
    assert not app.exception
    assert any("réglage(s) enregistré(s)" in s.value for s in app.success)
    assert any("Emplacements" in c.value and "6 emplacements" in c.value and "→ 7 emplacements" in c.value
               for c in app.caption)
    assert any("Modifié" in c.value and "défaut : 6" in c.value for c in app.caption)
    # Un autre joueur voit tout de suite le booster à 7 cartes, sans redémarrer l'app.
    visiteur = AppTest.from_file("../app.py").run()
    assert booster(visiteur)["nombre"] == 7
    assert len(booster(ouvrir(visiteur))["cartes"]) == 7


def test_annuler_puis_tout_remettre_par_defaut():
    app = section(ecran_admin(), "Compteur de tirages et pitié")
    app.number_input(key="admin:tirage.pitie.max_pct::0").set_value(3.0).run()
    app.button(key="admin_annuler").click().run()
    assert app.number_input(key="admin:tirage.pitie.max_pct::1").value == 2
    assert app.button(key="admin_enregistrer").disabled
    app.number_input(key="admin:tirage.pitie.max_pct::1").set_value(3.0).run()
    app.button(key="admin_enregistrer").click().run()
    assert any("Modifié" in c.value for c in app.caption)
    app.button(key="admin_defaut_tout").click().run()
    app.button(key="admin_enregistrer").click().run()
    assert not any("Modifié" in c.value for c in app.caption)
    assert any("(valeur par défaut)" in c.value for c in app.caption)  # retour au défaut historisé
