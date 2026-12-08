"""Démo Musytaste : booster quotidien, collection et compte Spotify."""

import json
import random
import uuid
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import streamlit as st

from interface import LIBELLES, PLURIELS, STYLE, grille_html
from musytaste import sessions, spotify
from musytaste.booster import tirer_booster
from musytaste.catalogue import CATEGORIES_DYNAMIQUES, cartes
from musytaste.depot import DepotIndisponible, DepotMemoire, DepotSupabase, EtatBase
from musytaste.ecoutes import ecoutes_simulees
from musytaste.jeu import (
    BoosterDejaOuvert,
    CatalogueVide,
    booster_quotidien_disponible,
    importer_ecoutes,
    ouvrir_booster_quotidien,
)
from musytaste.reglages import charger

st.set_page_config(page_title="Musytaste – booster", page_icon="🎴", layout="centered")

REGLAGES = charger()
MESSAGE_CATALOGUE_VIDE = "Le catalogue est vide : il se construit avec les écoutes des joueurs."

# Écrans de la navigation : clé → libellé du bouton (icônes Material intégrées à Streamlit).
ECRANS = {
    "booster": ":material/style: Booster",
    "collection": ":material/collections_bookmark: Collection",
    "compte": ":material/settings: Compte",
}
LECTURES: dict = {}  # vidé à chaque affichage : la page entière est réexécutée à chaque clic


def secrets_section(nom: str) -> dict:
    try:
        return dict(st.secrets.get(nom, {}))
    except FileNotFoundError:
        return {}


def mode_apercu() -> bool:
    try:
        return str(st.secrets.get("MODE_APERCU", "false")).lower() == "true"
    except FileNotFoundError:
        return False


def config_supabase() -> tuple[str, str]:
    conf = secrets_section("supabase")
    return str(conf.get("url", "")).strip(), str(conf.get("cle_secrete", "")).strip()


def depot():
    """Supabase si configuré, sinon stockage en mémoire (perdu au redémarrage de l'app)."""
    return depot_pour(*config_supabase())


@st.cache_resource(show_spinner=False)
def depot_pour(url: str, cle: str):
    if url and cle:
        try:
            return DepotSupabase.depuis_config(url, cle)
        except Exception as erreur:  # noqa: BLE001 — affiché dans l'indicateur d'état
            return DepotIndisponible(erreur=erreur)
    return DepotMemoire()


@st.cache_data(ttl=60, show_spinner=False)
def etat_base(_depot, cle_cache: str) -> EtatBase:
    """Vérifié au plus une fois par minute par configuration, pour ne pas interroger la base à chaque clic."""
    return _depot.verifier()


def etat_base_actuel() -> EtatBase:
    url, cle = config_supabase()
    return etat_base(depot(), f"{url}|{hash(cle)}")


def bandeau_erreur_base() -> None:
    """Hors de l'écran Compte : une base en erreur doit se voir sans aller la chercher."""
    etat = etat_base_actuel()
    if etat.niveau == "erreur":
        st.error(f"🔴 {etat.titre}. Détails dans l'écran Compte.")


def indicateur_base() -> None:
    url, _ = config_supabase()
    etat = etat_base_actuel()
    pastille = {"ok": "🟢", "memoire": "🟠", "erreur": "🔴"}[etat.niveau]
    resume = f"{pastille} {etat.titre}"
    if etat.latence_ms is not None:
        resume += f" · {etat.latence_ms} ms"
    with st.expander(resume, expanded=etat.niveau == "erreur"):
        if etat.detail:
            (st.error if etat.niveau == "erreur" else st.info)(etat.detail)
        if url:
            st.write(f"Projet : `{url}`")  # l'adresse n'est pas secrète, la clé n'est jamais affichée
        if etat.lignes:
            st.write("Contenu de la base : " + " · ".join(f"{table} **{n}**" for table, n in etat.lignes.items()))
        st.caption(f"Vérifié à {datetime.now(ZoneInfo(REGLAGES['temps']['fuseau_horaire'])):%H:%M:%S}.")
        if st.button("Revérifier maintenant"):
            etat_base.clear()
            st.rerun()


def entites_du_catalogue() -> list:
    """Artistes, albums et morceaux, lus une seule fois par affichage de page."""
    if "entites" not in LECTURES:
        LECTURES["entites"] = depot().entites_catalogue()
    return LECTURES["entites"]


def catalogue() -> list:
    """Le catalogue dynamique, relu à chaque affichage ; vide si la base est injoignable."""
    try:
        return cartes(entites_du_catalogue(), REGLAGES)
    except Exception:  # noqa: BLE001 — base injoignable : l'indicateur d'état l'affiche déjà
        return []


def premiers_tirages(joueur_id: str | None) -> set[str]:
    """Cartes que ce joueur a été le premier à tirer."""
    if joueur_id is None:
        return set()
    return {e.carte_id for e in entites_du_catalogue() if e.premier_tirage_par == joueur_id}


def afficher_cartes(
    cartes, exemplaires: dict | None = None, griser_absentes: bool = False, premiers: set | None = None
) -> None:
    """Une seule grille HTML : st.columns empilerait les cartes une par une sur téléphone."""
    st.markdown(grille_html(cartes, exemplaires, griser_absentes, premiers), unsafe_allow_html=True)


@st.cache_resource
def demandes_spotify() -> spotify.DemandesEnAttente:
    """Partagé entre les sessions : le retour depuis Spotify ouvre une nouvelle session."""
    return spotify.DemandesEnAttente()


def config_spotify() -> dict | None:
    try:
        conf = st.secrets.get("spotify", {})
    except FileNotFoundError:
        return None
    client_id = str(conf.get("client_id", "")).strip()
    redirect_uri = str(conf.get("redirect_uri", "")).strip()  # un espace en trop suffit à faire échouer Spotify
    if client_id and redirect_uri:
        return {"client_id": client_id, "redirect_uri": redirect_uri}
    return None


def traiter_retour_spotify(conf: dict) -> None:
    """Au retour de Spotify, l'adresse contient ?code=...&state=... (ou ?error=...)."""
    params = st.query_params
    if "error" in params:
        st.session_state["spotify_erreur"] = "Connexion Spotify annulée."
        st.session_state["ecran"] = "compte"
    elif "code" in params and "state" in params:
        st.session_state["ecran"] = "compte"  # le résultat de la connexion s'affiche dans l'écran Compte
        verificateur = demandes_spotify().consommer(params["state"])
        if verificateur is None:
            st.session_state["spotify_erreur"] = "Demande de connexion expirée : recommencez."
        else:
            try:
                jetons = spotify.echanger_code(conf["client_id"], conf["redirect_uri"], params["code"], verificateur)
                st.session_state["spotify_jeton"] = jetons["access_token"]
                profil = spotify.profil(jetons["access_token"])
                st.session_state["spotify_profil"] = profil
                # La connexion Spotify crée ou retrouve le compte joueur (un compte Spotify = un joueur).
                st.session_state["joueur_id"] = depot().joueur_par_spotify(profil["id"], profil.get("display_name"))
                st.session_state.pop("deconnecte", None)
                importer_depuis_spotify(jetons["access_token"], st.session_state["joueur_id"])
            except spotify.ErreurSpotify as erreur:
                st.session_state["spotify_erreur"] = str(erreur)
    else:
        return
    st.query_params.clear()  # un code ne sert qu'une fois


def importer_depuis_spotify(jeton: str, joueur_id: str) -> None:
    """À chaque connexion : les écoutes récentes enrichissent le catalogue commun."""
    try:
        ecoutes = spotify.ecoutes_au_format_commun(jeton, REGLAGES)
        crees = importer_ecoutes(depot(), joueur_id, ecoutes, REGLAGES, datetime.now(timezone.utc))
        st.session_state["import_message"] = f"Vos écoutes récentes ont ajouté {crees} éléments au catalogue."
    except Exception as erreur:  # noqa: BLE001 — l'import ne doit pas empêcher la connexion
        st.session_state["import_message"] = f"Import de vos écoutes impossible : {erreur}"


def outils_apercu() -> None:
    """Outil de test (aperçu seulement) : écoutes fictives, à la place de Spotify."""
    with st.expander("🛠️ Outils de test"):
        st.caption("Écoutes fictives : noms inventés, aucune donnée réelle.")
        if st.button("🛠️ Simuler des écoutes fictives"):
            maintenant = datetime.now(timezone.utc)
            joueur_id = st.session_state.get("joueur_id")
            if joueur_id is None:
                joueur_id = depot().joueur_par_spotify(f"apercu:{uuid.uuid4()}", "Joueur fictif")
                st.session_state["joueur_id"] = joueur_id
                st.session_state.pop("deconnecte", None)
            ecoutes = ecoutes_simulees(REGLAGES, random.Random(), maintenant)
            crees = importer_ecoutes(depot(), joueur_id, ecoutes, REGLAGES, maintenant)
            st.session_state["import_message"] = (
                f"{len(ecoutes)} écoutes fictives simulées, {crees} éléments ajoutés au catalogue."
            )
            st.rerun()


def maintenir_session() -> None:
    """Reconnecte le joueur grâce au cookie de session, ou ouvre une session s'il vient de se connecter."""
    if st.session_state.get("deconnecte"):
        return
    maintenant = datetime.now(timezone.utc)
    try:
        if "joueur_id" not in st.session_state:
            jeton = st.context.cookies.get(sessions.NOM_COOKIE)
            if joueur := sessions.joueur_de_session(depot(), jeton, maintenant):
                st.session_state["joueur_id"] = joueur
                st.session_state["session_jeton"] = jeton
        elif "session_jeton" not in st.session_state:
            jeton = sessions.ouvrir_session(depot(), st.session_state["joueur_id"], maintenant)
            st.session_state["session_jeton"] = jeton
            st.session_state["cookie_a_ecrire"] = (jeton, sessions.DUREE_SESSION_JOURS * 86400)
    except Exception:  # noqa: BLE001 — base injoignable : l'indicateur d'état l'affiche déjà
        pass


def ecrire_cookie_en_attente() -> None:
    """Écrit (ou efface, avec une durée de 0) le cookie de session dans le navigateur."""
    en_attente = st.session_state.pop("cookie_a_ecrire", None)
    if en_attente is None:
        return
    valeur, duree = en_attente
    cookie = json.dumps(f"{sessions.NOM_COOKIE}={valeur}; path=/; max-age={duree}; SameSite=Lax")
    st.html(
        f"<script>document.cookie = {cookie} + (location.protocol === 'https:' ? '; Secure' : '');</script>",
        unsafe_allow_javascript=True,
    )


def bouton_deconnexion() -> None:
    if st.button("Se déconnecter"):
        sessions.fermer_session(depot(), st.session_state.get("session_jeton"))
        for cle in ("spotify_jeton", "spotify_profil", "joueur_id", "booster", "session_jeton"):
            st.session_state.pop(cle, None)
        st.session_state["deconnecte"] = True  # le cookie reste lisible jusqu'au rechargement de la page
        st.session_state["cookie_a_ecrire"] = ("", 0)
        st.rerun()


def onglet_compte() -> None:
    """Connexion Spotify, déconnexion et état de la base de données."""
    st.title("Compte")
    indicateur_base()
    onglet_spotify()


def onglet_spotify() -> None:
    conf = config_spotify()
    if conf is None:
        st.info("Spotify n'est pas configuré : ajoutez client_id et redirect_uri dans les secrets (voir docs/SETUP.md).")
        return

    if erreur := st.session_state.pop("spotify_erreur", None):
        st.error(erreur)

    profil = st.session_state.get("spotify_profil")
    if profil is None:
        joueur_id = st.session_state.get("joueur_id")
        if joueur_id:
            # Reconnecté par le cookie : le compte joueur est retrouvé, mais pas le jeton Spotify.
            st.success(f"Connecté : {depot().nom_joueur(joueur_id) or 'joueur'}")
            st.write("Reconnectez Spotify pour voir vos dernières écoutes.")
        else:
            st.write("Reliez votre compte pour que le jeu suive ce que vous écoutez.")
            st.caption("Prototype : seuls les 5 testeurs déclarés dans l'app Spotify peuvent se connecter.")
        state, verificateur = demandes_spotify().creer()
        url = spotify.url_autorisation(conf["client_id"], conf["redirect_uri"], state, verificateur)
        st.link_button("Reconnecter Spotify" if joueur_id else "Relier mon compte Spotify", url, type="primary")
        st.caption("Adresse de retour envoyée à Spotify (doit figurer à l'identique dans Redirect URIs) :")
        st.code(conf["redirect_uri"], language=None)
        if joueur_id:
            bouton_deconnexion()
        return

    st.success(f"Compte relié : {profil.get('display_name') or profil['id']}")
    try:
        ecoutes = spotify.ecoutes_recentes(st.session_state["spotify_jeton"])
    except spotify.ErreurSpotify as erreur:
        st.error(str(erreur))
        ecoutes = []
    if ecoutes:
        st.write("Vos dernières écoutes :")
        for e in ecoutes:
            st.write(f"- **{e['titre']}** — {e['artistes']}")
    bouton_deconnexion()


conf_spotify = config_spotify()
if conf_spotify:
    traiter_retour_spotify(conf_spotify)
maintenir_session()

def onglet_booster() -> None:
    st.title("Booster quotidien")
    if mode_apercu():
        outils_apercu()
    if message := st.session_state.pop("import_message", None):
        st.success(message)

    joueur_id = st.session_state.get("joueur_id")
    cartes_du_jeu = catalogue()
    if not cartes_du_jeu:
        st.info(MESSAGE_CATALOGUE_VIDE)

    if joueur_id is None:
        st.caption("Mode démo : reliez votre compte dans l'écran Compte pour garder vos cartes.")
        # Mode démo : le tirage n'est pas enregistré et ne compte pas comme « premier tirage ».
        if cartes_du_jeu and st.button("Ouvrir un booster", type="primary"):
            st.session_state["booster"] = tirer_booster("quotidien", cartes_du_jeu, REGLAGES, random.Random())
    elif cartes_du_jeu:
        maintenant = datetime.now(timezone.utc)
        disponible = booster_quotidien_disponible(depot(), joueur_id, maintenant, REGLAGES)
        if disponible:
            if st.button("Ouvrir mon booster du jour", type="primary"):
                try:
                    st.session_state["booster"] = ouvrir_booster_quotidien(
                        depot(), joueur_id, cartes_du_jeu, REGLAGES, random.Random(), maintenant
                    )
                    st.rerun()  # réaffiche la page : le bouton disparaît, la collection est à jour
                except BoosterDejaOuvert:
                    st.warning("Booster déjà ouvert aujourd'hui.")
                except CatalogueVide:
                    st.info(MESSAGE_CATALOGUE_VIDE)
        else:
            if "booster" not in st.session_state:
                st.info("Booster du jour déjà ouvert. Revenez demain, après minuit (heure de Paris) !")
            # Outil de debug temporaire, visible seulement dans l'aperçu (MODE_APERCU).
            if mode_apercu() and st.button("🛠️ Debug : ouvrir un autre booster"):
                st.session_state["booster"] = ouvrir_booster_quotidien(
                    depot(), joueur_id, cartes_du_jeu, REGLAGES, random.Random(), maintenant, ignorer_limite=True
                )
                st.rerun()

    if booster := st.session_state.get("booster"):
        afficher_cartes(booster, premiers=premiers_tirages(joueur_id))


def onglet_collection() -> None:
    """Tout le catalogue, par catégorie ; les cartes pas encore obtenues sont grisées."""
    joueur_id = st.session_state.get("joueur_id")
    possedees = depot().collection(joueur_id) if joueur_id else {}
    cartes_du_jeu = catalogue()
    if not cartes_du_jeu:
        st.info(MESSAGE_CATALOGUE_VIDE)
        return
    if joueur_id is None:
        st.info(
            "Reliez votre compte dans l'écran Compte pour garder vos cartes. "
            f"Voici les {len(cartes_du_jeu)} cartes du jeu."
        )
    else:
        ids_du_jeu = {carte.id for carte in cartes_du_jeu}
        obtenues = sum(1 for carte_id in possedees if carte_id in ids_du_jeu)
        st.write(f"**{obtenues}** cartes différentes sur {len(cartes_du_jeu)}.")

    ordre = REGLAGES["raretes"]["ordre"]
    # Conteneur horizontal plutôt que st.columns : les deux filtres restent côte à côte sur téléphone.
    with st.container(horizontal=True):
        affichage = st.selectbox("Afficher", ["Toutes", "Possédées", "Manquantes"], width="stretch")
        rarete = st.selectbox(
            "Rareté", ["toutes", *ordre], format_func=lambda r: LIBELLES.get(r, "Toutes"), width="stretch"
        )

    def filtrees(categorie: str) -> list:
        choisies = [
            c for c in cartes_du_jeu
            if c.categorie == categorie
            and rarete in ("toutes", c.rarete)
            and (affichage == "Toutes" or (c.id in possedees) == (affichage == "Possédées"))
        ]
        return sorted(choisies, key=lambda c: (-ordre.index(c.rarete), c.nom))

    def compte(categorie: str) -> str:
        de_la_categorie = [c for c in cartes_du_jeu if c.categorie == categorie]
        return f"{sum(c.id in possedees for c in de_la_categorie)}/{len(de_la_categorie)}"

    # « Toutes » garde l'ancien affichage (une section par catégorie), utile pour le debug.
    onglets = st.tabs([f"{PLURIELS[c]} · {compte(c)}" for c in CATEGORIES_DYNAMIQUES] + ["Toutes"])
    for onglet, categorie in zip(onglets, CATEGORIES_DYNAMIQUES):
        with onglet:
            if choisies := filtrees(categorie):
                afficher_cartes(choisies, possedees, griser_absentes=True)
            else:
                st.caption("Aucune carte avec ces filtres.")
    with onglets[-1]:
        for categorie, info in REGLAGES["categories"].items():
            if choisies := filtrees(categorie):
                st.subheader(f"{info['label']} · {compte(categorie)}")
                afficher_cartes(choisies, possedees, griser_absentes=True)


st.html(STYLE)  # styles de la grille des cartes, injectés une fois par page
st.session_state.setdefault("ecran", "booster")  # pas de `default=` : le retour de Spotify fixe déjà l'écran
ecran = st.segmented_control(
    "Navigation",
    list(ECRANS),
    format_func=ECRANS.get,
    key="ecran",
    required=True,  # un second appui sur l'écran actif ne le désélectionne pas
    label_visibility="collapsed",
    width="stretch",
)
if ecran != "compte":
    bandeau_erreur_base()

if ecran == "booster":
    onglet_booster()
elif ecran == "collection":
    onglet_collection()
else:
    onglet_compte()

ecrire_cookie_en_attente()
