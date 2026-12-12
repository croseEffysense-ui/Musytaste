import json
import random
import re
import uuid

import pytest
import streamlit as st
from streamlit.runtime.context import ContextProxy
from streamlit.testing.v1 import AppTest

import composant_booster
from interface import LIBELLES, nombre, nombre_court
from musytaste import progression
from musytaste.booster import nombre_de_cartes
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
    """Ce que la section Boosters passe au composant du paquet : état, et cartes une fois ouvert."""
    return composants(app, "musytaste_booster")[0]


def choisir(app: AppTest, type_booster: str = "catalogue_commun") -> AppTest:
    """Touche un des deux boosters horaires : AppTest ne sait pas toucher le composant, on pose donc
    en session le choix que son toucher enregistre."""
    app.session_state["choix_booster"] = type_booster
    app.run()
    assert not app.exception
    return app


def ouvrir(app: AppTest, type_booster: str = "catalogue_commun") -> AppTest:
    """Ouvre le booster affiché ; pour un joueur connecté, choisit d'abord un des deux boosters horaires."""
    if not any(b.label == BOUTON_OUVRIR for b in app.button) and booster(app)["etat"] == "choix":
        choisir(app, type_booster)
    next(b for b in app.button if b.label == BOUTON_OUVRIR).click().run()
    assert not app.exception
    return app


def aller(app: AppTest, ecran: str) -> AppTest:
    """Appuie sur l'onglet Collection ; l'écran Compte s'ouvre en touchant son pseudo dans le bandeau."""
    if ecran == "compte":
        toucher_pseudo(app)
    else:
        app.segmented_control(key="onglet").set_value(ecran).run()
    assert not app.exception
    return app


def noms_des_onglets(app: AppTest) -> list[str]:
    """Onglets de la barre de navigation, sans leur icône (vide pour un visiteur : pas de navigation)."""
    return [o.split(": ")[-1] for o in app.segmented_control(key="onglet").options] if any(
        s.key == "onglet" for s in app.segmented_control) else []


def expander(app: AppTest, debut: str):
    """La section repliable dont le titre commence par `debut`."""
    return next(e for e in app.expander if e.label.startswith(debut))


def nombre_du_titre(section) -> int:
    """Le nombre entre parenthèses à la fin du titre d'une section : « Ma collection (3) »."""
    return int(re.search(r"\((\d+)\)$", section.label).group(1))


def possedees_annoncees(app: AppTest) -> tuple[int, int]:
    """« Possédées : X / Y », sous les filtres de « Ma collection »."""
    ligne = next(c.value for c in expander(app, "Ma collection").caption if c.value.startswith("Possédées"))
    x, y = re.search(r"Possédées : (\d+) / (\d+)", ligne).groups()
    return int(x), int(y)


def filtrer(app: AppTest, type_carte: str = "tous", rarete: str = "toutes", palier: str = "tous") -> AppTest:
    """Choisit les filtres de « Ma collection ». AppTest ne sait pas toucher un bouton du composant des
    filtres : on écrit le choix là où le toucher l'écrit (`appliquer_le_filtre_touche`), dans la session."""
    app.session_state["filtre_type"] = type_carte
    app.session_state["filtre_rarete"] = rarete
    app.session_state["filtre_palier"] = palier
    app.run()
    assert not app.exception
    return app


def filtres_affiches(bloc) -> str:
    """HTML des trois lignes de boutons-icônes de filtres affichées dans ce bloc (vide s'il n'y en a pas)."""
    return "".join(
        json.loads(c.proto.json)["html"] for c in bloc.get("bidi_component") if c.proto.component_name == "musytaste_filtres"
    )


def filtres_choisis(app: AppTest) -> tuple[str, str, str]:
    return tuple(app.session_state[cle] for cle in ("filtre_type", "filtre_rarete", "filtre_palier"))


def simuler_cookie(monkeypatch, jeton: str) -> None:
    """AppTest ne sait pas envoyer de cookie : on remplace ce que lit st.context.cookies."""
    monkeypatch.setattr(ContextProxy, "cookies", property(lambda self: {NOM_COOKIE: jeton}))


def test_catalogue_vide_sans_plantage():
    # Le visiteur a toujours son booster de démo : ses cartes sont fictives, pas celles du catalogue.
    visiteur = AppTest.from_file("../app.py").run()
    assert not visiteur.exception
    assert booster(visiteur)["titre"] == "Booster démo"
    app = AppTest.from_file("../app.py")
    app.session_state["joueur_id"] = f"joueur-{uuid.uuid4()}"
    app.run()
    assert not app.exception
    assert any("catalogue est vide" in i.value for i in app.info)
    assert not any(b.label == BOUTON_OUVRIR for b in app.button)
    assert not composants(app, "musytaste_booster")  # pas de paquet sans catalogue
    assert cartes_affichees(app) == []


def test_simulation_cachee_hors_apercu():
    app = AppTest.from_file("../app.py").run()
    assert not any(b.label == BOUTON_SIMULER for b in app.button)


def test_simulation_construit_le_catalogue():
    app = remplir_catalogue()
    assert "joueur_id" in app.session_state  # un joueur fictif est créé et connecté
    assert any("écoutes fictives simulées" in s.value for s in app.success)
    choix = booster(app)
    assert choix["etat"] == "choix"
    assert [o["titre"] for o in choix["options"]] == ["Mon catalogue", "Catalogue commun"]
    attendues = cartes_du_joueur(app, "catalogue_commun")
    ouvrir(app)
    assert len(app.session_state["booster"]) == attendues
    assert any("1er tirage du jeu" in c for c in booster(app)["cartes"])
    assert cartes_affichees(aller(app, "collection"))


def test_l_app_affiche_six_cartes_apres_ouverture():
    remplir_catalogue()
    app = AppTest.from_file("../app.py").run()
    paquet = booster(app)
    assert {k: paquet[k] for k in ("etat", "titre", "nombre", "theme")} == {
        "etat": "ferme", "titre": "Booster démo", "nombre": 6, "theme": "demo"}
    assert len(paquet["stickers"]) == REGLAGES["boosters"]["demo"]["stickers"]  # stickers du jeu fictif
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
    assert booster(app)["etat"] == "choix"
    ouvrir(app)
    assert booster(app)["etat"] == "ouvert"
    assert not any(b.label == BOUTON_OUVRIR for b in app.button)
    assert app.session_state["ecran"] == "collection"  # ouvert depuis la collection, sans changer d'écran
    # Les cartes du booster sont arrivées dans « Ma collection ».
    assert sections(app)[0] > 0

    # Nouvelle visite le même jour : paquet vide et compte à rebours jusqu'à minuit (heure de Paris).
    retour = AppTest.from_file("../app.py")
    retour.session_state["joueur_id"] = app.session_state["joueur_id"]
    retour.run()
    contenu = booster(retour)
    assert contenu["etat"] == "vide"
    assert 0 < contenu["secondes"] <= 24 * 3600
    assert not any(b.label == BOUTON_OUVRIR for b in retour.button)


def test_onglet_spotify_sans_configuration():
    app = AppTest.from_file("../app.py")
    app.session_state["joueur_id"] = f"joueur-{uuid.uuid4()}"
    aller(app.run(), "compte")
    assert any("pas encore disponible" in info.value for info in app.info)
    visiteur = AppTest.from_file("../app.py").run()
    assert not visiteur.get("link_button") and not liens(visiteur)  # sans Spotify configuré, pas de lien de connexion


def liens(app: AppTest) -> dict:
    """Boutons Spotify (composant qui ouvre Spotify dans le même onglet) : texte -> adresse."""
    return {d["texte"]: d["url"] for d in composants(app, "musytaste_lien_spotify")}


def test_onglet_spotify_configure_propose_la_connexion():
    app = AppTest.from_file("../app.py")
    app.secrets["spotify"] = {"client_id": "abc", "redirect_uri": "http://127.0.0.1:8501"}
    app.run()
    # Joueur inscrit ou invité : un seul bouton, depuis l'écran du visiteur (pas de demande de compte).
    assert list(liens(app)) == ["Relier mon compte Spotify"]
    assert liens(app)["Relier mon compte Spotify"].startswith("https://accounts.spotify.com/")
    assert not app.code  # l'adresse de retour technique est réservée à l'aperçu


def test_adresse_de_retour_spotify_plus_affichee():
    # Ni pour un invité ni pour un joueur, même dans l'aperçu et pour l'administrateur.
    invite = AppTest.from_file("../app.py")
    invite.secrets["MODE_APERCU"] = "true"
    invite.secrets["spotify"] = {"client_id": "abc", "redirect_uri": "http://127.0.0.1:8501"}
    invite.run()
    for joueur in ("joueur-admin", f"joueur-{uuid.uuid4()}"):
        app = AppTest.from_file("../app.py")
        app.secrets["MODE_APERCU"] = "true"
        app.secrets["ADMIN_JOUEUR_ID"] = "joueur-admin"
        app.secrets["spotify"] = {"client_id": "abc", "redirect_uri": "http://127.0.0.1:8501"}
        app.session_state["joueur_id"] = joueur
        aller(app.run(), "compte")
        for vue in (invite, app):
            assert not vue.code
            assert not any("Redirect URIs" in c.value for c in vue.caption)


def test_retour_spotify_avec_demande_inconnue():
    app = AppTest.from_file("../app.py")
    app.secrets["spotify"] = {"client_id": "abc", "redirect_uri": "http://127.0.0.1:8501"}
    app.query_params["code"] = "un-code"
    app.query_params["state"] = "inconnu"
    app.run()
    assert not app.exception
    assert "joueur_id" not in app.session_state
    assert any("expirée" in w.value for w in app.warning)  # sur l'écran du visiteur


def test_indicateur_sans_base():
    app = AppTest.from_file("../app.py")
    app.secrets["ADMIN_JOUEUR_ID"] = "joueur-admin"
    app.session_state["joueur_id"] = "joueur-admin"
    app.run()
    assert not any("non configurée" in e.label for e in app.expander)  # rangé dans l'onglet Administrateur
    aller(app, "compte")
    assert not any("non configurée" in e.label for e in app.expander)  # plus dans l'écran Compte
    aller(app, "admin")
    assert any("non configurée" in e.label for e in app.expander)


def test_table_des_taps_dans_les_reglages_du_jeu():
    """Section « Ouverture des boosters » : la table des taps en tableau, résumée sous le tableau."""
    app = AppTest.from_file("../app.py")
    app.secrets["ADMIN_JOUEUR_ID"] = "joueur-admin"
    app.session_state["joueur_id"] = "joueur-admin"
    app.run()
    aller(app, "admin")
    section(app, "Ouverture des boosters")
    assert not app.exception
    assert any("Légendaire : 3–4 taps, 3,5 en moyenne" in c.value for c in app.caption)
    assert any(b.label == "＋ Tap" for b in app.button) and any(b.label == "− Dernier tap" for b in app.button)
    next(b for b in app.button if b.label == "＋ Tap").click().run()
    assert not app.exception
    assert app.session_state["admin_brouillon"]["ouverture.taps_pour_retourner"]["commune"] == [90, 100, 100, 100, 100]


def test_indicateur_adresse_invalide():
    app = AppTest.from_file("../app.py")
    app.secrets["supabase"] = {"url": "pas-une-url", "cle_secrete": "x"}
    app.run()
    assert not app.exception
    assert any("base impossible" in e.value and "Détails" not in e.value for e in app.error)  # visible même du visiteur
    app.secrets["ADMIN_JOUEUR_ID"] = "joueur-admin"
    app.session_state["joueur_id"] = "autre-joueur"
    app.run()
    assert any("base impossible" in e.value and "Détails" not in e.value for e in app.error)  # bandeau visible partout
    aller(app, "compte")
    assert any("base impossible" in e.value for e in app.error)  # sur le Compte aussi
    app.session_state["joueur_id"] = "joueur-admin"
    app.run()
    assert any("Détails dans l'onglet Administrateur" in e.value for e in app.error)
    aller(app, "admin")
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
    app.secrets["MODE_APERCU"] = "true"  # diagnostic de session : onglet Administrateur de l'aperçu
    app.session_state["joueur_id"] = f"joueur-{uuid.uuid4()}"
    app.run()
    jeton = app.session_state["session_jeton"]

    monkeypatch.setattr(ContextProxy, "cookies", property(lambda self: {}))  # le serveur ne reçoit rien
    monkeypatch.setattr(composant_session, "jeton_du_navigateur", lambda: jeton)
    retour = AppTest.from_file("../app.py")
    retour.secrets["MODE_APERCU"] = "true"
    retour = aller(retour.run(), "admin")
    assert retour.session_state["joueur_id"] == app.session_state["joueur_id"]
    assert any("reçu par le serveur **non**" in c.value and "navigateur **oui**" in c.value for c in retour.caption)


def test_cookie_lu_a_chaque_affichage():
    # Visiteur : seulement le cookie de session (plus de cookie de demande de compte).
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


def test_l_invite_n_a_que_le_booster_et_spotify():
    remplir_catalogue()
    app = AppTest.from_file("../app.py").run()
    assert [e.label for e in app.expander] == ["Booster démo"]
    assert booster(app)["etat"] == "ferme"
    # Ni bandeau, ni navigation, ni collection, ni filtres, ni légende.
    assert not composants(app, "musytaste_bandeau") and not app.segmented_control
    assert not cartes_affichees(app) and not app.selectbox
    assert not any(h.proto.body.startswith('<div class="mt-legende"') for h in app.get("html"))
    assert [b.label for b in app.button] == ["Ouvrir sans glisser"]  # plus de « Créer un compte »
    assert any("pas encore disponible" in i.value for i in app.info)  # Spotify non configuré ici


def test_toutes_les_cartes_reservees_a_l_administrateur():
    remplir_catalogue()
    for joueur, visible in (("joueur-admin", True), ("autre-joueur", False)):
        app = AppTest.from_file("../app.py")
        app.secrets["ADMIN_JOUEUR_ID"] = "joueur-admin"
        app.session_state["joueur_id"] = joueur
        app.run()
        assert not any(e.label == "Toutes les cartes (administrateur)" for e in app.expander)  # plus dans Collection
        assert ("Administrateur" in noms_des_onglets(app)) == visible  # onglet réservé
        if visible:
            aller(app, "admin")
            section = expander(app, "Toutes les cartes")
            assert not section.proto.expanded
            toutes = cartes_affichees(section)
            assert toutes and not any("mt-inconnue" in c for c in toutes)  # avec les noms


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
    """Un joueur connecté avec des écoutes simulées, sans aucune carte : tout est en pré-maîtrise.
    Aucune carte obtenue à sa création (chance de la statistique du joueur, testée dans test_creation_par_niveau)."""
    from musytaste import jeu

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(jeu, "obtenir_a_la_creation", lambda *args, **kwargs: ())
        app = remplir_catalogue()  # l'outil d'aperçu connecte un joueur fictif
    return aller(app, "collection")


def sections(app: AppTest) -> tuple[int, int]:
    """(possédées, inconnues) annoncées dans les titres de « Ma collection » et « À obtenir »."""
    return nombre_du_titre(expander(app, "Ma collection (")), nombre_du_titre(expander(app, "À obtenir"))


def test_boosters_puis_ma_collection_ouverte_et_a_obtenir_fermee():
    app = joueur_qui_a_ecoute()
    assert not app.tabs  # plus de sous-onglets par type : le filtre Type les remplace
    titres = [e.label for e in app.expander if not e.label.startswith("🛠️")]
    assert titres[0].startswith("Boosters (") and titres[1].startswith("Ma collection (")
    assert titres[2].startswith("À obtenir (")
    possedees, inconnues = expander(app, "Ma collection"), expander(app, "À obtenir")
    assert possedees.proto.expanded and not inconnues.proto.expanded
    assert len(cartes_affichees(inconnues)) == nombre_du_titre(inconnues)
    assert sections(app)[0] == 0 and sections(app)[1] > 0
    # Plus de comptage en haut : « À découvrir » le remplace, sous la dernière section.
    assert not any("cartes différentes sur" in m.value for m in app.markdown)


def test_a_decouvrir_compte_tout_le_catalogue():
    app = joueur_qui_a_ecoute()
    # Sans filtre, « Possédées : X / Y » compte tout le catalogue.
    total = possedees_annoncees(app)[1]
    assert total > 0
    hors_aides = [c.value for c in app.caption if c not in expander(app, "Aides").caption]
    assert hors_aides[-1] == f"À découvrir : {nombre(total)}"


def test_cartes_de_ma_collection_ont_la_meme_jauge_que_les_cartes_a_obtenir():
    app = ouvrir(joueur_qui_a_ecoute())
    miennes = cartes_affichees(expander(app, "Ma collection"))
    assert miennes
    # Cartes possédées comme cartes à obtenir : un pourcentage, jamais un nombre de points.
    assert any('class="mt-jauge"' in c and " %</b>" in c for c in miennes)
    assert all("pts" not in c for c in miennes)
    assert all("pts" not in c for c in cartes_affichees(expander(app, "À obtenir")))


def test_phares_seulement_sur_les_cartes_artistes_du_joueur():
    # Les règles des phares sont testées dans test_collection ; ici, leur place dans l'app. Le contenu
    # du booster est aléatoire : on ne suppose pas qu'il contient un artiste avec son album ou son morceau.
    app = ouvrir(joueur_qui_a_ecoute())
    miennes = cartes_affichees(expander(app, "Ma collection"))
    assert all('class="mt-nom mt-p-' in c for c in miennes)
    # Albums et morceaux (ils ont un artiste lié) : jamais de phares.
    assert all("mt-phare" not in c for c in miennes if "mt-lien-artiste" in c)
    assert all("mt-phare" not in c for c in cartes_affichees(expander(app, "À obtenir")))


def test_aucun_nom_de_carte_inconnue_envoye_au_navigateur(noms_du_catalogue):
    app = joueur_qui_a_ecoute()
    inconnues = cartes_affichees(expander(app, "À obtenir"))
    assert inconnues and all("mt-inconnue" in c and "???" in c for c in inconnues)
    assert noms_du_catalogue
    for type_carte in ("tous", "artiste", "album", "morceau"):  # filtres actifs compris
        page = textes_de_la_page(filtrer(app, type_carte))
        fuites = [nom for nom in noms_du_catalogue if nom in page]
        assert not fuites


def test_carte_inconnue_passe_dans_possedees_a_l_obtention():
    app = joueur_qui_a_ecoute()
    avant = {t: sections(filtrer(app, t)) for t in ("artiste", "album", "morceau")}
    ouvrir(filtrer(app))
    apres = {t: sections(filtrer(app, t)) for t in ("artiste", "album", "morceau")}
    assert sum(p for p, _ in apres.values()) >= 1
    possedees = cartes_affichees(expander(filtrer(app), "Ma collection"))
    assert possedees and not any("mt-inconnue" in c or "???" in c for c in possedees)
    for (p_avant, i_avant), (p_apres, i_apres) in zip(avant.values(), apres.values()):
        # Chaque carte obtenue quitte les inconnues si elle y était ; aucune carte n'apparaît de nulle part.
        assert i_apres <= i_avant and i_apres + p_apres >= i_avant


def test_fiche_d_une_carte_inconnue_sans_nom(monkeypatch, noms_du_catalogue):
    import composant_grille

    vrai = composant_grille.grille_cliquable

    def grille_cliquable(cartes_html, cle, classe="mt-grille"):
        vrai(cartes_html, cle, classe)
        if cle == "grille_inconnues" and st.session_state.pop("_test_toucher", False):
            return cartes_html[0][0]  # clé opaque de la première carte inconnue
        return None

    monkeypatch.setattr(composant_grille, "grille_cliquable", grille_cliquable)
    app = joueur_qui_a_ecoute()
    cle = composants(app, "musytaste_grille")
    assert all(":" not in c["id"] for g in cle for c in g["cartes"] if "mt-inconnue" in c["html"])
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
        assert not any(b.label == BOUTON_SIMULER for b in app.button)  # outils de test : onglet Administrateur
        if visible:
            assert any(b.label == BOUTON_SIMULER for b in aller(app, "admin").button)


def test_bouton_debug_ouvre_un_autre_booster():
    app = ouvrir_booster_du_jour(mode_apercu=True)
    premier = app.session_state["booster"]
    next(b for b in app.button if "Debug" in b.label).click().run()
    assert not app.exception
    assert app.session_state["booster"] is not premier
    assert any("Debug" in b.label for b in app.button)  # toujours disponible pour un 3e booster


# --- Navigation et contenu des cartes ---


def test_navigation_un_seul_ecran_a_la_fois():
    app = AppTest.from_file("../app.py")
    app.session_state["joueur_id"] = f"joueur-{uuid.uuid4()}"
    app.run()
    assert app.segmented_control(key="onglet").value == "collection"  # l'écran d'accueil
    assert not app.title  # la collection n'a pas de titre
    aller(app, "compte")
    assert [t.value for t in app.title] == ["Compte"]
    aller(app, "collection")
    assert app.session_state["ecran"] == "collection"
    assert not app.title


def test_onglets_collection_amis_et_administrateur():
    """Le booster est dans la collection, et l'écran Compte s'ouvre par le pseudo du bandeau : pas d'onglet
    Compte ni Booster. Administrateur seulement pour l'administrateur."""
    for joueur, attendus in (("autre-joueur", ["Collection", "Amis"]),
                             ("joueur-admin", ["Collection", "Amis", "Administrateur"])):
        app = AppTest.from_file("../app.py")
        app.secrets["ADMIN_JOUEUR_ID"] = "joueur-admin"
        app.secrets["MODE_APERCU"] = "true"  # même dans l'aperçu, un autre joueur n'a pas l'onglet
        app.session_state["joueur_id"] = joueur
        app.run()
        assert [o.split(": ")[-1] for o in app.segmented_control(key="onglet").options] == attendus
    # Forcer l'écran sans y avoir accès ramène à la collection.
    app.session_state["joueur_id"] = "autre-joueur"
    app.session_state["ecran"] = "admin"
    app.run()
    assert not any(t.value == "Administrateur" for t in app.title)
    assert app.segmented_control(key="onglet").value == "collection"
    aller(app, "amis")
    assert any(t.value == "Amis" for t in app.title) and any("Bientôt" in i.value for i in app.info)

    app = AppTest.from_file("../app.py")
    app.session_state["joueur_id"] = f"joueur-{uuid.uuid4()}"
    app.run()
    aller(app, "compte")
    assert app.segmented_control(key="onglet").value is None  # aucun onglet sélectionné sur le Compte
    aller(app, "collection")
    assert app.segmented_control(key="onglet").value == "collection"


def test_ancien_ecran_booster_mene_a_la_collection():
    app = AppTest.from_file("../app.py")
    app.session_state["joueur_id"] = f"joueur-{uuid.uuid4()}"
    app.session_state["ecran"] = "booster"
    app.run()
    assert not app.exception
    assert app.session_state["ecran"] == "collection"
    assert app.segmented_control(key="onglet").value == "collection"


def test_outils_de_test_dans_la_collection():
    app = AppTest.from_file("../app.py")
    app.secrets["MODE_APERCU"] = "true"
    app.run()
    assert any(b.label == BOUTON_SIMULER for b in app.button)


def cartes_de_type(app: AppTest, type_carte: str) -> list[str]:
    """Cartes de ce type, avec leurs noms : section « Toutes les cartes » de l'onglet Administrateur."""
    if app.session_state["ecran"] != "admin":
        aller(app, "admin")
    return [
        carte["html"]
        for c in expander(app, "Toutes les cartes").get("bidi_component") if c.proto.component_name == "musytaste_grille"
        for carte in json.loads(c.proto.json)["cartes"] if carte["id"].startswith(f"{type_carte}:")
    ]


def administrateur(mode_apercu: bool = False) -> AppTest:
    remplir_catalogue()
    app = AppTest.from_file("../app.py")
    app.secrets["ADMIN_JOUEUR_ID"] = "joueur-admin"
    app.session_state["joueur_id"] = "joueur-admin"
    if mode_apercu:
        app.secrets["MODE_APERCU"] = "true"
    return app.run()


def test_cartes_avec_icone_et_liens():
    app = administrateur()
    artistes, albums, morceaux = (cartes_de_type(app, t) for t in ("artiste", "album", "morceau"))
    # Morceau : nom, album lié, artiste lié ; album : artiste lié ; artiste : aucun lien.
    assert morceaux and albums and artistes
    assert all(c.count('class="mt-lien ') == 2 for c in morceaux)
    assert all(c.count('class="mt-lien ') == 1 for c in albums)
    assert all(c.count('class="mt-lien ') == 0 for c in artistes)
    assert all('<svg class="mt-icone"' in c for c in cartes_affichees(expander(app, "Toutes les cartes")))


# --- Détail d'une carte ---


def test_grille_de_collection_cliquable():
    app = joueur_qui_a_ecoute()
    grilles = [json.loads(c.proto.json) for c in app.get("bidi_component") if c.proto.component_name == "musytaste_grille"]
    assert grilles and all(carte["id"] for g in grilles for carte in g["cartes"])
    assert any("Touchez une carte" in c.value for c in app.caption)


def test_collection_en_grille_4_8_avec_legende_des_raretes():
    app = joueur_qui_a_ecoute()
    grilles = [json.loads(c.proto.json) for c in app.get("bidi_component") if c.proto.component_name == "musytaste_grille"]
    assert grilles and all("mt-collection" in g["classe"] for g in grilles)
    legende = [h.proto.body for h in expander(app, "Aides").get("html") if h.proto.body.startswith('<div class="mt-legende"')]
    assert legende and all(LIBELLES[r] in legende[0] for r in REGLAGES["raretes"]["ordre"])


def test_aides_tout_en_bas_fermee():
    app = joueur_qui_a_ecoute()
    assert app.expander[-1].label == "Aides" and not app.expander[-1].proto.expanded
    aides = expander(app, "Aides")
    assert any(h.proto.body.startswith('<div class="mt-legende"') for h in aides.get("html"))
    assert any("Touchez une carte" in c.value for c in aides.caption)
    assert any("Paliers de maîtrise" in m.value for m in aides.markdown)
    assert any(h.proto.body.startswith('<div class="mt-legende mt-legende-paliers"') for h in aides.get("html"))
    assert any("🌈 Holo" in m.value and "| Points |" in m.value for m in aides.markdown)
    # Plus rien de tout cela au-dessus des sections : la légende n'est que dans « Aides ».
    legendes = [h for h in app.get("html") if h.proto.body.startswith('<div class="mt-legende"')]
    assert len(legendes) == 1
    assert sum("Touchez une carte" in c.value for c in app.caption) == 1


# --- Maîtrise et import automatique ---


def test_cartes_ecoutees_montrent_leur_pre_maitrise_puis_leur_palier():
    app = remplir_catalogue()  # le joueur fictif a un historique d'écoute, mais aucune carte
    aller(app, "collection")
    # Pré-maîtrise : cartes masquées avec une jauge, dans « Cartes inconnues ».
    inconnues = cartes_affichees(expander(app, "À obtenir"))
    assert any('class="mt-jauge"' in c and "mt-inconnue" in c for c in inconnues)
    ouvrir(app)
    tirees = [c for c in booster(app)["cartes"] if "mt-carte-vinyles" not in c]  # sans la carte des Vinyles
    # Palier des cartes obtenues : couleur du nom (Bronze au moins), plus de médaille.
    assert all('class="mt-nom mt-p-' in c and 'mt-p-sans"' not in c for c in tirees)
    assert not any("mt-maitrise" in c for c in tirees)


def test_compte_affiche_l_historique():
    app = aller(remplir_catalogue(), "compte")
    assert any("écoutes valides enregistrées" in c.value for c in app.caption)


# --- Écran Compte : profil, Statistiques, Plateforme, Options ---


def profil_affiche(app: AppTest) -> str:
    """Le HTML du profil (cercle d'XP, badge du niveau, pseudo) en haut de l'écran Compte."""
    (profil,) = [h.proto.body for h in app.get("html") if 'class="mt-profil' in h.proto.body]
    return profil


def test_compte_profil_puis_trois_sections_repliables():
    app = aller(joueur_connecte(), "compte")
    assert [e.label for e in app.expander] == ["Statistiques", "Plateforme", "Options"]
    # Spotify n'est pas configuré ici : rien à faire dans « Plateforme », elle reste fermée.
    assert {e.label: e.proto.expanded for e in app.expander} == {
        "Statistiques": True, "Plateforme": False, "Options": False}
    profil = profil_affiche(app)
    assert f">{bandeau(app)['niveau']}</text>" in profil  # badge : le même niveau que le bandeau
    assert f'class="mt-profil-pseudo">{pseudo_affiche(app)}<' in profil
    assert [t.label for t in app.tabs] == ["Collection", "Niveau"]
    assert any('class="mt-stats-groupe"' in h.proto.body for h in app.tabs[1].get("html"))


def test_contour_anime_a_l_arrivee_sur_le_compte_seulement():
    app = aller(joueur_connecte(), "compte")
    assert "mt-profil-anime" in profil_affiche(app)
    app.run()  # un clic sur l'écran (même écran) : pas de nouvelle animation
    assert "mt-profil-anime" not in profil_affiche(app)
    aller(aller(app, "collection"), "compte")
    assert "mt-profil-anime" in profil_affiche(app)


def test_statistiques_de_collection_dans_le_compte():
    app = ouvrir(joueur_connecte())
    app.session_state["booster"] = None  # booster rangé : le bandeau compte aussi les cartes pas retournées
    aller(app, "compte")
    corps = " ".join(h.proto.body for h in app.tabs[0].get("html"))
    possedees = int(re.search(r"<b>(\d+)</b><span>cartes possédées", corps).group(1))
    assert possedees == bandeau(app)["cartes"] > 0
    assert re.search(r"<b>\d+</b><span>cartes écoutées", corps)
    assert '<table class="mt-tableau">' in corps and 'class="mt-paliers"' in corps


def test_plateforme_ouverte_pour_relier_spotify():
    """Joueur reconnu (cookie) sans accès Spotify gardé : la section s'ouvre et propose de relier le compte."""
    app = AppTest.from_file("../app.py")
    app.secrets["spotify"] = SPOTIFY
    app.session_state["joueur_id"] = f"joueur-{uuid.uuid4()}"
    aller(app.run(), "compte")
    plateforme = expander(app, "Plateforme")
    assert plateforme.proto.expanded
    assert any(s.value.startswith("Connecté : ") for s in plateforme.success)
    assert any(m.value.startswith("Reliez votre compte Spotify") for m in plateforme.markdown)
    assert list(liens(app)) == ["Relier Spotify"]  # dans le même onglet, plus de lien target=_blank
    assert not app.get("link_button")
    assert any(c.value.startswith("Historique d'écoute : ") for c in plateforme.caption)
    assert any(b.label == "Se déconnecter" for b in plateforme.button)


def test_plateforme_fermee_quand_spotify_est_relie(monkeypatch):
    """L'accès gardé en base suffit : « Compte relié » à chaque visite, sans reconnecter Spotify ni l'appeler."""
    from datetime import datetime, timezone

    from musytaste.depot import DepotMemoire

    monkeypatch.setattr(DepotMemoire, "jeton_spotify", lambda self, joueur: ("v1:chiffre", datetime.now(timezone.utc)))
    monkeypatch.setattr(DepotMemoire, "nom_joueur", lambda self, joueur: "Camille")
    app = AppTest.from_file("../app.py")
    app.secrets["spotify"] = SPOTIFY
    app.session_state["joueur_id"] = f"joueur-{uuid.uuid4()}"
    aller(app.run(), "compte")
    plateforme = expander(app, "Plateforme")
    assert not plateforme.proto.expanded
    assert any(s.value == "Compte relié : Camille" for s in plateforme.success)
    assert [t.label for t in plateforme.toggle] == ["Importer mes écoutes automatiquement"]
    assert plateforme.toggle[0].value is True
    assert any("importées automatiquement" in c.value for c in plateforme.caption)
    assert not liens(app)  # rien à relier
    assert app.session_state["import_etat"].etat == "a_jour"  # dernier import trop récent : aucun appel


def test_import_suspendu_par_le_joueur_depuis_plateforme(monkeypatch):
    """L'interrupteur enregistre le choix en base ; la liaison reste en place."""
    from datetime import datetime, timezone

    from musytaste.depot import DepotMemoire

    choix = {}
    monkeypatch.setattr(DepotMemoire, "jeton_spotify", lambda self, joueur: ("v1:chiffre", datetime.now(timezone.utc)))
    monkeypatch.setattr(DepotMemoire, "import_auto", lambda self, joueur: choix.get(joueur, True))
    monkeypatch.setattr(DepotMemoire, "fixer_import_auto", lambda self, joueur, actif: choix.__setitem__(joueur, actif))
    app = AppTest.from_file("../app.py")
    app.secrets["spotify"] = SPOTIFY
    app.session_state["joueur_id"] = f"joueur-{uuid.uuid4()}"
    aller(app.run(), "compte")
    expander(app, "Plateforme").toggle[0].set_value(False).run()
    assert not app.exception
    assert choix == {app.session_state["joueur_id"]: False}
    plateforme = expander(app, "Plateforme")
    assert plateforme.toggle[0].value is False
    assert any(c.value.startswith("Import suspendu") for c in plateforme.caption)
    assert any(s.value.startswith("Compte relié") for s in plateforme.success)  # toujours relié


def test_options_pseudo_et_zone_danger():
    app = aller(joueur_connecte(), "compte")
    options = expander(app, "Options")
    assert any(t.key == "pseudo_compte" for t in options.text_input)
    assert any(b.key == "suppression_ouvrir" for b in options.button)
    next(b for b in app.button if b.key == "suppression_ouvrir").click().run()
    assert expander(app, "Options").proto.expanded  # suppression en cours : la section reste ouverte
    assert any(t.label.startswith("Pour confirmer") for t in expander(app, "Options").text_input)


# Ancien jeton gardé en clair : assez long pour ne jamais apparaître par hasard dans un jeton chiffré (base64).
JETON_EN_CLAIR = "ancien-jeton-en-clair-r1"


def preparer_import_spotify(monkeypatch, renouvellement):
    """Joueur reconnu par le cookie, avec un accès Spotify gardé en base ; Spotify est simulé."""
    from datetime import datetime, timezone

    from musytaste import spotify
    from musytaste.chiffrement import generer_cle
    from musytaste.depot import DepotMemoire
    from musytaste.ecoutes import ecoutes_simulees
    from musytaste.reglages import charger

    gardes, supprimes = {}, []
    monkeypatch.setattr(DepotMemoire, "jeton_spotify", lambda self, joueur: gardes.get(joueur, (JETON_EN_CLAIR, None)))
    monkeypatch.setattr(DepotMemoire, "enregistrer_jeton_spotify",
                        lambda self, joueur, jeton: gardes.__setitem__(joueur, (jeton, None)))
    monkeypatch.setattr(DepotMemoire, "supprimer_jeton_spotify",
                        lambda self, joueur: (supprimes.append(joueur), gardes.__setitem__(joueur, None)))
    monkeypatch.setattr(spotify, "renouveler_jeton", renouvellement)
    ecoutes = ecoutes_simulees(charger(), random.Random(3), datetime.now(timezone.utc))
    monkeypatch.setattr(spotify, "ecoutes_au_format_commun", lambda jeton, reglages, http=None: ecoutes)
    app = AppTest.from_file("../app.py")
    app.secrets["spotify"] = SPOTIFY
    app.secrets["SPOTIFY_CLE_CHIFFREMENT"] = generer_cle()
    app.session_state["joueur_id"] = f"joueur-{uuid.uuid4()}"
    return app, supprimes, gardes


def test_import_automatique_avec_l_acces_garde(monkeypatch):
    app, _, gardes = preparer_import_spotify(monkeypatch, lambda client_id, jeton, http=None: {"access_token": "t2"})
    app.run()
    assert not app.exception
    assert app.session_state["import_etat"].etat == "importe"
    assert any("écoute(s) importée(s)" in t.value for t in app.toast)  # indicateur discret
    assert booster(app)["etat"] == "choix"  # le catalogue s'est rempli : choix du booster horaire
    jeton = next(iter(gardes.values()))[0]
    assert jeton.startswith("v1:") and JETON_EN_CLAIR not in jeton  # l'ancien jeton en clair est réécrit chiffré
    assert "t2" not in str(dict(app.session_state))  # le jeton d'accès reste dans le cache du serveur


def test_acces_spotify_refuse_est_oublie(monkeypatch):
    from musytaste import spotify

    def refuse(client_id, jeton, http=None):
        raise spotify.JetonRefuse("Spotify n'accepte plus l'accès à vos écoutes : reliez à nouveau votre compte.")

    app, supprimes, _ = preparer_import_spotify(monkeypatch, refuse)
    app.run()
    assert not app.exception
    assert supprimes == [app.session_state["joueur_id"]]
    assert not app.warning  # les autres pages ne sont pas encombrées : le message attend dans « Plateforme »
    aller(app, "compte")
    plateforme = expander(app, "Plateforme")
    assert plateforme.proto.expanded
    assert any("reliez à nouveau" in w.value for w in plateforme.warning)
    assert list(liens(app)) == ["Relier Spotify"]


def test_spotify_indisponible_n_empeche_pas_de_jouer(monkeypatch):
    from musytaste import spotify

    def panne(client_id, jeton, http=None):
        raise spotify.ErreurSpotify("Renouvellement de l'accès Spotify refusé (503).")

    app, supprimes, _ = preparer_import_spotify(monkeypatch, panne)
    app.run()
    assert not app.exception and supprimes == []
    assert bandeau(app) and app.session_state["ecran"] == "collection"  # la page s'affiche normalement
    aller(app, "compte")
    assert any("ne répond pas" in w.value for w in expander(app, "Plateforme").warning)


# --- Bandeau du joueur, XP et pseudo ---


def cartes_du_joueur(app: AppTest, type_booster: str) -> int:
    """Cartes d'un booster de ce type pour le joueur affiché : sa statistique au niveau du bandeau."""
    return nombre_de_cartes(type_booster, bandeau(app)["niveau"], REGLAGES)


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


def outils(app: AppTest) -> AppTest:
    """Onglet Administrateur, où sont les outils de test de l'aperçu."""
    return aller(app, "admin")


# Un joueur connecté des tests n'a pas de fiche de parcours : il compte comme un joueur placé à l'étape finale
# par la migration, et reçoit donc l'XP de tutoriel à sa première visite (`jeu.rattraper_xp_tutoriel`).
TUTORIEL = REGLAGES["progression"]["xp"]["tutoriel"]
NIVEAU_DEPART = progression.etat_niveau(TUTORIEL, REGLAGES).niveau


def test_bandeau_sur_tous_les_ecrans():
    app = joueur_connecte()
    for ecran in ("collection", "compte"):
        aller(app, ecran)
        assert bandeau(app)["xp"] == TUTORIEL and bandeau(app)["niveau"] == NIVEAU_DEPART and bandeau(app)["seuils"][1] == REGLAGES["progression"]["coefficient"]
        assert pseudo_affiche(app) == REGLAGES["joueurs"]["pseudo"]["par_defaut"]  # sans nom Spotify


def test_pas_de_bandeau_pour_le_visiteur():
    app = AppTest.from_file("../app.py").run()
    assert not composants(app, "musytaste_bandeau")  # étape 0 du parcours : le booster de démo seul


def test_toucher_le_pseudo_ouvre_le_compte():
    app = toucher_pseudo(joueur_connecte())
    assert app.session_state["ecran"] == "compte"
    assert [t.value for t in app.title] == ["Compte"]


def test_xp_du_booster_du_jour_visible_tout_de_suite():
    """À l'ouverture : seule l'XP du booster horaire est donnée, avec son « +N XP » ; celle des cartes attend."""
    app = joueur_connecte()
    assert bandeau(app)["xp"] == TUTORIEL and bandeau(app)["gain"] is None
    ouvrir(app)
    attendu = REGLAGES["progression"]["xp"]["booster_quotidien"]
    assert bandeau(app)["xp"] == TUTORIEL + attendu
    assert bandeau(app)["gain"]["depuis"] == TUTORIEL and bandeau(app)["gain"]["montant"] == attendu
    assert bandeau(app)["niveau"] > NIVEAU_DEPART  # montée de niveau animée par le bandeau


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
    assert app.button(key="pseudo_compte_valider").label == "Modifier son pseudo"
    app.text_input(key="pseudo_compte").input("ab").run()
    app.button(key="pseudo_compte_valider").click().run()
    assert any("entre" in e.value for e in app.error)  # trop court : refusé
    app.text_input(key="pseudo_compte").input("Camille_B").run()
    app.button(key="pseudo_compte_valider").click().run()
    assert pseudo_affiche(app) == "Camille_B"
    assert any("Pseudo enregistré" in s.value for s in app.success)
    assert not any(e.label == "Journal d'XP" for e in app.expander)  # dans l'onglet Administrateur


def test_journal_d_xp_d_un_joueur_dans_l_onglet_administrateur():
    autre = remplir_catalogue()  # un joueur fictif qui a déjà gagné de l'XP (rattrapage du tutoriel)
    app = remplir_catalogue()
    app.secrets["ADMIN_JOUEUR_ID"] = app.session_state["joueur_id"]
    app.run()
    assert not any(e.label == "Journal d'XP" for e in app.expander)  # pas dans la collection
    aller(app, "admin")
    section = expander(app, "Journal d'XP")
    assert not section.proto.expanded and not section.dataframe  # aucun joueur choisi
    app.selectbox(key="admin_joueur_journal_xp").set_value(autre.session_state["joueur_id"]).run()
    assert not app.exception
    tableau = expander(app, "Journal d'XP").dataframe[0].value
    assert list(tableau.columns) == ["Date", "XP", "Source"] and len(tableau) >= 1
    assert all(x.startswith(("+", "-")) for x in tableau["XP"])
    total = sum(int(x) for x in tableau["XP"])
    assert f"{total} XP au total" in " ".join(c.value for c in expander(app, "Journal d'XP").caption)


def test_journal_d_xp_reserve_a_l_administrateur():
    app = remplir_catalogue()  # aperçu sans administrateur désigné : onglet visible, mais pas les joueurs
    aller(app, "admin")
    assert not any(e.label == "Journal d'XP" for e in app.expander)


def test_joueur_fictif_de_l_apercu_a_deja_un_pseudo():
    app = remplir_catalogue()
    assert pseudo_affiche(app).startswith("Joueur_fictif")


def test_outils_d_xp_caches_hors_apercu():
    app = joueur_connecte()
    assert not any("XP" in b.label or "niveau" in b.label for b in app.button)


def test_outils_d_xp_ajouter_et_fixer_le_niveau():
    app = outils(joueur_connecte(mode_apercu=True))
    next(b for b in app.button if b.label == "🛠️ Ajouter l'XP").click().run()  # par défaut : de quoi monter d'un niveau
    assert bandeau(app)["niveau"] == NIVEAU_DEPART + 1 and bandeau(app)["gain"]["montant"] > 0  # « +N XP » : toutes les sources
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

    def faux(booster_id, cartes_html, dos_html=None, libelles=None, xp=None, nouvelles=None, taps=None, couleurs=None):
        vrai(booster_id, cartes_html, dos_html, libelles, xp, nouvelles, taps, couleurs)
        return list(positions)

    monkeypatch.setattr(composant_booster, "cartes_a_retourner", faux)
    return positions


def test_retourner_les_cartes_credite_leur_xp_une_fois(retournees):
    app = ouvrir_booster_du_jour(mode_apercu=False)
    booster = app.session_state["booster"]
    xp = TUTORIEL + REGLAGES["progression"]["xp"]["booster_quotidien"]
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
    assert avant == TUTORIEL + REGLAGES["progression"]["xp"]["booster_quotidien"] + booster.xp_par_carte[0]
    retournees.clear()
    recharge = AppTest.from_file("../app.py")  # nouvelle session : le booster n'est plus affiché
    recharge.session_state["joueur_id"] = joueur
    recharge.run()
    assert not recharge.exception
    total = TUTORIEL + REGLAGES["progression"]["xp"]["booster_quotidien"] + sum(booster.xp_par_carte)
    assert bandeau(recharge)["xp"] == total
    assert bandeau(recharge)["gain"]["depuis"] == avant  # « +N XP » pour le reste
    encore = AppTest.from_file("../app.py")
    encore.session_state["joueur_id"] = joueur
    encore.run()
    assert bandeau(encore)["xp"] == total and bandeau(encore)["gain"] is None  # rien de plus


def test_changer_d_ecran_garde_les_cartes_a_retourner(retournees):
    app = ouvrir_booster_du_jour(mode_apercu=False)
    xp = bandeau(app)["xp"]
    aller(app, "compte")
    aller(app, "collection")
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
    tirees = len(app.session_state["booster"])
    assert tirees == cartes_du_joueur(app, "catalogue_commun")
    assert len(contenu["cartes"]) == tirees + 1
    assert "mt-carte-vinyles" in contenu["cartes"][-1]  # face cachée comme les autres, en dernier
    assert contenu["dos"][-1].startswith("<svg") and contenu["dos"][0] == ""  # "" : dos commun
    assert contenu["dos_defaut"] == composant_booster.DOS_CARTE
    total = app.session_state["booster"].total_vinyles
    assert solde_affiche(app) == total  # le bandeau est déjà à jour


def test_taps_des_cartes_passes_au_composant():
    """Cartes qui résistent (section 4.5) : le composant reçoit les taps enregistrés à l'ouverture ; la carte
    des Vinyles se retourne en 1 tap. Couleur de la rareté seulement pour l'éclat du retournement."""
    app = ouvrir_booster_du_jour(mode_apercu=False)
    boost, contenu = app.session_state["booster"], booster_contenu(app)
    assert contenu["taps"] == boost.taps + [1]
    assert len(contenu["couleurs"]) == len(contenu["cartes"]) and contenu["couleurs"][-1] == ""


def test_booster_demo_avec_taps():
    remplir_catalogue()
    app = ouvrir(AppTest.from_file("../app.py").run())
    contenu = booster(app)
    assert contenu["taps"] == app.session_state["booster"].taps and len(contenu["taps"]) == len(contenu["cartes"])


def test_booster_demo_sans_carte_des_vinyles():
    remplir_catalogue()
    contenu = booster(ouvrir(AppTest.from_file("../app.py").run()))
    assert not any("mt-carte-vinyles" in c for c in contenu["cartes"])


def test_outils_de_vinyles_caches_hors_apercu():
    app = joueur_connecte()
    assert not any("Vinyles" in b.label or "solde" in b.label for b in app.button)


def test_outils_de_vinyles_crediter_et_fixer_le_solde():
    app = outils(joueur_connecte(mode_apercu=True))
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
    app = aller(compte_de(ADMIN, ADMIN), "admin")
    assert not app.exception
    return app


def section(app: AppTest, titre: str) -> AppTest:
    """Ouvre l'onglet `titre` de « Réglages du jeu » (onglets à état, clé `admin_section`)."""
    app.session_state["admin_section"] = titre
    app.run()
    assert not app.exception
    return app


def test_onglet_admin_absent_sans_secret_et_pour_les_autres_joueurs():
    assert "Administrateur" not in noms_des_onglets(compte_de(ADMIN, None))
    assert "Administrateur" not in noms_des_onglets(compte_de(ADMIN, ""))
    assert "Administrateur" not in noms_des_onglets(compte_de("autre-joueur", ADMIN))
    assert "Administrateur" not in noms_des_onglets(compte_de(None, ADMIN))
    assert "Administrateur" in noms_des_onglets(compte_de(ADMIN, ADMIN))
    assert not any(b.label == TITRE_ADMIN for b in compte_de(ADMIN, ADMIN).button)  # plus de bouton dans le Compte


def test_compte_affiche_l_identifiant_du_joueur():
    assert any(ADMIN in c.value for c in compte_de(ADMIN, None).caption)


def test_ecran_admin_inaccessible_en_forcant_la_navigation():
    app = AppTest.from_file("../app.py")
    app.secrets["ADMIN_JOUEUR_ID"] = ADMIN
    app.session_state["joueur_id"] = "autre-joueur"
    app.session_state["ecran"] = "admin"
    app.run()
    assert not any(h.value == "Réglages du jeu" for h in app.header)
    assert not app.tabs


def test_ecran_admin_toutes_les_sections_sans_erreur():
    app = ecran_admin()
    assert any(t.value == "Administrateur" for t in app.title)
    assert any(h.value == "Réglages du jeu" for h in app.header)
    assert [h.value for h in app.header] == ["Joueurs", "Catalogue", "Réglages du jeu"]
    for titre in [t.label for t in app.tabs]:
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
    app = section(ecran_admin(), "Boosters")
    app.number_input(key="admin:boosters.demo.cartes::0").set_value(7).run()
    assert app.session_state["admin_brouillon"]["boosters.demo.cartes"] == 7
    assert app.button(key="admin_enregistrer").label == "Enregistrer (1)"
    app.button(key="admin_enregistrer").click().run()
    assert not app.exception
    assert any("réglage(s) enregistré(s)" in s.value for s in app.success)
    assert any("Cartes par booster" in c.value and "6 → 7" in c.value for c in app.caption)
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


# --- Section Boosters, en haut de la collection ---


def test_section_boosters_ouverte_avec_un_booster_puis_fermee_en_attente():
    app = joueur_connecte()
    premiere = next(e for e in app.expander if not e.label.startswith("🛠️"))
    assert premiere.label == "Boosters (1)" and premiere.proto.expanded  # un booster à ouvrir : l'un des deux
    assert booster(app)["etat"] == "choix"
    ouvrir(app)
    # Cartes à retourner : la section reste ouverte, il n'y a plus de booster à ouvrir.
    assert expander(app, "Boosters").label == "Boosters (0)" and expander(app, "Boosters").proto.expanded
    assert booster(app)["etat"] == "ouvert"

    retour = AppTest.from_file("../app.py")  # même jour, nouvelle visite : en attente du prochain booster
    retour.session_state["joueur_id"] = app.session_state["joueur_id"]
    retour.run()
    section = expander(retour, "Boosters")
    assert section.label == "Boosters (0)" and not section.proto.expanded
    assert booster(retour)["etat"] == "vide"  # le compte à rebours reste dans la section


def test_reserve_des_boosters_du_jour_au_niveau_10(monkeypatch):
    """Réserve de 2 au niveau 10 (statistique du joueur) : le booster d'hier et celui d'aujourd'hui."""
    from musytaste.depot import DepotMemoire

    xp = progression.xp_pour_niveau(10, REGLAGES)
    monkeypatch.setattr(DepotMemoire, "xp_joueur", lambda self, joueur: xp)
    app = joueur_connecte()
    assert expander(app, "Boosters").label == "Boosters (2)"
    ouvrir(app)
    assert expander(app, "Boosters").label == "Boosters (1)"


# --- Choix entre les deux boosters horaires ---


def test_choix_des_deux_boosters_du_jour_avec_leurs_cartes_et_stickers():
    app = remplir_catalogue()  # joueur fictif : ses écoutes simulées remplissent « Mon catalogue »
    choix = booster(app)
    assert choix["etat"] == "choix"
    options = {o["type"]: o for o in choix["options"]}
    for type_booster in ("mon_catalogue", "catalogue_commun"):
        conf = REGLAGES["boosters"][type_booster]
        assert options[type_booster]["nombre"] == cartes_du_joueur(app, type_booster) and options[type_booster]["disponible"]
        assert 0 < len(options[type_booster]["stickers"]) <= conf["stickers"]
        # Un sticker ne porte jamais d'identifiant de carte (ni donc de la source d'écoute).
        assert all(set(s) == {"categorie", "nom", "masque", "rotation", "couleur", "icone"}
                   for s in options[type_booster]["stickers"])
    assert options["mon_catalogue"]["theme"] != options["catalogue_commun"]["theme"]


def test_mon_catalogue_indisponible_sans_ecoute_avec_explication():
    app = joueur_connecte()  # aucune écoute : « Mon catalogue » est vide
    options = {o["type"]: o for o in booster(app)["options"]}
    minimum = REGLAGES["boosters"]["mon_catalogue"]["cartes_min"]
    assert not options["mon_catalogue"]["disponible"] and options["mon_catalogue"]["raison"] == f"0 / {minimum} cartes écoutées"
    assert options["catalogue_commun"]["disponible"]
    # Même forcé (choix posé en session), le paquet indisponible n'est pas proposé : retour au choix.
    choisir(app, "mon_catalogue")
    assert booster(app)["etat"] == "choix"


def test_choisir_mon_catalogue_changer_d_avis_puis_ouvrir():
    app = remplir_catalogue()
    choisir(app, "mon_catalogue")
    paquet = booster(app)
    assert (paquet["etat"], paquet["titre"], paquet["theme"]) == ("ferme", "Mon catalogue", "mon_catalogue")
    attendues = cartes_du_joueur(app, "mon_catalogue")
    assert paquet["nombre"] == attendues and paquet["stickers"]
    next(b for b in app.button if b.label == "← Changer de booster").click().run()
    assert booster(app)["etat"] == "choix"
    ouvrir(app, "mon_catalogue")
    assert len(app.session_state["booster"]) == attendues
    # Nouvelle visite le même jour : l'autre booster n'est plus proposé ; le paquet ouvert rappelle le choix.
    retour = AppTest.from_file("../app.py")
    retour.session_state["joueur_id"] = app.session_state["joueur_id"]
    retour.run()
    vide = booster(retour)
    assert vide["etat"] == "vide" and vide["choix"] == "Mon catalogue" and vide["theme"] == "mon_catalogue"
    assert not any(b.label == BOUTON_OUVRIR for b in retour.button)


def test_ouverture_complete_depuis_la_collection(retournees):
    app = joueur_connecte()
    cartes_avant = bandeau(app)["cartes"]
    ouvrir(app)
    assert app.session_state["ecran"] == "collection"
    boost = app.session_state["booster"]
    contenu = booster_contenu(app)
    assert len(contenu["cartes"]) == len(boost) + 1 and "mt-carte-vinyles" in contenu["cartes"][-1]
    xp = bandeau(app)["xp"]
    retournees.extend(range(len(contenu["cartes"])))  # avance rapide, carte des Vinyles comprise
    app.run()  # le fragment des cartes crédite après le bandeau : il est à jour à l'affichage suivant
    app.run()
    assert not app.exception
    assert bandeau(app)["xp"] == xp + sum(boost.xp_par_carte)
    assert bandeau(app)["cartes"] == cartes_avant + len({boost[p].id for p in boost.positions_nouvelles})
    assert len(cartes_affichees(expander(app, "Ma collection"))) == sections(app)[0] > 0


def test_debug_et_demo_depuis_la_collection():
    app = ouvrir_booster_du_jour(mode_apercu=True)
    assert any("Debug" in b.label for b in expander(app, "Boosters").button)
    demo = ouvrir(AppTest.from_file("../app.py").run())
    assert any(b.label == "Nouveau booster (démo)" for b in expander(demo, "Booster démo").button)


# --- Filtres Type et Rareté ---


def collection_garnie() -> AppTest:
    """Un joueur qui a écouté et ouvert le booster horaire : des cartes dans les deux sections."""
    return ouvrir(joueur_qui_a_ecoute())


def test_filtres_en_boutons_icones_dans_ma_collection():
    """Trois lignes (Type, Rareté, Palier), « Tous » coché par défaut sur chacune ; plus de liste déroulante."""
    app = collection_garnie()
    section = expander(app, "Ma collection")
    assert not section.selectbox
    code = filtres_affiches(section)
    lignes = re.findall(r'role="radiogroup" aria-label="([^"]+)" data-filtre="([^"]+)">(.*?)</div>', code)
    assert [(nom, cle) for nom, cle, _ in lignes] == [
        ("Type", "filtre_type"), ("Rareté", "filtre_rarete"), ("Palier de maîtrise", "filtre_palier")
    ]
    nombres = [len(re.findall("<button", boutons)) for *_, boutons in lignes]
    assert nombres == [4, 1 + len(REGLAGES["raretes"]["ordre"]), 1 + len(REGLAGES["maitrise"]["paliers"])]
    for *_, boutons in lignes:
        coches = re.findall(r'aria-checked="true" data-valeur="([^"]+)"', boutons)
        assert coches in (["tous"], ["toutes"])
    assert filtres_choisis(app) == ("tous", "toutes", "tous")


def ids_de_ma_collection(app: AppTest) -> list[str]:
    grilles = [json.loads(c.proto.json) for c in expander(app, "Ma collection").get("bidi_component")
               if c.proto.component_name == "musytaste_grille"]
    return [carte["id"] for g in grilles for carte in g["cartes"]]


@pytest.mark.parametrize("type_carte", ["artiste", "album", "morceau"])
def test_filtre_type_dans_ma_collection(type_carte):
    app = filtrer(collection_garnie(), type_carte)
    assert all(i.startswith(f"{type_carte}:") for i in ids_de_ma_collection(app))
    assert len(ids_de_ma_collection(app)) == sections(app)[0] == possedees_annoncees(app)[0]


def test_filtres_type_et_rarete_combines():
    app = collection_garnie()
    for type_carte in ("artiste", "album", "morceau"):
        for rarete in REGLAGES["raretes"]["ordre"]:
            filtrer(app, type_carte, rarete)
            cartes = cartes_affichees(expander(app, "Ma collection"))
            assert all(i.startswith(f"{type_carte}:") for i in ids_de_ma_collection(app))
            assert all(f">{LIBELLES[rarete]}</div>" in c for c in cartes)
            assert len(cartes) == sections(app)[0] == possedees_annoncees(app)[0]
            assert expander(app, "À obtenir").label.startswith(
                f"À obtenir · {dict(artiste='Artistes', album='Albums', morceau='Morceaux')[type_carte]}, {LIBELLES[rarete]} ("
            )


def test_compteurs_suivent_les_filtres():
    app = collection_garnie()
    tout = possedees_annoncees(app)
    a_obtenir = sections(app)[1]
    assert expander(app, "À obtenir").label == f"À obtenir ({a_obtenir})"  # sans filtre, pas de rappel
    par_type = [(possedees_annoncees(filtrer(app, t)), sections(app)[1]) for t in ("artiste", "album", "morceau")]
    assert sum(p[0] for p, _ in par_type) == tout[0] and sum(p[1] for p, _ in par_type) == tout[1]
    assert sum(i for _, i in par_type) == a_obtenir  # « À obtenir » suit aussi les filtres
    par_rarete = [possedees_annoncees(filtrer(app, rarete=r)) for r in REGLAGES["raretes"]["ordre"]]
    assert sum(p[0] for p in par_rarete) == tout[0] and sum(p[1] for p in par_rarete) == tout[1]
    assert all(x <= y for x, y in par_rarete)


def test_filtres_gardes_entre_les_relances_et_les_ecrans(retournees):
    app = filtrer(collection_garnie(), "album", "commune")
    retournees.append(0)  # un retournement de carte relance l'app
    app.run()
    assert filtres_choisis(app) == ("album", "commune", "tous")
    assert 'aria-checked="true" data-valeur="album"' in filtres_affiches(expander(app, "Ma collection"))
    aller(app, "compte")
    aller(app, "collection")
    assert filtres_choisis(app) == ("album", "commune", "tous")
    assert all(i.startswith("album:") for i in ids_de_ma_collection(app))


# --- Onglet « Mon catalogue » et gommette « 1er » dans la collection ---


def test_onglets_creations_ecoutes_bac_sous_les_filtres(monkeypatch):
    from musytaste import collection, jeu

    app = collection_garnie()
    onglet = app.segmented_control(key="onglet_collection")
    assert onglet.value == "toutes"
    assert filtres_affiches(expander(app, "Ma collection"))  # les onglets sont sous les filtres
    toutes = ids_de_ma_collection(app)
    assert len(toutes) >= 3
    # Le joueur fictif a fait entrer et écouté tout le catalogue : on lui en attribue seulement une partie.
    creees, ecoutees = set(toutes[:1]), set(toutes[:2])
    monkeypatch.setattr(collection, "creees_par", lambda entites, joueur_id: creees)
    monkeypatch.setattr(jeu, "perimetre_mon_catalogue", lambda *args: {i: 1 for i in ecoutees})
    app.run()
    n = len(toutes)
    assert app.segmented_control(key="onglet_collection").options == [
        f"Toutes {n}", "Créations 1", "Écoutes 2", f"Bac {n - 2}"
    ]
    attendus = {"creations": creees, "ecoutes": ecoutees, "bac": set(toutes) - ecoutees, "toutes": set(toutes)}
    for nom, ids in attendus.items():
        app.segmented_control(key="onglet_collection").set_value(nom).run()
        assert not app.exception
        assert set(ids_de_ma_collection(app)) == ids
        assert len(ids) == sections(app)[0] == possedees_annoncees(app)[0]
    # Le choix est gardé entre les écrans, comme les filtres.
    app.segmented_control(key="onglet_collection").set_value("bac").run()
    aller(app, "compte")
    aller(app, "collection")
    assert app.segmented_control(key="onglet_collection").value == "bac"


def test_gommette_premier_dans_la_collection():
    app = collection_garnie()  # catalogue neuf : le joueur est le premier à tirer chaque carte de son booster
    cartes = cartes_affichees(expander(app, "Ma collection"))
    assert cartes and all("mt-gommette-premier" in c for c in cartes)


# --- Suppression du compte (section 7.3 du document de conception) ---


def pseudo_du_compte(app: AppTest) -> str:
    """Le pseudo du joueur, lu dans le champ de l'écran Compte."""
    aller(app, "compte")
    return app.text_input(key="pseudo_compte").value


def confirmer_suppression(app: AppTest, tape: str, bouton: str = "Supprimer définitivement") -> AppTest:
    next(t for t in app.text_input if t.label.startswith("Pour confirmer")).set_value(tape)
    next(b for b in app.button if b.label == bouton).click().run()
    assert not app.exception
    return app


def test_supprimer_mon_compte_demande_le_pseudo_puis_ramene_au_visiteur():
    app = remplir_catalogue()
    pseudo = pseudo_du_compte(app)
    # Zone danger en bas de l'écran Compte : rien n'est demandé avant d'appuyer sur le bouton.
    assert not any(t.label.startswith("Pour confirmer") for t in app.text_input)
    next(b for b in app.button if b.key == "suppression_ouvrir").click().run()
    assert any("Cette action est définitive" in m.value for m in app.markdown)
    confirmer_suppression(app, "pas-le-bon")
    assert any("ne correspond pas" in e.value for e in app.error)
    assert app.session_state["joueur_id"]
    confirmer_suppression(app, pseudo)
    assert "joueur_id" not in app.session_state
    assert any("Votre compte a été supprimé" in s.value for s in app.success)
    assert noms_des_onglets(app) == []  # écran du visiteur : ni bandeau ni navigation


def test_l_administrateur_voit_les_joueurs_et_en_supprime_un():
    autre = remplir_catalogue()  # un joueur fictif, dans son propre onglet
    pseudo_autre = pseudo_du_compte(autre)
    app = remplir_catalogue()
    app.secrets["ADMIN_JOUEUR_ID"] = app.session_state["joueur_id"]
    app.run()
    # Son propre compte ne peut pas être supprimé.
    aller(app, "compte")
    assert next(b for b in app.button if b.key == "suppression_ouvrir").disabled
    aller(app, "admin")
    assert nombre_du_titre(expander(app, "Liste des joueurs")) == 2
    app.selectbox(key="admin_joueur_a_supprimer").set_value(autre.session_state["joueur_id"]).run()
    confirmer_suppression(app, pseudo_autre, "Supprimer définitivement ce joueur")
    assert any("supprimé" in s.value for s in app.success)
    assert nombre_du_titre(expander(app, "Liste des joueurs")) == 1
    assert any("1 compte supprimé" in w.value for w in app.warning)  # rappel : le retirer chez Spotify
    next(b for b in app.button if b.label == "C'est fait").click().run()
    assert not any("compte supprimé" in w.value for w in app.warning)
    # L'onglet du joueur supprimé est déconnecté à la vérification suivante de sa session.
    autre.session_state["session_verifiee_le"] = None
    autre.run()
    assert "joueur_id" not in autre.session_state
    assert any("session a pris fin" in i.value for i in autre.info)


def test_un_autre_joueur_dans_le_meme_onglet_garde_sa_session():
    """La vérification de session (compte supprimé ailleurs) ne déconnecte pas un joueur qui en remplace un autre."""
    app = remplir_catalogue()
    premier = app.session_state["joueur_id"]
    aller(app, "admin")
    next(b for b in app.button if b.label == "🛠️ Nouveau joueur fictif, au début du parcours").click().run()
    app.session_state["session_verifiee_le"] = None
    app.run()
    assert app.session_state["joueur_id"] not in (None, premier)


def test_l_administrateur_offre_un_booster_a_un_joueur():
    autre = remplir_catalogue()
    avant = nombre_du_titre(expander(autre, "Boosters"))
    app = remplir_catalogue()
    app.secrets["ADMIN_JOUEUR_ID"] = app.session_state["joueur_id"]
    app.run()
    aller(app, "admin")
    assert app.button(key="admin_offrir_un").disabled  # aucun joueur choisi
    app.selectbox(key="admin_joueur_a_gater").set_value(autre.session_state["joueur_id"]).run()
    app.button(key="admin_offrir_un").click().run()
    assert not app.exception
    assert any("Booster offert" in s.value for s in app.success)
    autre.run()
    assert nombre_du_titre(expander(autre, "Boosters")) == avant + 1


def test_tableau_des_joueurs_avec_boosters_connexion_et_cartes_creees():
    app = remplir_catalogue()  # un joueur fictif connecté, qui a fait entrer des cartes par ses écoutes
    app.secrets["ADMIN_JOUEUR_ID"] = app.session_state["joueur_id"]
    app.run()
    aller(app, "admin")
    tableau = expander(app, "Liste des joueurs").dataframe[0].value
    assert list(tableau.columns) == ["Pseudo", "Nom Spotify", "Niveau", "Cartes", "Créées", "Boosters ouverts",
                                     "Dernière connexion", "Inscrit le"]
    ligne = tableau.iloc[0]
    assert ligne["Créées"] > 0 and ligne["Boosters ouverts"] == 0 and ligne["Dernière connexion"] != "—"


# --- Outils de l'administrateur : création de cartes et journal des cartes créées ---


def test_creation_de_cartes_et_journal_pour_l_administrateur():
    remplir_catalogue()
    app = AppTest.from_file("../app.py")
    app.secrets["ADMIN_JOUEUR_ID"] = "joueur-admin"
    app.session_state["joueur_id"] = "joueur-admin"
    aller(app.run(), "admin")
    assert not app.exception
    interrupteur = next(t for t in app.toggle if t.label == "Créer des cartes à partir des écoutes")
    assert interrupteur.value is True
    journal = expander(app, "Journal des cartes créées")
    assert any(c.value.endswith("carte(s) créée(s) pour ces filtres.") for c in journal.caption)
    assert [s.label for s in journal.selectbox] == ["Joueur", "Type", "Rareté"]
    try:
        interrupteur.set_value(False).run()
        assert not app.exception
        assert next(t for t in app.toggle if t.label == "Créer des cartes à partir des écoutes").value is False
        assert any(w.value.startswith("Création suspendue") for w in app.warning)
        assert any(c.value.startswith("Dernier changement le ") for c in app.caption)  # auteur et date
    finally:  # le dépôt en mémoire est partagé par les tests : on remet la création en marche
        next(t for t in app.toggle if t.label == "Créer des cartes à partir des écoutes").set_value(True).run()
    assert next(t for t in app.toggle if t.label == "Créer des cartes à partir des écoutes").value is True


def test_outils_de_creation_caches_aux_autres_joueurs():
    """Aperçu sans administrateur désigné… mais avec un administrateur : un autre joueur voit l'onglet
    (outils de test) sans l'interrupteur ni le journal."""
    app = AppTest.from_file("../app.py")
    app.secrets["MODE_APERCU"] = "true"
    app.secrets["ADMIN_JOUEUR_ID"] = "joueur-admin"
    app.session_state["joueur_id"] = "joueur-admin"
    aller(app.run(), "admin")
    app.session_state["joueur_id"] = "un-autre-joueur"
    app.run()
    assert not any(t.label == "Créer des cartes à partir des écoutes" for t in app.toggle)
    assert not any(e.label == "Journal des cartes créées" for e in app.expander)


# --- Booster d'écoute : onglets « Horaires » et « Écoute » (section 4.1) ---

BOUTON_MINUTES = "🛠️ Simuler des minutes d'écoute"


def simuler_minutes(app: AppTest, minutes: int) -> AppTest:
    """Outil d'aperçu de l'onglet Administrateur, puis retour à la collection."""
    aller(app, "admin")
    app.number_input(key="apercu_minutes_ecoute").set_value(minutes)
    next(b for b in app.button if b.label == BOUTON_MINUTES).click().run()
    assert not app.exception
    return aller(app, "collection")


def onglets_boosters(app: AppTest) -> list[str]:
    return list(app.segmented_control(key="onglets_boosters").options)


def test_onglets_horaires_et_ecoute_avec_leur_nombre_de_boosters():
    app = remplir_catalogue()
    assert onglets_boosters(app) == ["Horaires (1)", "Écoute (0)"]
    assert app.segmented_control(key="onglets_boosters").value == "horaires"  # celui qui a un booster à ouvrir
    simuler_minutes(app, REGLAGES["progression"]["statistiques"]["recharge"]["ecoute"]["1"])
    assert onglets_boosters(app) == ["Horaires (1)", "Écoute (1)"]
    assert nombre_du_titre(expander(app, "Boosters")) == 2


def jauge_ecoute(app: AppTest) -> int:
    """Minutes de la jauge « Prochain booster : X / 120 min » de l'onglet « Écoute »."""
    textes = [p.proto.text for p in app.get("progress") if "Prochain booster" in p.proto.text]
    return int(re.search(r": (\d+) / ", textes[0]).group(1))


def test_onglet_ecoute_jauge_et_ouverture():
    app = remplir_catalogue()
    app.segmented_control(key="onglets_boosters").set_value("ecoute").run()
    depart = jauge_ecoute(app)  # les écoutes fictives du départ comptent déjà quelques minutes
    par_booster = REGLAGES["progression"]["statistiques"]["recharge"]["ecoute"]["1"]
    simuler_minutes(app, par_booster - depart + 10)
    app.segmented_control(key="onglets_boosters").set_value("ecoute").run()
    assert not app.exception
    assert jauge_ecoute(app) == 10
    paquet = booster(app)
    assert paquet["etat"] == "ferme" and paquet["theme"] == "ecoute"
    assert paquet["nombre"] == REGLAGES["progression"]["statistiques"]["cartes_par_booster"]["ecoute"]["1"]
    next(b for b in app.button if b.label == BOUTON_OUVRIR).click().run()
    assert not app.exception
    assert booster(app)["etat"] == "ouvert"
    assert app.segmented_control(key="onglets_boosters").value == "ecoute"  # le dernier choisi reste
    assert onglets_boosters(app) == ["Horaires (1)", "Écoute (0)"]
    # Les cartes du booster d'écoute ne remplacent pas le choix du booster horaire.
    app.segmented_control(key="onglets_boosters").set_value("horaires").run()
    assert booster(app)["etat"] == "choix"


def test_onglet_ecoute_ouvert_d_abord_s_il_est_le_seul_a_avoir_un_booster():
    app = remplir_catalogue()
    ouvrir(app)  # le booster horaire du créneau
    simuler_minutes(app, 120)
    if "onglet_boosters" in app.session_state:  # nouvelle visite : aucun onglet choisi
        del app.session_state["onglet_boosters"]
    app.run()
    assert onglets_boosters(app) == ["Horaires (0)", "Écoute (1)"]
    assert app.segmented_control(key="onglets_boosters").value == "ecoute"
