"""Démo Musytaste : booster quotidien, collection et compte Spotify."""

import html
import random
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import streamlit as st

from musytaste import spotify
from musytaste.booster import tirer_booster
from musytaste.catalogue import catalogue_demo
from musytaste.depot import DepotIndisponible, DepotMemoire, DepotSupabase, EtatBase
from musytaste.jeu import BoosterDejaOuvert, booster_quotidien_disponible, ouvrir_booster_quotidien
from musytaste.reglages import charger

st.set_page_config(page_title="Musytaste – booster", page_icon="🎴", layout="centered")

REGLAGES = charger()
CATALOGUE = catalogue_demo(REGLAGES)
CARTES_PAR_ID = {carte.id: carte for carte in CATALOGUE}

COULEURS = {
    "commune": "#8a8f98",
    "peu_commune": "#2e9e5b",
    "rare": "#2f6fd6",
    "epique": "#8e44c9",
    "legendaire": "#d4a017",
}
LIBELLES = {
    "commune": "Commune",
    "peu_commune": "Peu commune",
    "rare": "Rare",
    "epique": "Épique",
    "legendaire": "Légendaire",
}


def carte_html(carte) -> str:
    couleur = COULEURS[carte.rarete]
    initiales = "".join(mot[0] for mot in carte.nom.split()[:2]).upper()
    return (
        f'<div style="border:3px solid {couleur};border-radius:14px;padding:16px 10px;'
        f'text-align:center;margin-bottom:12px;background:{couleur}1a">'
        f'<div style="font-size:2.4rem;font-weight:700;color:{couleur}">{html.escape(initiales)}</div>'
        f'<div style="font-weight:600;margin-top:6px">{html.escape(carte.nom)}</div>'
        f'<div style="font-size:0.85rem;opacity:0.75">{html.escape(carte.categorie_label)}</div>'
        f'<div style="font-size:0.75rem;font-weight:700;color:{couleur};text-transform:uppercase;'
        f'margin-top:8px">{LIBELLES[carte.rarete]}</div></div>'
    )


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


def indicateur_base() -> None:
    url, cle = config_supabase()
    etat = etat_base(depot(), f"{url}|{hash(cle)}")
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


def afficher_cartes(cartes, exemplaires: dict | None = None) -> None:
    for debut in range(0, len(cartes), 3):
        colonnes = st.columns(3)
        for colonne, carte in zip(colonnes, cartes[debut:debut + 3]):
            with colonne:
                st.markdown(carte_html(carte), unsafe_allow_html=True)
                if exemplaires and exemplaires.get(carte.id, 1) > 1:
                    st.caption(f"× {exemplaires[carte.id]}")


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
    elif "code" in params and "state" in params:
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
            except spotify.ErreurSpotify as erreur:
                st.session_state["spotify_erreur"] = str(erreur)
    else:
        return
    st.query_params.clear()  # un code ne sert qu'une fois


def onglet_spotify() -> None:
    conf = config_spotify()
    if conf is None:
        st.info("Spotify n'est pas configuré : ajoutez client_id et redirect_uri dans les secrets (voir docs/SETUP.md).")
        return

    if erreur := st.session_state.pop("spotify_erreur", None):
        st.error(erreur)

    profil = st.session_state.get("spotify_profil")
    if profil is None:
        st.write("Reliez votre compte pour que le jeu suive ce que vous écoutez.")
        st.caption("Prototype : seuls les 5 testeurs déclarés dans l'app Spotify peuvent se connecter.")
        state, verificateur = demandes_spotify().creer()
        url = spotify.url_autorisation(conf["client_id"], conf["redirect_uri"], state, verificateur)
        st.link_button("Relier mon compte Spotify", url, type="primary")
        st.caption("Adresse de retour envoyée à Spotify (doit figurer à l'identique dans Redirect URIs) :")
        st.code(conf["redirect_uri"], language=None)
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
    if st.button("Délier"):
        for cle in ("spotify_jeton", "spotify_profil", "joueur_id", "booster"):
            st.session_state.pop(cle, None)
        st.rerun()


conf_spotify = config_spotify()
if conf_spotify:
    traiter_retour_spotify(conf_spotify)

def onglet_booster() -> None:
    st.title("Booster quotidien")
    joueur_id = st.session_state.get("joueur_id")

    if joueur_id is None:
        st.caption("Mode démo : reliez votre compte dans l'onglet Spotify pour garder vos cartes.")
        if st.button("Ouvrir un booster", type="primary"):
            st.session_state["booster"] = tirer_booster("quotidien", CATALOGUE, REGLAGES, random.Random())
    else:
        maintenant = datetime.now(timezone.utc)
        ignorer = mode_apercu() and st.checkbox("Outil de test : ignorer la limite d'un booster par jour")
        disponible = booster_quotidien_disponible(depot(), joueur_id, maintenant, REGLAGES)
        if disponible or ignorer:
            if st.button("Ouvrir mon booster du jour", type="primary"):
                try:
                    st.session_state["booster"] = ouvrir_booster_quotidien(
                        depot(), joueur_id, CATALOGUE, REGLAGES, random.Random(), maintenant, ignorer_limite=ignorer
                    )
                    st.rerun()  # réaffiche la page : le bouton disparaît, la collection est à jour
                except BoosterDejaOuvert:
                    st.warning("Booster déjà ouvert aujourd'hui.")
        elif "booster" not in st.session_state:
            st.info("Booster du jour déjà ouvert. Revenez demain, après minuit (heure de Paris) !")

    if booster := st.session_state.get("booster"):
        afficher_cartes(booster)


def onglet_collection() -> None:
    joueur_id = st.session_state.get("joueur_id")
    if joueur_id is None:
        st.info("Reliez votre compte dans l'onglet Spotify pour voir votre collection.")
        return
    possedees = depot().collection(joueur_id)
    ordre = REGLAGES["raretes"]["ordre"]
    cartes = sorted(
        (CARTES_PAR_ID[i] for i in possedees if i in CARTES_PAR_ID),
        key=lambda c: (-ordre.index(c.rarete), c.categorie_label, c.nom),
    )
    st.write(f"**{len(cartes)}** cartes différentes sur {len(CATALOGUE)}.")
    afficher_cartes(cartes, possedees)


indicateur_base()

tab_booster, tab_collection, tab_compte = st.tabs(["🎴 Booster", "📚 Collection", "🎧 Spotify"])

with tab_booster:
    onglet_booster()

with tab_collection:
    onglet_collection()

with tab_compte:
    onglet_spotify()
