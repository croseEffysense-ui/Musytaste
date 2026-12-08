"""Démo Musytaste : booster quotidien, collection et compte Spotify."""

import html
import json
import random
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import streamlit as st

from musytaste import sessions, spotify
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


def carte_html(carte, possedee: bool = True) -> str:
    """Une carte ; grisée si le joueur ne la possède pas encore."""
    couleur = COULEURS[carte.rarete]
    initiales = "".join(mot[0] for mot in carte.nom.split()[:2]).upper()
    grise = "" if possedee else "filter:grayscale(1);opacity:0.45;"
    return (
        f'<div style="border:3px solid {couleur};border-radius:14px;padding:16px 10px;'
        f'text-align:center;margin-bottom:12px;background:{couleur}1a;{grise}">'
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


def afficher_cartes(cartes, exemplaires: dict | None = None, griser_absentes: bool = False) -> None:
    for debut in range(0, len(cartes), 3):
        colonnes = st.columns(3)
        for colonne, carte in zip(colonnes, cartes[debut:debut + 3]):
            with colonne:
                possedee = not griser_absentes or carte.id in (exemplaires or {})
                st.markdown(carte_html(carte, possedee), unsafe_allow_html=True)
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
                st.session_state.pop("deconnecte", None)
            except spotify.ErreurSpotify as erreur:
                st.session_state["spotify_erreur"] = str(erreur)
    else:
        return
    st.query_params.clear()  # un code ne sert qu'une fois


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
    joueur_id = st.session_state.get("joueur_id")

    if joueur_id is None:
        st.caption("Mode démo : reliez votre compte dans l'onglet Spotify pour garder vos cartes.")
        if st.button("Ouvrir un booster", type="primary"):
            st.session_state["booster"] = tirer_booster("quotidien", CATALOGUE, REGLAGES, random.Random())
    else:
        maintenant = datetime.now(timezone.utc)
        disponible = booster_quotidien_disponible(depot(), joueur_id, maintenant, REGLAGES)
        if disponible:
            if st.button("Ouvrir mon booster du jour", type="primary"):
                try:
                    st.session_state["booster"] = ouvrir_booster_quotidien(
                        depot(), joueur_id, CATALOGUE, REGLAGES, random.Random(), maintenant
                    )
                    st.rerun()  # réaffiche la page : le bouton disparaît, la collection est à jour
                except BoosterDejaOuvert:
                    st.warning("Booster déjà ouvert aujourd'hui.")
        else:
            if "booster" not in st.session_state:
                st.info("Booster du jour déjà ouvert. Revenez demain, après minuit (heure de Paris) !")
            # Outil de debug temporaire, visible seulement dans l'aperçu (MODE_APERCU).
            if mode_apercu() and st.button("🛠️ Debug : ouvrir un autre booster"):
                st.session_state["booster"] = ouvrir_booster_quotidien(
                    depot(), joueur_id, CATALOGUE, REGLAGES, random.Random(), maintenant, ignorer_limite=True
                )
                st.rerun()

    if booster := st.session_state.get("booster"):
        afficher_cartes(booster)


def onglet_collection() -> None:
    """Tout le catalogue, par catégorie ; les cartes pas encore obtenues sont grisées."""
    joueur_id = st.session_state.get("joueur_id")
    possedees = depot().collection(joueur_id) if joueur_id else {}
    if joueur_id is None:
        st.info("Reliez votre compte dans l'onglet Spotify pour garder vos cartes. Voici toutes les cartes du jeu.")
    else:
        obtenues = sum(1 for carte_id in possedees if carte_id in CARTES_PAR_ID)
        st.write(f"**{obtenues}** cartes différentes sur {len(CATALOGUE)}.")

    ordre = REGLAGES["raretes"]["ordre"]
    colonne_affichage, colonne_rarete = st.columns(2)
    affichage = colonne_affichage.selectbox("Afficher", ["Toutes", "Possédées", "Manquantes"])
    rarete = colonne_rarete.selectbox("Rareté", ["toutes", *ordre], format_func=lambda r: LIBELLES.get(r, "Toutes"))

    for categorie, info in REGLAGES["categories"].items():
        de_la_categorie = [c for c in CATALOGUE if c.categorie == categorie]
        cartes = [
            c for c in de_la_categorie
            if rarete in ("toutes", c.rarete)
            and (affichage == "Toutes" or (c.id in possedees) == (affichage == "Possédées"))
        ]
        if not cartes:
            continue
        obtenues = sum(c.id in possedees for c in de_la_categorie)
        st.subheader(f"{info['label']} · {obtenues}/{len(de_la_categorie)}")
        cartes.sort(key=lambda c: (-ordre.index(c.rarete), c.nom))
        afficher_cartes(cartes, possedees, griser_absentes=True)


indicateur_base()

tab_booster, tab_collection, tab_compte = st.tabs(["🎴 Booster", "📚 Collection", "🎧 Spotify"])

with tab_booster:
    onglet_booster()

with tab_collection:
    onglet_collection()

with tab_compte:
    onglet_spotify()

ecrire_cookie_en_attente()
