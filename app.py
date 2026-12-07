"""Démo Musytaste : ouvrir un booster quotidien."""

import html
import random

import streamlit as st

from musytaste import spotify
from musytaste.booster import tirer_booster
from musytaste.catalogue import catalogue_demo
from musytaste.reglages import charger

st.set_page_config(page_title="Musytaste – booster", page_icon="🎴", layout="centered")

REGLAGES = charger()
CATALOGUE = catalogue_demo(REGLAGES)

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
                st.session_state["spotify_profil"] = spotify.profil(jetons["access_token"])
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
        for cle in ("spotify_jeton", "spotify_profil"):
            st.session_state.pop(cle, None)
        st.rerun()


conf_spotify = config_spotify()
if conf_spotify:
    traiter_retour_spotify(conf_spotify)

onglet_booster, onglet_compte = st.tabs(["🎴 Booster", "🎧 Spotify"])

with onglet_booster:
    st.title("Booster quotidien")
    st.caption("Démo : catalogue fictif, taux de tirage lus dans config/reglages.json.")

    if st.button("Ouvrir un booster", type="primary"):
        st.session_state["booster"] = tirer_booster("quotidien", CATALOGUE, REGLAGES, random.Random())

    booster = st.session_state.get("booster")
    if booster:
        for debut in range(0, len(booster), 3):
            colonnes = st.columns(3)
            for colonne, carte in zip(colonnes, booster[debut:debut + 3]):
                with colonne:
                    st.markdown(carte_html(carte), unsafe_allow_html=True)

with onglet_compte:
    onglet_spotify()
