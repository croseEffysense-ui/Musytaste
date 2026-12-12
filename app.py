"""Démo Musytaste : boosters horaires (au choix), collection et compte Spotify.

L'interface se dévoile au fil du parcours d'arrivée (`musytaste.parcours`) : chaque écran demande
seulement à `parcours.visibles` ce qu'il doit montrer.
"""

import hashlib
import json
import random
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import streamlit as st

import composant_bandeau
import composant_booster
import composant_filtres
import composant_grille
import composant_lien
import composant_session
import ecran_admin
import ecran_creations
import ecran_joueurs
from interface import (
    COULEURS,
    ICONE_VINYLE,
    LIBELLES,
    PALIERS,
    PLURIELS,
    STYLE,
    aide_paliers,
    boutons_palier,
    boutons_rarete,
    boutons_type,
    carte_annotee_html,
    carte_html,
    carte_inconnue_html,
    case_recap_html,
    carte_vinyles_html,
    chiffres_cles_html,
    comment_gagner,
    donnees_bandeau,
    echapper_markdown,
    effets_suppression,
    grille_html,
    legende_progression,
    legende_paliers,
    legende_raretes,
    ligne_filtres_html,
    montee_niveau_html,
    nombre,
    niveau_stats_html,
    paliers_html,
    profil_html,
    provenance,
    RECAP_CARTES_MAX,
    recapitulatif_html,
    tableau_rarete_type_html,
)
from musytaste import admin, collection, deblocages, demo, jeu, parcours, progression, resistance, sessions, spotify
from musytaste import booster as boosters, import_auto, montee_niveau, recapitulatif, statistiques, stats_joueur, suppression
from musytaste.chiffrement import CleInvalide, Coffre
from musytaste.admin import AccesRefuse
from musytaste.catalogue import CATEGORIES_DYNAMIQUES, cartes, cartes_liees
from musytaste.depot import DepotIndisponible, DepotMemoire, DepotSupabase, EtatBase
from musytaste.ecoutes import ecoutes_simulees, ecoutes_simulees_continues
from musytaste.jeu import (
    BoosterDejaOuvert,
    BoosterEnCours,
    BoosterOuvert,
    CatalogueTropPetit,
    CatalogueVide,
    choisir_pseudo,
    crediter_cartes_retournees,
    crediter_vinyles_apercu,
    crediter_xp_en_attente,
    donner_pseudo_par_defaut,
    fixer_vinyles_apercu,
    creation_active,
    import_spotify_du,
    importer_ecoutes,
    joueur_depuis_spotify,
    ouvrir_booster_quotidien,
    prochain_booster_quotidien,
    synchroniser_xp,
    terminer_tutoriel,
)
from musytaste.pseudo import PseudoInvalide, PseudoPris
from musytaste.suppression import CarteRetiree, CompteAdministrateur, ConfirmationIncorrecte, JoueurInconnu
from musytaste.reglages import charger as charger_defauts, effectifs

st.set_page_config(page_title="Musytaste – booster", page_icon="🎴", layout="centered")

MESSAGE_CATALOGUE_VIDE = "Le catalogue est vide : il se construit avec les écoutes des joueurs."
# Apparence de chaque booster dans le composant : titre, logo et thème (couleur de l'emballage).
PRESENTATION_BOOSTERS = {
    jeu.MON_CATALOGUE: {"titre": "Mon catalogue", "logo": "🎧", "theme": "mon_catalogue"},
    jeu.CATALOGUE_COMMUN: {"titre": "Catalogue commun", "logo": "🌍", "theme": "commun"},
    jeu.ANCIEN_QUOTIDIEN: {"titre": "Booster horaire", "logo": "🎴", "theme": "commun"},
    "demo": {"titre": "Booster démo", "logo": "🎴", "theme": "demo"},
    jeu.ECOUTE: {"titre": "Booster d'écoute", "logo": "🎵", "theme": "ecoute"},
}

# Onglets de la navigation : clé → libellé du bouton (icônes Material intégrées à Streamlit).
# L'écran « compte » n'a pas d'onglet : on l'ouvre en touchant son pseudo dans le bandeau.
ONGLETS = {
    "collection": ":material/collections_bookmark: Collection",
    "amis": ":material/group: Amis",
    "admin": ":material/admin_panel_settings: Administrateur",
}
# Réglage technique, pas une règle de jeu : un joueur supprimé ailleurs (autre onglet, administrateur)
# est déconnecté au plus tard après ce délai, quand sa session n'est plus en base.
VERIFICATION_SESSION_S = 60
# Réglage technique, pas une règle de jeu : un récapitulatif d'absence affiché dans un onglet n'est pas
# montré par un autre pendant ce délai ; jamais fermé (onglet quitté), il revient ensuite.
BAIL_RECAPITULATIF_S = 600
LECTURES: dict = {}  # vidé à chaque affichage : la page entière est réexécutée à chaque clic
FENETRE = {"ouverte": False}  # Streamlit n'ouvre qu'une fenêtre (st.dialog) par affichage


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


def admin_id() -> str:
    """Identifiant (joueurs.id) de l'administrateur des réglages, lu dans le secret ADMIN_JOUEUR_ID ; vide : personne."""
    try:
        return str(st.secrets.get("ADMIN_JOUEUR_ID", "")).strip()
    except FileNotFoundError:
        return ""


def est_admin() -> bool:
    return admin.est_admin(st.session_state.get("joueur_id"), admin_id())


def outils_de_test() -> bool:
    """Outils de test visibles : aperçu, et réservés à l'administrateur s'il est désigné."""
    return admin.outils_de_test_visibles(mode_apercu(), st.session_state.get("joueur_id"), admin_id())


def acces_administration() -> bool:
    """Onglet « Administrateur » : l'administrateur, ou, dans un aperçu sans administrateur désigné (app de
    test, poste local), tout joueur qui voit les outils de test. Réglages du jeu et « Toutes les cartes »
    y restent réservés à l'administrateur."""
    return est_admin() or outils_de_test()


def onglets_visibles(v: parcours.Visibles) -> dict[str, str]:
    """Onglets de la barre de navigation : Collection toujours ; Amis selon le niveau et le parcours ;
    Administrateur seulement pour qui y a accès."""
    return {
        cle: libelle for cle, libelle in ONGLETS.items()
        if cle == "collection" or (cle == "amis" and v.amis) or (cle == "admin" and acces_administration())
    }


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


@st.cache_data(ttl=30, show_spinner=False)
def reglages_du_jeu(_depot, cle_cache: str) -> tuple[dict, str | None]:
    """reglages.json avec les valeurs modifiées par l'administrateur, et une éventuelle alerte.
    Relu au plus toutes les 30 s ; vidé dès que l'administrateur enregistre (tous les joueurs suivent)."""
    return effectifs(_depot)


def charger_reglages() -> tuple[dict, str | None]:
    url, cle = config_supabase()
    return reglages_du_jeu(depot(), f"{url}|{hash(cle)}")


# Réglages de cet affichage : toute la page est réexécutée à chaque clic, donc à jour sans redémarrer.
REGLAGES, ALERTE_REGLAGES = charger_reglages()


@st.cache_data(ttl=60, show_spinner=False)
def etat_base(_depot, cle_cache: str) -> EtatBase:
    """Vérifié au plus une fois par minute par configuration, pour ne pas interroger la base à chaque clic."""
    return _depot.verifier()


def etat_base_actuel() -> EtatBase:
    url, cle = config_supabase()
    return etat_base(depot(), f"{url}|{hash(cle)}")


def bandeau_erreur_base() -> None:
    """Hors de l'onglet Administrateur : une base en erreur doit se voir sans aller la chercher. Ses détails
    sont dans l'onglet Administrateur, mentionné seulement à qui y a accès."""
    etat = etat_base_actuel()
    if etat.niveau == "erreur":
        details = " Détails dans l'onglet Administrateur." if st.session_state.get("joueur_id") and acces_administration() else ""
        st.error(f"🔴 {etat.titre}.{details}")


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
        diagnostic_session()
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
    """Cartes que ce joueur a été le premier à tirer, calculées une seule fois par affichage."""
    if joueur_id is None:
        return set()
    if LECTURES.get("premiers", (None,))[0] != joueur_id:
        LECTURES["premiers"] = (joueur_id, {e.carte_id for e in entites_du_catalogue() if e.premier_tirage_par == joueur_id})
    return LECTURES["premiers"][1]


def collection_du_joueur(joueur_id: str) -> tuple[dict, dict]:
    """(exemplaires, date de première obtention) de chaque carte du joueur, lus une seule fois par affichage."""
    if "collection" not in LECTURES:
        LECTURES["collection"] = depot().collection_et_obtentions(joueur_id)
    return LECTURES["collection"]


def maitrises_du_joueur(joueur_id: str | None) -> dict:
    """Maîtrise (et pré-maîtrise) des cartes du joueur, calculée une seule fois par affichage de page."""
    if joueur_id is None:
        return {}
    if "maitrises" not in LECTURES:
        try:
            LECTURES["maitrises"] = jeu.maitrises(
                depot(), joueur_id, entites_du_catalogue(), REGLAGES, collection_du_joueur(joueur_id)[1]
            )
        except Exception:  # noqa: BLE001 — base injoignable : l'indicateur d'état l'affiche déjà
            LECTURES["maitrises"] = {}
    return LECTURES["maitrises"]


def phares_du_joueur(joueur_id: str | None) -> dict:
    """Album et morceau phares de chaque artiste, calculés une seule fois par affichage, pour toute la grille."""
    if joueur_id is None:
        return {}
    if "phares" not in LECTURES:
        try:
            LECTURES["phares"] = collection.phares_des_artistes(
                entites_du_catalogue(), collection_du_joueur(joueur_id)[0], maitrises_du_joueur(joueur_id), REGLAGES
            )
        except Exception:  # noqa: BLE001 — base injoignable : l'indicateur d'état l'affiche déjà
            LECTURES["phares"] = {}
    return LECTURES["phares"]


def tuile_de_carte(carte, exemplaires: dict, nouvelle: bool = False) -> str:
    """Une carte rendue comme dans « Ma collection » : palier, jauge, phares et gommettes (« 1er » : le joueur
    a été le premier de tous à la tirer ; « New » ou « ×2 »). Grisée si le joueur ne l'a pas."""
    joueur_id = st.session_state.get("joueur_id")
    maitrises, phares = maitrises_du_joueur(joueur_id), phares_du_joueur(joueur_id)
    possedee = carte.id in exemplaires
    return carte_html(
        carte, possedee=possedee, premier=possedee and carte.id in premiers_tirages(joueur_id),
        exemplaires=exemplaires.get(carte.id, 1), maitrise=maitrises.get(carte.id),
        progression=collection.progression_maitrise(maitrises.get(carte.id)),
        phares=phares.get(carte.id) if possedee else None, reglages=REGLAGES, nouvelle=nouvelle,
    )


def afficher_cartes(
    cartes, exemplaires: dict, cle: str, classe: str = "mt-grille", inconnues: list = ()
) -> str | None:
    """Grille de cartes en HTML (st.columns les empilerait sur téléphone) ; les cartes pas encore
    obtenues sont grisées. Un toucher sur une carte rend son identifiant, pour en montrer le détail.

    `inconnues` (déjà masquées, `musytaste.collection`) suivent sous leur clé opaque : un toucher rend
    leur vrai identifiant, qui n'est jamais envoyé au navigateur."""
    touchee = composant_grille.grille_cliquable(
        [(c.id, tuile_de_carte(c, exemplaires)) for c in cartes]
        + [(i.carte.id, carte_inconnue_html(i, REGLAGES)) for i in inconnues],
        cle,
        classe,
    )
    return {i.carte.id: i.carte_id for i in inconnues}.get(touchee, touchee)


def section_maitrise(carte, maitrise) -> None:
    """Fiche d'une carte : palier et progression, ou pré-maîtrise gardée si la carte n'est pas encore obtenue."""
    st.markdown("**Maîtrise**")
    if maitrise is not None and maitrise.obtenue:
        if maitrise.seuil_suivant is None:
            st.markdown(f"{PALIERS[maitrise.palier]} · {maitrise.points} pts : palier maximum.")
        else:
            st.progress(
                min(1.0, maitrise.points / maitrise.seuil_suivant),
                text=f"{PALIERS[maitrise.palier]} · {maitrise.points} / {maitrise.seuil_suivant} pts "
                f"vers {PALIERS[maitrise.palier_suivant]}",
            )
    elif maitrise is not None and maitrise.en_attente:
        plafond = REGLAGES["maitrise"]["pre_maitrise_plafond"]
        texte = f"⏳ Vous avez déjà gagné **{maitrise.en_attente} pts** en écoutant. "
        texte += f"Quand vous l'obtiendrez, la carte démarrera avec {maitrise.points} pts"
        texte += f" ({PALIERS[plafond]} au maximum)." if maitrise.points < maitrise.en_attente else "."
        st.markdown(texte)
    else:
        st.markdown("Pas encore de points.")
    st.caption(comment_gagner(carte.categorie, REGLAGES))


def fiche_inconnue(carte, maitrise) -> None:
    """Fiche d'une carte que le joueur n'a pas : rareté, type et pré-maîtrise, mais ni nom, ni liens,
    ni provenance."""
    inconnue = collection.masquer_cartes([carte], {carte.id: maitrise} if maitrise else {}, REGLAGES, "fiche-")[0]
    st.markdown(f'<div class="mt-grille mt-seule">{carte_inconnue_html(inconnue, REGLAGES)}</div>', unsafe_allow_html=True)
    st.caption(f"{carte.categorie_label} · {LIBELLES[carte.rarete]}")
    st.markdown("Pas encore dans votre collection : obtenez-la dans un booster pour la découvrir.")
    section_maitrise(carte, maitrise)


def nom_du_joueur(joueur_id: str) -> str | None:
    try:
        return depot().nom_joueur(joueur_id)
    except Exception:  # noqa: BLE001 — base injoignable : on affiche « un joueur sans nom »
        return None


def ouvrir_fiche(carte_id: str, exemplaires: dict) -> None:
    st.session_state["fiches"] = [carte_id]  # pile : la dernière est affichée, les autres servent au retour
    detail_carte(exemplaires)


@st.dialog("Détail de la carte")
def detail_carte(exemplaires: dict) -> None:
    """Fiche d'une carte : liens, exemplaires possédés, création, premier tirage et cartes liées.

    Une fenêtre de dialogue est un fragment : toucher une carte liée réaffiche seulement la fenêtre
    (st.rerun(scope="fragment")), avec la fiche de cette carte par-dessus la précédente.
    """
    FENETRE["ouverte"] = True
    pile = st.session_state.get("fiches", [])
    par_id = {c.id: c for c in catalogue()}
    carte = par_id.get(pile[-1]) if pile else None
    if carte is None:
        st.info("Cette carte n'est plus dans le catalogue.")
        return
    joueur_id = st.session_state.get("joueur_id")
    if len(pile) > 1:
        precedente = par_id[pile[-2]].nom if pile[-2] in par_id else "Retour"
        if joueur_id and pile[-2] not in exemplaires:
            precedente = collection.MASQUE
        if st.button(f"← {precedente}", type="tertiary"):
            pile.pop()
            st.rerun(scope="fragment")
    maitrises = maitrises_du_joueur(joueur_id)
    if joueur_id and carte.id not in exemplaires:
        fiche_inconnue(carte, maitrises.get(carte.id))
        return
    st.markdown(
        grille_html([carte], exemplaires, griser_absentes=True, maitrises=maitrises, phares=phares_du_joueur(joueur_id),
                    reglages=REGLAGES).replace("mt-grille", "mt-grille mt-seule"),
        unsafe_allow_html=True,
    )
    entites = {e.carte_id: e for e in entites_du_catalogue()}
    noms = {e.id: e.nom for e in entites.values()}
    entite = entites.get(carte.id)
    st.caption(f"{carte.categorie_label} · {LIBELLES[carte.rarete]}")
    if entite and entite.album_id:
        st.markdown(f"**Album** : {echapper_markdown(noms.get(entite.album_id, '?'))}")
    if entite and entite.artistes:
        libelle = "Artiste" if len(entite.artistes) == 1 else "Artistes"
        st.markdown(f"**{libelle}** : " + ", ".join(echapper_markdown(noms.get(a, "?")) for a in entite.artistes))
    if joueur_id:
        n = exemplaires.get(carte.id, 0)
        st.markdown(f"**Dans votre collection** : × {n}" if n else "Pas encore dans votre collection.")
        section_maitrise(carte, maitrises_du_joueur(joueur_id).get(carte.id))
    if entite is None:
        return
    creation, tirage = provenance(
        entite, st.session_state.get("joueur_id"), nom_du_joueur, REGLAGES["temps"]["fuseau_horaire"]
    )
    st.markdown(f"**Entrée dans le catalogue**  \n{creation}")  # deux espaces + \n : retour à la ligne Markdown
    st.markdown(f"**Premier tirage**  \n{tirage}")

    liees = [par_id[c] for c in cartes_liees(carte.id, list(entites.values())) if c in par_id]
    if liees:
        st.markdown("**Cartes liées**")
        masquees = []
        if joueur_id:  # cartes liées que le joueur n'a pas : masquées, pour ne pas dévoiler leur nom
            liees, masquees = collection.liees_pour_joueur(liees, exemplaires, maitrises, REGLAGES, "liee-")
        if touchee := afficher_cartes(liees, exemplaires, "grille_liees", "mt-grille mt-liees", masquees):
            pile.append(touchee)
            st.rerun(scope="fragment")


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


SECRET_CLE_CHIFFREMENT = "SPOTIFY_CLE_CHIFFREMENT"


@st.cache_resource(show_spinner=False)
def coffre_pour(cle: str) -> Coffre | None:
    try:
        return Coffre(cle) if cle else None
    except CleInvalide:
        return None


def coffre_spotify() -> Coffre | None:
    """Chiffre le jeton de renouvellement gardé en base ; None si le secret est absent ou invalide
    (l'accès Spotify n'est alors pas gardé, et l'onglet Administrateur le signale)."""
    try:
        cle = str(st.secrets.get(SECRET_CLE_CHIFFREMENT, "")).strip()
    except FileNotFoundError:
        cle = ""
    return coffre_pour(cle)


@st.cache_resource(show_spinner=False)
def cache_acces() -> import_auto.CacheAcces:
    """Jetons d'accès Spotify (1 h) en mémoire du serveur, partagés par les onglets ; jamais envoyés au navigateur."""
    return import_auto.CacheAcces()


def contexte_spotify(conf: dict) -> import_auto.Contexte:
    return import_auto.Contexte(conf["client_id"], coffre_spotify(), cache_acces())


def traiter_retour_spotify(conf: dict) -> None:
    """Au retour de Spotify, l'adresse contient ?code=...&state=... (ou ?error=...). La connexion se fait
    dans le même onglet : le joueur revient sur l'écran qu'il avait quitté."""
    params = st.query_params
    if "error" in params:
        st.session_state["spotify_erreur"] = "Connexion Spotify annulée."
        st.session_state["ecran"] = "compte"
        st.session_state["plateforme_a_montrer"] = True
    elif "code" in params and "state" in params:
        st.session_state["ecran"] = "compte"  # sans écran d'origine, le résultat s'affiche dans l'écran Compte
        st.session_state["plateforme_a_montrer"] = True  # section « Plateforme » ouverte pour ce résultat
        demande = demandes_spotify().consommer_avec_retour(params["state"])
        if demande is None:
            st.session_state["spotify_erreur"] = "Demande de connexion expirée : recommencez."
        else:
            verificateur, retour = demande
            try:
                jetons = spotify.echanger_code(conf["client_id"], conf["redirect_uri"], params["code"], verificateur)
                profil = spotify.profil(jetons["access_token"])
                # La connexion Spotify retrouve le compte joueur (un compte Spotify = un joueur), ou le crée
                # à la première connexion. Seuls les comptes invités chez Spotify arrivent jusqu'ici.
                joueur_id = joueur_depuis_spotify(depot(), profil["id"], profil.get("display_name"))
                connecter(joueur_id)
                # Gardé en base, chiffré : les écoutes seront importées à chaque visite, sans reconnecter Spotify.
                import_auto.garder_liaison(depot(), joueur_id, jetons, contexte_spotify(conf))
                importer_depuis_spotify(jetons["access_token"], joueur_id)
                st.session_state.pop("import_etat", None)
                if retour and retour != "compte":  # retour là où le joueur était
                    st.session_state["ecran"] = retour
                    st.session_state.pop("plateforme_a_montrer", None)
            except spotify.CompteNonAutorise as refus:
                st.session_state["spotify_erreur"] = str(refus)
                st.session_state["spotify_changer_de_compte"] = True  # proposer de relier un autre compte
            except spotify.ErreurSpotify as erreur:
                st.session_state["spotify_erreur"] = str(erreur)
    else:
        return
    st.query_params.clear()  # un code ne sert qu'une fois


def suite_import(resultat) -> str:
    """Cartes obtenues à leur création et écoutes laissées pour demain (statistiques du joueur, section 6.6)."""
    texte = ""
    if resultat.cartes_obtenues:
        texte += f" 🎉 {len(resultat.cartes_obtenues)} carte(s) obtenue(s) à leur création."
    if resultat.ecoutes_au_dela_du_plafond:
        texte += (f" {resultat.ecoutes_au_dela_du_plafond} écoute(s) de plus créeraient trop de cartes pour "
                  "aujourd'hui : elles seront reprises demain si Spotify les renvoie encore.")
    if resultat.boosters_ecoute_gagnes:
        texte += f" 🎵 {resultat.boosters_ecoute_gagnes} booster(s) d'écoute gagné(s)."
    return texte


def message_import(resultat, prefixe: str) -> str:
    return (
        f"{prefixe} : {resultat.ecoutes_ajoutees} nouvelles écoutes dans votre historique, "
        f"{resultat.elements_crees} éléments ajoutés au catalogue." + suite_import(resultat)
    )


def importer_depuis_spotify(jeton: str, joueur_id: str) -> None:
    """Les écoutes récentes enrichissent le catalogue commun et l'historique du joueur (maîtrise).
    À la connexion Spotify seulement (jeton d'accès tout neuf) ; ensuite, `import_automatique`."""
    maintenant = datetime.now(timezone.utc)
    try:
        if not depot().import_auto(joueur_id):
            return  # le joueur a suspendu l'import : relier son compte ne le relance pas
        ecoutes = spotify.ecoutes_au_format_commun(jeton, REGLAGES)
        resultat = importer_ecoutes(depot(), joueur_id, ecoutes, REGLAGES, maintenant)
        depot().noter_import_spotify(joueur_id, maintenant)
        apres_import_en_visite(joueur_id, maintenant)
        if resultat.ecoutes_ajoutees or resultat.cartes_obtenues:
            demander_synchro_xp()  # paliers de maîtrise, XP des cartes obtenues à leur création
        if resultat.ecoutes_ajoutees or resultat.elements_crees or resultat.ecoutes_au_dela_du_plafond:
            st.session_state["import_message"] = message_import(resultat, "Écoutes Spotify importées")
    except Exception as erreur:  # noqa: BLE001 — l'import ne doit pas empêcher de jouer
        st.session_state["import_erreur"] = f"Import de vos écoutes impossible : {erreur}"


def import_automatique(conf: dict) -> None:
    """À chaque ouverture de l'app, sur toutes les pages, APRÈS l'affichage (il ne le retarde pas) :
    réimporte les écoutes Spotify du joueur connecté avec l'accès gardé en base, au plus toutes les
    `import_intervalle_minutes`, sauf s'il a suspendu l'import. Le résultat est montré discrètement
    (toast) ; une erreur reste dans la section « Plateforme », sans gêner les autres pages."""
    joueur_id = st.session_state.get("joueur_id")
    maintenant = datetime.now(timezone.utc)
    # La base n'est interrogée qu'une fois par intervalle et par onglet, pas à chaque clic.
    if joueur_id is None or not import_spotify_du(st.session_state.get("import_verifie_le"), maintenant, REGLAGES):
        return
    st.session_state["import_verifie_le"] = maintenant
    etat = import_auto.importer_si_du(depot(), joueur_id, REGLAGES, maintenant, contexte_spotify(conf))
    st.session_state["import_etat"] = etat
    if etat.etat != import_auto.IMPORTE:
        return
    resultat = etat.resultat
    if resultat.ecoutes_ajoutees or resultat.elements_crees:
        apres_import_en_visite(joueur_id, maintenant)
        st.session_state["import_toast"] = (
            f"{resultat.ecoutes_ajoutees} nouvelle(s) écoute(s) importée(s)"
            + (f", {resultat.elements_crees} carte(s) créée(s)" if resultat.elements_crees else "")
            + (f", {len(resultat.cartes_obtenues)} obtenue(s) 🎉" if resultat.cartes_obtenues else "")
        )
        if resultat.ecoutes_ajoutees or resultat.cartes_obtenues:
            demander_synchro_xp()  # paliers de maîtrise, XP des cartes obtenues à leur création
        st.rerun()  # bandeau et collection à jour ; pas de nouvel import avant l'intervalle


def annoncer_import() -> None:
    """Toast discret après un import automatique (affiché au début de l'affichage suivant)."""
    if message := st.session_state.pop("import_toast", None):
        st.toast(message, icon=":material/headphones:")


def joueur_fictif(etape: str) -> str:
    """Aperçu : crée un joueur fictif (sans Spotify), le connecte et le place à `etape`."""
    joueur_id = depot().joueur_par_spotify(f"apercu:{uuid.uuid4()}", "Joueur fictif")
    depot().fixer_etape_parcours(joueur_id, etape)
    connecter(joueur_id)
    return joueur_id


def connecter(joueur_id: str) -> None:
    """Ce joueur devient celui de l'onglet. Un autre joueur que le précédent reçoit sa propre session
    (ouverte par `maintenir_session`) : celle du précédent le ferait déconnecter à sa vérification."""
    if st.session_state.get("joueur_id") != joueur_id:
        st.session_state.pop("session_jeton", None)
        st.session_state.pop("import_verifie_le", None)  # l'import du nouveau joueur n'attend pas l'intervalle
        st.session_state.pop("import_etat", None)
    st.session_state["joueur_id"] = joueur_id
    st.session_state.pop("deconnecte", None)


def simuler_ecoutes(joueur_id: str, pendant_la_visite: bool = True) -> None:
    """Écoutes fictives importées maintenant. `pendant_la_visite` faux : comme si elles avaient été importées
    pendant une absence (outil « Simuler une absence ») : elles iront dans le récapitulatif."""
    maintenant = datetime.now(timezone.utc)
    ecoutes = ecoutes_simulees(REGLAGES, random.Random(), maintenant)
    resultat = importer_ecoutes(depot(), joueur_id, ecoutes, REGLAGES, maintenant)
    if pendant_la_visite:
        st.session_state["import_message"] = message_import(resultat, f"{len(ecoutes)} écoutes fictives simulées")
        apres_import_en_visite(joueur_id, maintenant)
    demander_synchro_xp()


def simuler_minutes_d_ecoute(joueur_id: str, minutes: int) -> None:
    """Outil d'aperçu : `minutes` d'écoutes fictives valides, à la suite, finissant maintenant, importées comme
    une visite (booster d'écoute : une tranche de `recharge.ecoute` minutes donne un booster)."""
    maintenant = datetime.now(timezone.utc)
    connus = {e.id for e in depot().entites_catalogue() if e.categorie == "morceau"}
    ecoutes = ecoutes_simulees_continues(REGLAGES, random.Random(), maintenant, minutes, depot().historique(joueur_id), connus)
    resultat = importer_ecoutes(depot(), joueur_id, ecoutes, REGLAGES, maintenant)
    st.session_state["import_message"] = message_import(resultat, f"{minutes} min d'écoute fictive simulées")
    apres_import_en_visite(joueur_id, maintenant)
    demander_synchro_xp()


def simuler_une_absence(joueur_id: str) -> None:
    """Outil d'aperçu : des écoutes fictives arrivent « pendant l'absence », puis le joueur « revient » : le
    récapitulatif est recalculé comme à une nouvelle visite."""
    simuler_ecoutes(joueur_id, pendant_la_visite=False)
    fermer_recapitulatif()
    st.session_state.pop("recap_evalue", None)


def outils_apercu() -> None:
    """Outils de test (aperçu seulement) : écoutes fictives à la place de Spotify, parcours, XP et niveau."""
    with st.expander("🛠️ Outils de test"):
        st.caption("Écoutes fictives : noms inventés, aucune donnée réelle.")
        if st.button("🛠️ Simuler des écoutes fictives"):
            # Sans joueur connecté : un joueur fictif qui a déjà fini le parcours d'arrivée.
            simuler_ecoutes(st.session_state.get("joueur_id") or joueur_fictif(parcours.TERMINE))
            st.rerun()
        if st.button("🛠️ Nouveau joueur fictif, au début du parcours"):
            # Comme un compte tout juste validé : arrive sur l'écran Compte, avec des écoutes fictives.
            simuler_ecoutes(joueur_fictif(parcours.COMPTE_VALIDE))
            st.session_state["ecran"] = "compte"
            st.rerun()
        if joueur_id := st.session_state.get("joueur_id"):
            st.caption("Retour après une absence : des écoutes fictives arrivent, puis le récapitulatif s'ouvre "
                       "comme à une nouvelle visite.")
            if st.button("🛠️ Simuler une absence"):
                simuler_une_absence(joueur_id)
                st.rerun()
            outils_ecoute(joueur_id)
            outils_parcours(joueur_id)
            outils_xp(joueur_id)
            outils_vinyles(joueur_id)


def outils_ecoute(joueur_id: str) -> None:
    """Booster d'écoute : des minutes d'écoute fictive, valides et à la suite (120 par défaut au niveau 1)."""
    par_booster = stats_joueur.stat_joueur("recharge.ecoute", niveau_affiche(joueur_id) or 1, REGLAGES)
    st.caption(f"Booster d'écoute : un booster toutes les {par_booster} min d'écoute valide.")
    minutes = st.number_input("Minutes d'écoute à simuler", min_value=1, value=par_booster, step=10,
                              key="apercu_minutes_ecoute")
    if st.button("🛠️ Simuler des minutes d'écoute"):
        simuler_minutes_d_ecoute(joueur_id, int(minutes))
        st.rerun()


NOMS_ETAPES = {
    parcours.COMPTE_VALIDE: "2 · compte validé (« À obtenir » seul)",
    parcours.CARTE_EXPLIQUEE: "3 · carte expliquée (booster débloqué)",
    parcours.TERMINE: "4 · parcours terminé",
}


def outils_parcours(joueur_id: str) -> None:
    """Aperçu : placer le joueur à une étape du parcours d'arrivée, ou l'y remettre au début."""
    actuelle = etape_du_joueur(joueur_id)
    st.caption(f"Parcours d'arrivée : étape {NOMS_ETAPES.get(actuelle, actuelle)}.")
    with st.container(horizontal=True, vertical_alignment="bottom"):
        choisie = st.selectbox(
            "Étape du parcours", list(NOMS_ETAPES), index=list(NOMS_ETAPES).index(actuelle),
            format_func=NOMS_ETAPES.get, key=f"apercu_etape_{actuelle}",
        )
        if st.button("🛠️ Placer à cette étape"):
            jeu.placer_dans_le_parcours(depot(), joueur_id, choisie, REGLAGES, datetime.now(timezone.utc))
            st.rerun()
    if st.button("🛠️ Réinitialiser le parcours"):
        # L'XP de tutoriel, déjà reçue, n'est pas redonnée : pour la revoir, prendre un nouveau joueur fictif.
        jeu.placer_dans_le_parcours(depot(), joueur_id, parcours.COMPTE_VALIDE, REGLAGES, datetime.now(timezone.utc))
        st.session_state["ecran"] = "compte"
        st.rerun()


def outils_xp(joueur_id: str) -> None:
    """Aperçu : ajouter de l'XP ou fixer le niveau. Chaque changement passe par le journal d'XP."""
    etat = etat_du_joueur(joueur_id)
    if etat is None:
        return
    maintenant = datetime.now(timezone.utc)
    st.caption(f"XP : {nombre(etat.xp_totale)} · niveau {etat.niveau}.")
    with st.container(horizontal=True, vertical_alignment="bottom"):
        # Par défaut, juste ce qu'il faut pour monter d'un niveau.
        # La clé change avec l'XP : le champ repart de la valeur par défaut après chaque gain.
        montant = st.number_input(
            "XP à ajouter", min_value=1, value=max(1, etat.xp_manquante), key=f"apercu_xp_{etat.xp_totale}"
        )
        if st.button("🛠️ Ajouter l'XP"):
            depot().gagner_xp(joueur_id, [progression.gain_apercu(int(montant))], maintenant)
            st.rerun()
    with st.container(horizontal=True, vertical_alignment="bottom"):
        niveau = st.number_input(
            "Niveau", min_value=1, max_value=progression.niveau_max(REGLAGES), value=etat.niveau,
            key=f"apercu_niveau_{etat.xp_totale}",
        )
        if st.button("🛠️ Fixer le niveau"):
            ecart = progression.xp_pour_fixer_niveau(int(niveau), etat.xp_totale, REGLAGES)
            if ecart:
                depot().gagner_xp(joueur_id, [progression.gain_apercu(ecart)], maintenant)
            st.rerun()


def outils_vinyles(joueur_id: str) -> None:
    """Aperçu : créditer des Vinyles ou fixer le solde. Chaque changement passe par le journal des mouvements."""
    fiche = fiche_joueur(joueur_id)
    if fiche is None:
        return
    solde = fiche[2]
    maintenant = datetime.now(timezone.utc)
    st.caption(f"Vinyles : {nombre(solde)}.")
    with st.container(horizontal=True, vertical_alignment="bottom"):
        montant = st.number_input("Vinyles à créditer", min_value=1, value=100, key=f"apercu_vinyles_{solde}")
        if st.button("🛠️ Créditer les Vinyles"):
            crediter_vinyles_apercu(depot(), joueur_id, int(montant), maintenant)
            st.rerun()
    with st.container(horizontal=True, vertical_alignment="bottom"):
        cible = st.number_input("Solde de Vinyles", min_value=0, value=solde, key=f"apercu_solde_{solde}")
        if st.button("🛠️ Fixer le solde"):
            fixer_vinyles_apercu(depot(), joueur_id, int(cible), maintenant)
            st.rerun()


# --- XP, niveau et pseudo ---


def fiche_joueur(joueur_id: str) -> tuple[str | None, int, int] | None:
    """(pseudo, XP totale, solde de Vinyles), lus une fois par affichage ; None si la base est injoignable."""
    if "fiche" not in LECTURES:
        try:
            LECTURES["fiche"] = depot().fiche_joueur(joueur_id)
        except Exception:  # noqa: BLE001 — base injoignable : l'indicateur d'état l'affiche déjà
            LECTURES["fiche"] = None
    return LECTURES["fiche"]


def etat_du_joueur(joueur_id: str) -> progression.EtatNiveau | None:
    fiche = fiche_joueur(joueur_id)
    return progression.etat_niveau(fiche[1], REGLAGES) if fiche else None


def niveau_affiche(joueur_id: str | None) -> int | None:
    """Niveau du joueur pour l'affichage (nombre de cartes d'un paquet…) ; None pour le visiteur.
    Base injoignable : niveau 1 (la logique de jeu relit le vrai niveau à l'ouverture)."""
    if joueur_id is None:
        return None
    etat = etat_du_joueur(joueur_id)
    return etat.niveau if etat else 1


# --- Parcours d'arrivée ---


def etape_du_joueur(joueur_id: str) -> str:
    """Étape enregistrée, lue une fois par affichage. Base injoignable : rien n'est caché (étape finale)."""
    if "etape" not in LECTURES:
        try:
            LECTURES["etape"] = depot().etape_parcours(joueur_id)
        except Exception:  # noqa: BLE001 — base injoignable : l'indicateur d'état l'affiche déjà
            LECTURES["etape"] = parcours.TERMINE
    return LECTURES["etape"]


def ce_qui_est_visible() -> parcours.Visibles:
    """Ce que l'interface montre, d'après l'étape du joueur (visiteur sans compte : étape 0) et son niveau."""
    joueur_id = st.session_state.get("joueur_id")
    if joueur_id is None:
        return parcours.visibles(parcours.VISITEUR, 1, REGLAGES)
    etat = etat_du_joueur(joueur_id)
    return parcours.visibles(etape_du_joueur(joueur_id), etat.niveau if etat else 1, REGLAGES)


def pseudo_par_defaut() -> None:
    """Une fois par session : un joueur sans pseudo reçoit son nom sur la plateforme liée (modifiable ensuite)."""
    joueur_id = st.session_state.get("joueur_id")
    if joueur_id is None or st.session_state.get("pseudo_verifie_pour") == joueur_id:
        return
    try:
        donner_pseudo_par_defaut(depot(), joueur_id, nom_du_joueur(joueur_id), REGLAGES)
        st.session_state["pseudo_verifie_pour"] = joueur_id
    except Exception:  # noqa: BLE001 — base injoignable, ou pseudo pris à l'instant : on réessaiera
        pass


def demander_synchro_xp() -> None:
    """La collection ou la maîtrise a pu changer : l'XP et le nombre de cartes seront recalculés avant
    d'afficher le bandeau."""
    st.session_state.pop("xp_synchronisee_pour", None)
    st.session_state.pop("cartes_comptees", None)


def crediter_xp_restante() -> None:
    """XP des cartes jamais retournées (page rechargée, app fermée, booster remplacé…) : donnée ici, au
    chargement suivant. Le booster encore affiché est épargné : le joueur peut toujours retourner ses cartes.
    Vérifié une fois par session et par booster affiché, pas à chaque clic."""
    joueur_id = st.session_state.get("joueur_id")
    affiche = getattr(st.session_state.get("booster"), "booster_id", None)
    if joueur_id is None or st.session_state.get("attente_verifiee") == (joueur_id, affiche):
        return
    try:
        if credite := crediter_xp_en_attente(depot(), joueur_id, datetime.now(timezone.utc), sauf_booster=affiche):
            st.session_state["xp_rattrapee"] = st.session_state.get("xp_rattrapee", 0) + credite
        st.session_state["attente_verifiee"] = (joueur_id, affiche)
    except Exception:  # noqa: BLE001 — base injoignable : on réessaiera au prochain affichage
        pass


def synchro_xp() -> None:
    """Donne l'XP manquante (cartes, paliers) une fois par session, puis après chaque booster ou import."""
    joueur_id = st.session_state.get("joueur_id")
    if joueur_id is None or st.session_state.get("xp_synchronisee_pour") == joueur_id:
        return
    try:
        jeu.rattraper_xp_tutoriel(depot(), joueur_id, REGLAGES, datetime.now(timezone.utc))
        synchroniser_xp(
            depot(), joueur_id, entites_du_catalogue(), REGLAGES, datetime.now(timezone.utc),
            maitrises_du_joueur(joueur_id),
        )
        st.session_state["xp_synchronisee_pour"] = joueur_id
    except Exception:  # noqa: BLE001 — base injoignable : on réessaiera au prochain affichage
        pass


def aller_au_compte() -> None:
    st.session_state["ecran"] = "compte"


def nombre_de_cartes(joueur_id: str) -> int:
    """Cartes différentes du joueur (les exemplaires en stock ne comptent pas), sans les cartes nouvelles
    du booster affiché pas encore retournées : le compteur du bandeau monte quand on les retourne.
    La collection n'est relue qu'après un booster ou un import (`demander_synchro_xp`)."""
    compte = st.session_state.get("cartes_comptees")
    if compte is None or compte[0] != joueur_id:
        compte = (joueur_id, len(collection_du_joueur(joueur_id)[0]))
        st.session_state["cartes_comptees"] = compte
    booster = st.session_state.get("booster")
    if not isinstance(booster, BoosterOuvert):
        return compte[1]
    retournees = st.session_state.get("retournees", {}).get(booster.booster_id, set())
    cachees = {booster[p].id for p in booster.positions_nouvelles - set(retournees)}
    return max(0, compte[1] - len(cachees))


NOMS_FONCTIONNALITES = admin.charger_presentation()["noms"]  # intitulés, partagés avec « Réglages du jeu »
PRESENTATION_STATS = admin.charger_presentation()["statistiques"]  # groupes, libellés et unités (onglet Niveau)


def bandeau_joueur() -> None:
    """Pseudo, niveau, cartes, Vinyles et barre d'XP, en haut de tous les écrans. Le pseudo ouvre l'écran Compte.
    Toute XP gagnée depuis le dernier affichage est animée (« +N XP ») ; celle des cartes du booster l'est
    directement par le navigateur, au retournement."""
    joueur_id = st.session_state.get("joueur_id")
    fiche = fiche_joueur(joueur_id) if joueur_id else None
    if fiche is None:
        donnees = donnees_bandeau(None, None, 0, 0, 0, REGLAGES)
        if joueur_id:  # base injoignable : le compte reste accessible, sans niveau ni compteurs
            donnees.update(libelle="Mon compte", message="")
        composant_bandeau.afficher(donnees, aller_au_compte)
        return
    pseudo, xp, vinyles = fiche
    vu = st.session_state.get("xp_affichee")
    xp_avant = vu[1] if vu is not None and vu[0] == joueur_id else None
    if (rattrapee := st.session_state.pop("xp_rattrapee", 0)) and xp_avant is None:
        xp_avant = xp - rattrapee  # XP des cartes jamais retournées, donnée au chargement : on l'anime aussi
    st.session_state["xp_affichee"] = (joueur_id, xp)
    vus = st.session_state.get("vinyles_vus")
    gagnes = vus is not None and vus[0] == joueur_id and vus[1] < vinyles
    st.session_state["vinyles_vus"] = (joueur_id, vinyles)
    try:
        cartes_du_joueur = nombre_de_cartes(joueur_id)
    except Exception:  # noqa: BLE001 — base injoignable : l'indicateur d'état l'affiche déjà
        cartes_du_joueur = 0
    composant_bandeau.afficher(
        donnees_bandeau(joueur_id, pseudo, xp, vinyles, cartes_du_joueur, REGLAGES, xp_avant, gagnes), aller_au_compte
    )


def nombre_de_faces(booster: BoosterOuvert) -> int:
    """Cartes à retourner du booster : ses cartes, plus la carte des Vinyles d'un joueur connecté."""
    return len(booster) + (getattr(booster, "vinyles", None) is not None)


def booster_en_cours(ecran: str) -> bool:
    """Un booster affiché dont des cartes sont encore face cachée : la fenêtre « Gain de niveau » attend."""
    booster = st.session_state.get("booster")
    if ecran != "collection" or not isinstance(booster, BoosterOuvert) or booster.booster_id is None:
        return False
    retournees = st.session_state.get("retournees", {}).get(booster.booster_id, set())
    return not montee_niveau.booster_termine(nombre_de_faces(booster), retournees)


def niveau_deja_annonce(joueur_id: str, defaut: int | None = None) -> int | None:
    """Dernier niveau annoncé, tel que lu ou noté pendant cette session (`defaut` s'il ne l'a pas encore été)."""
    garde = st.session_state.get("niveau_annonce")
    return garde[1] if garde is not None and garde[0] == joueur_id and garde[1] is not None else defaut


def noter_niveau_annonce(joueur_id: str, niveau: int) -> None:
    depot().noter_niveau_annonce(joueur_id, niveau)
    st.session_state["niveau_annonce"] = (joueur_id, niveau)


def annoncer_montee_de_niveau(ecran: str) -> None:
    """Ouvre la fenêtre « Gain de niveau » si le niveau a monté depuis la dernière annonce, sauf pendant
    un booster (elle attend sa dernière carte) ou si une autre fenêtre est déjà ouverte. La base n'est
    relue que si le niveau dépasse le dernier niveau annoncé connu de cette session (autre onglet…)."""
    joueur_id = st.session_state.get("joueur_id")
    etat = etat_du_joueur(joueur_id) if joueur_id else None
    if etat is None or FENETRE["ouverte"] or etat.niveau == niveau_deja_annonce(joueur_id):
        return
    if "recap" in st.session_state:  # le récapitulatif d'absence passe avant
        return
    try:
        deja = depot().niveau_annonce(joueur_id)
        st.session_state["niveau_annonce"] = (joueur_id, deja)
        if (a_noter := montee_niveau.niveau_a_noter_sans_annonce(etat.niveau, deja)) is not None:
            noter_niveau_annonce(joueur_id, a_noter)
            return
    except Exception:  # noqa: BLE001 — base injoignable (ou migration pas encore faite) : rien n'est annoncé
        return
    if passage := montee_niveau.annonce_en_attente(etat.niveau, deja, booster_en_cours(ecran)):
        st.session_state["montee_a_noter"] = (joueur_id, passage[1])
        fenetre_montee_niveau(*passage)


def fermer_montee_niveau() -> None:
    """Fenêtre fermée (bouton, croix ou toucher à côté) : le niveau est noté comme annoncé. Base
    injoignable : rien n'est noté, la fenêtre reviendra."""
    if a_noter := st.session_state.pop("montee_a_noter", None):
        try:
            noter_niveau_annonce(*a_noter)
        except Exception:  # noqa: BLE001
            pass


@st.dialog("Gain de niveau", on_dismiss=fermer_montee_niveau)
def fenetre_montee_niveau(avant: int, apres: int) -> None:
    """Passage de niveau, fonctionnalités débloquées et statistiques qui changent (`montee_niveau.annonce`)."""
    FENETRE["ouverte"] = True
    annonce = montee_niveau.annonce(avant, apres, REGLAGES, PRESENTATION_STATS)
    st.html(montee_niveau_html(annonce, NOMS_FONCTIONNALITES, PRESENTATION_STATS["libelles"]))
    if st.button("Fermer", type="primary", width="stretch", key="montee_fermer"):
        fermer_montee_niveau()
        st.rerun()


MESSAGES_IMPORT = {
    import_auto.SUSPENDU: "⏸ Import de vos écoutes suspendu : vos écoutes récentes ne sont pas comptées. "
                          "Vous pouvez le reprendre dans l'écran Compte.",
    import_auto.A_RELIER: "🔗 Spotify n'est plus relié : vos écoutes récentes ne sont pas importées. "
                          "Reliez votre compte dans l'écran Compte.",
}
MESSAGE_IMPORT_IMPOSSIBLE = ("⚠️ Import de vos écoutes impossible pour l'instant : il sera retenté à votre "
                             "prochaine visite. Les chiffres ci-dessous ne comptent pas vos écoutes les plus récentes.")


def probleme_import() -> str | None:
    """Message du récapitulatif quand l'import de cette visite n'a pas eu lieu (suspendu, à relier, panne)."""
    etat = st.session_state.get("import_etat")
    if etat is None or etat.etat in (import_auto.IMPORTE, import_auto.A_JOUR):
        return None
    return MESSAGES_IMPORT.get(etat.etat, MESSAGE_IMPORT_IMPOSSIBLE)


def apres_import_en_visite(joueur_id: str, moment: datetime) -> None:
    """Import fait pendant la visite, une fois le récapitulatif passé : déjà annoncé (message bref), il
    n'ira pas dans le récapitulatif suivant."""
    if st.session_state.get("recap_evalue") == joueur_id:
        try:
            depot().avancer_recapitulatif(joueur_id, moment)
        except Exception:  # noqa: BLE001 — base injoignable : ces écoutes iront dans le prochain récapitulatif
            pass


def calculer_recapitulatif(joueur_id: str, debut: datetime, borne: datetime) -> recapitulatif.Recapitulatif:
    """Un nombre fixe de lectures, quel que soit le nombre de cartes (catalogue et historique en cache)."""
    return recapitulatif.calculer(
        recapitulatif.Periode(debut, borne), joueur_id, depot().historique(joueur_id), entites_du_catalogue(),
        collection_du_joueur(joueur_id)[1], depot().journal_xp(joueur_id), REGLAGES,
        jeu.boosters_en_attente(depot(), joueur_id, borne, REGLAGES, debut), probleme_import(),
    )


def retour_dans_l_onglet() -> None:
    """Onglet resté ouvert dans le navigateur (téléphone) : la première action après au moins
    `recapitulatif_absence_minutes` sans rien faire compte comme une nouvelle visite. L'import est refait tout
    de suite, puis le récapitulatif est réévalué, comme à une ouverture de l'app."""
    maintenant = datetime.now(timezone.utc)
    derniere = st.session_state.get("derniere_action")
    st.session_state["derniere_action"] = maintenant
    absence = timedelta(minutes=REGLAGES["catalogue"]["recapitulatif_absence_minutes"])
    if derniere is not None and maintenant - derniere >= absence and "recap" not in st.session_state:
        for cle in ("recap_evalue", "import_verifie_le", "import_etat"):
            st.session_state.pop(cle, None)


def annoncer_recapitulatif(conf: dict | None) -> None:
    """Une fois par visite (session), après l'import automatique : réserve le récapitulatif d'absence en base
    (un seul onglet l'affiche), le calcule et l'ouvre s'il y a quelque chose à dire ; sinon le clôt aussitôt.
    Jamais pendant le parcours d'arrivée. Tant qu'il n'est pas fermé, il est rouvert à chaque affichage."""
    joueur_id = st.session_state.get("joueur_id")
    if joueur_id is None or FENETRE["ouverte"]:
        return
    garde = st.session_state.get("recap")
    if garde is not None:
        if garde[0] == joueur_id:
            fenetre_recapitulatif()
        else:
            st.session_state.pop("recap")  # joueur changé (aperçu) : l'ancien récapitulatif reviendra à sa visite
        return
    if st.session_state.get("recap_evalue") == joueur_id or (conf and "import_etat" not in st.session_state):
        return  # déjà fait, ou import pas encore tenté : les chiffres seraient incomplets
    if etape_du_joueur(joueur_id) != parcours.TERMINE:
        return
    st.session_state["recap_evalue"] = joueur_id
    jeton = st.session_state.setdefault("recap_jeton", str(uuid.uuid4()))
    maintenant = datetime.now(timezone.utc)
    try:
        debut = depot().prendre_recapitulatif(joueur_id, jeton, maintenant, maintenant, BAIL_RECAPITULATIF_S)
        if debut is None:
            return  # premier passage, ou récapitulatif ouvert dans un autre onglet
        recap = calculer_recapitulatif(joueur_id, debut, maintenant)
        genre = recapitulatif.fenetre(recap, REGLAGES["catalogue"]["import_intervalle_minutes"],
                                      REGLAGES["catalogue"]["recapitulatif_absence_minutes"])
        if genre is None:
            depot().clore_recapitulatif(joueur_id, jeton)
            return
    except Exception:  # noqa: BLE001 — base injoignable : la réservation expire, il reviendra à la visite suivante
        return
    st.session_state["recap"] = (joueur_id, jeton, recap, genre)
    fenetre_recapitulatif()


def fermer_recapitulatif() -> None:
    """Fenêtre fermée (bouton, croix ou toucher à côté) : le repère passe à la borne du récapitulatif.
    Base injoignable : rien n'est noté, il reviendra."""
    if garde := st.session_state.pop("recap", None):
        try:
            depot().clore_recapitulatif(garde[0], garde[1])
        except Exception:  # noqa: BLE001
            pass


def aller_depuis_le_recap(onglet: str | None) -> None:
    """Bouton du récapitulatif : le ferme, puis ouvre la Collection (Boosters en haut), sur un onglet si donné."""
    fermer_recapitulatif()
    st.session_state["ecran"] = "collection"
    if onglet:
        st.session_state["onglet_collection"] = onglet


def cases_du_recapitulatif(recap: recapitulatif.Recapitulatif) -> tuple[list[str], int, list[str], int]:
    """Cases des cartes créées et des cartes qui ont progressé (les plus marquantes, `RECAP_CARTES_MAX` au
    plus par section), et le nombre de cartes de chaque section qui ne sont pas montrées. Les créations pas
    encore obtenues sont résumées : une carte masquée par type et rareté, avec « ×N »."""
    joueur_id = st.session_state["joueur_id"]
    exemplaires = collection_du_joueur(joueur_id)[0]
    par_id = {c.id: c for c in catalogue()}
    creees = [(lambda c=c: tuile_de_carte(par_id[c], exemplaires, nouvelle=True), 1)
              for c in recap.creees_possedees if c in par_id]
    creees += [(lambda g=g, i=i: carte_inconnue_html(recapitulatif.tuile_masquee(g, i, REGLAGES), REGLAGES, g.nombre),
                g.nombre) for i, g in enumerate(recap.creees_masquees)]
    montrees, _ = recapitulatif.plus_marquantes(creees, RECAP_CARTES_MAX)
    cases_creees = [case_recap_html(rendu()) for rendu, _ in montrees]
    progressees = [p for p in recap.progressees if p.carte_id in par_id]
    montrees_p, reste_p = recapitulatif.plus_marquantes(progressees, RECAP_CARTES_MAX)
    cases_p = [case_recap_html(tuile_de_carte(par_id[p.carte_id], exemplaires), legende_progression(p))
               for p in montrees_p]
    return cases_creees, recap.cartes_creees - sum(n for _, n in montrees), cases_p, reste_p


@st.dialog("Pendant votre absence", on_dismiss=fermer_recapitulatif)
def fenetre_recapitulatif() -> None:
    """Ce qui s'est passé depuis la dernière visite et ce qui attend le joueur (`recapitulatif`). Le contenu
    défile, les boutons restent dessous."""
    garde = st.session_state.get("recap")
    if garde is None:  # un bouton vient de le fermer (rappel avant ce réaffichage) : toute la page est refaite
        st.rerun()
    FENETRE["ouverte"] = True
    _, _, recap, genre = garde
    complete = genre == "complete"
    cases_creees, reste_c, cases_p, reste_p = cases_du_recapitulatif(recap) if complete else ([], 0, [], 0)
    st.markdown(recapitulatif_html(recap, cases_creees, cases_p, datetime.now(timezone.utc), complete, reste_c, reste_p,
                                   retour=genre == recapitulatif.RETOUR), unsafe_allow_html=True)
    boutons = []
    if recap.boosters is not None and recap.boosters.a_ouvrir:
        boutons.append(("Ouvrir mes boosters", None, "recap_boosters"))
    if reste_c:
        boutons.append(("Voir toutes mes créations", collection.ONGLET_CREATIONS, "recap_creations"))
    if reste_p:
        boutons.append(("Voir toutes mes écoutes", collection.ONGLET_ECOUTES, "recap_ecoutes"))
    # Rappels : ils ferment le récapitulatif avant le réaffichage, qui refait alors toute la page (garde ci-dessus).
    for texte, onglet, cle in boutons:
        st.button(texte, width="stretch", key=cle, type="primary" if cle == "recap_boosters" else "secondary",
                  on_click=aller_depuis_le_recap, args=(onglet,))
    st.button("Fermer", width="stretch", key="recap_fermer", type="secondary" if boutons else "primary",
              on_click=fermer_recapitulatif)


def champ_pseudo(joueur_id: str, valeur: str, cle: str, bouton: str) -> None:
    """Saisie du pseudo avec ses règles ; le refus (déjà pris, trop court…) s'affiche sous le champ."""
    conf = REGLAGES["joueurs"]["pseudo"]
    # Champ et bouton sur la même ligne, alignés en bas (le champ a son libellé au-dessus).
    with st.container(horizontal=True, vertical_alignment="bottom"):
        texte = st.text_input(
            "Pseudo", value=valeur, max_chars=conf["longueur_max"], key=cle, width="stretch",
            help=f"{conf['longueur_min']} à {conf['longueur_max']} caractères : {conf['description_caracteres']}",
        )
        valider = st.button(bouton, key=f"{cle}_valider", type="primary")
    if valider:
        try:
            pseudo = choisir_pseudo(depot(), joueur_id, texte, REGLAGES)
        except (PseudoInvalide, PseudoPris) as refus:
            st.error(str(refus))
            return
        st.session_state["pseudo_message"] = f"Pseudo enregistré : {pseudo}"
        st.rerun()


def profil_joueur(joueur_id: str, animer: bool) -> None:
    """Haut de l'écran Compte : icône dans un cercle dont le contour est la barre d'XP, badge du niveau,
    pseudo. Même calcul que le bandeau (`progression.etat_niveau`). Base injoignable : rien n'est affiché."""
    fiche = fiche_joueur(joueur_id)
    if fiche is None:
        return
    st.html(profil_html(fiche[0] or "Mon compte", progression.etat_niveau(fiche[1], REGLAGES), animer))


def section_statistiques(joueur_id: str) -> None:
    """Section « Statistiques », ouverte par défaut : onglets Collection et Niveau."""
    with st.expander("Statistiques", expanded=True, key="compte_statistiques"):
        collection_tab, niveau_tab = st.tabs(["Collection", "Niveau"])
        with collection_tab:
            statistiques_de_collection(joueur_id)
        with niveau_tab:
            statistiques_de_niveau(joueur_id)


def statistiques_de_niveau(joueur_id: str) -> None:
    """Les statistiques du joueur à son niveau, par thème, avec la prochaine amélioration de chacune."""
    etat = etat_du_joueur(joueur_id)
    if etat is None:
        st.caption("Statistiques indisponibles pour l'instant.")
        return
    lignes = {cle: stats_joueur.ligne(cle, etat.niveau, REGLAGES) for cle in stats_joueur.cles(REGLAGES)}
    st.html(niveau_stats_html(etat.niveau, lignes, PRESENTATION_STATS,
                              stats_joueur.prochain_niveau_utile(etat.niveau, REGLAGES)))


def statistiques_de_collection(joueur_id: str) -> None:
    """Chiffres clés, tableau rareté × type et paliers, à partir des données déjà lues pour la page."""
    try:
        stats = statistiques.statistiques_collection(
            catalogue(), collection_du_joueur(joueur_id)[0], maitrises_du_joueur(joueur_id),
            cartes_ecoutees(joueur_id), collection.creees_par(entites_du_catalogue(), joueur_id), REGLAGES,
        )
    except Exception:  # noqa: BLE001 — base injoignable : l'indicateur d'état l'affiche déjà
        st.caption("Statistiques indisponibles pour l'instant.")
        return
    st.html(chiffres_cles_html(stats))
    st.markdown("**Par rareté et par type** · possédées / catalogue public")
    st.html(tableau_rarete_type_html(stats, REGLAGES))
    st.markdown("**Par palier de maîtrise**")
    st.html(paliers_html(stats.par_palier))


def liaison_spotify(joueur_id: str) -> tuple[bool, datetime | None] | None:
    """(compte Spotify relié, date du dernier import), ou None si la base ne répond pas.
    Lu en base, sans appel à Spotify : la liaison tient d'une visite à l'autre."""
    try:
        garde = depot().jeton_spotify(joueur_id)
    except Exception:  # noqa: BLE001 — base injoignable : l'indicateur d'état l'affiche déjà
        return None
    return (True, garde[1]) if garde else (False, None)


ETATS_A_MONTRER = (import_auto.A_RELIER, import_auto.INDISPONIBLE, import_auto.LIMITE, import_auto.SANS_CLE)


def section_plateforme(joueur_id: str) -> None:
    """Section « Plateforme » : la source d'écoute liée, son compte, l'import automatique, l'historique et la
    déconnexion. Ouverte seulement quand le joueur doit agir (relier Spotify, erreur) ou revient de Spotify.
    La clé suit cet état, comme pour la section des boosters."""
    conf = config_spotify()
    etat = st.session_state.get("import_etat")
    liaison = liaison_spotify(joueur_id) if conf is not None else None
    a_agir = st.session_state.pop("plateforme_a_montrer", False) or (conf is not None and (
        "spotify_erreur" in st.session_state or (liaison is not None and not liaison[0])
        or (etat is not None and etat.etat in ETATS_A_MONTRER)))
    cle = "a_agir" if a_agir else "repos"
    with st.expander("Plateforme", expanded=a_agir, key=f"compte_plateforme_{cle}"):
        # Une seule source d'écoute pour l'instant ; les suivantes (section 7.2) auront chacune leur bloc
        # sous celui-ci, avec leur nom, le compte relié et leurs boutons.
        st.markdown("**Spotify**")
        onglet_spotify(liaison)
        try:
            n = len(depot().historique(joueur_id))
            st.caption(f"Historique d'écoute : {n} écoutes valides enregistrées.")
        except Exception:  # noqa: BLE001 — base injoignable : l'indicateur d'état l'affiche déjà
            pass


def section_options(joueur_id: str) -> None:
    """Section « Options », tout en bas : pseudo modifiable, identifiant joueur et zone danger.
    Ouverte pendant une suppression en cours et juste après un changement de pseudo (pour son message)."""
    fiche = fiche_joueur(joueur_id)
    message = st.session_state.pop("pseudo_message", None)
    a_agir = bool(message) or bool(st.session_state.get("suppression_ouverte"))
    etat = "a_agir" if a_agir else "repos"
    with st.expander("Options", expanded=a_agir, key=f"compte_options_{etat}"):
        if fiche is not None:
            if message:
                st.success(message)
            champ_pseudo(joueur_id, fiche[0] or "", "pseudo_compte", "Modifier son pseudo")
            st.caption(f"Identifiant joueur : `{joueur_id}`")  # sert à désigner l'administrateur (docs/SETUP.md)
        zone_danger(joueur_id)


def jeton_de_session() -> str | None:
    """Jeton du cookie : reçu par le serveur, sinon lu par le navigateur (Streamlit Cloud ne le transmet pas toujours)."""
    serveur = st.context.cookies.get(sessions.NOM_COOKIE)
    navigateur = composant_session.jeton_du_navigateur()  # monté à chaque affichage pour garder sa valeur
    LECTURES["cookie"] = {"serveur": bool(serveur), "navigateur": bool(navigateur)}
    return serveur or navigateur


def maintenir_session() -> None:
    """Reconnecte le joueur grâce au cookie de session, ou ouvre une session s'il vient de se connecter."""
    jeton = jeton_de_session()
    if st.session_state.get("deconnecte"):
        return
    maintenant = datetime.now(timezone.utc)
    try:
        if "joueur_id" not in st.session_state:
            LECTURES["cookie"]["reconnu"] = False
            if joueur := sessions.joueur_de_session(depot(), jeton, maintenant):
                st.session_state["joueur_id"] = joueur
                st.session_state["session_jeton"] = jeton
                LECTURES["cookie"]["reconnu"] = True
                noter_connexion(joueur, maintenant)  # nouvelle visite, reconnue par le cookie
        elif "session_jeton" not in st.session_state:
            jeton = sessions.ouvrir_session(depot(), st.session_state["joueur_id"], maintenant)
            st.session_state["session_jeton"] = jeton
            st.session_state["cookie_a_ecrire"] = (jeton, sessions.DUREE_SESSION_JOURS * 86400)
            noter_connexion(st.session_state["joueur_id"], maintenant)  # connexion Spotify (ou joueur fictif)
        elif session_a_verifier(maintenant):
            proprietaire = sessions.joueur_de_session(depot(), st.session_state["session_jeton"], maintenant)
            if proprietaire is None:
                # Session disparue : compte supprimé (autre onglet, administrateur) ou session expirée.
                oublier_le_joueur()
                st.session_state["session_terminee"] = True
            elif proprietaire != st.session_state["joueur_id"]:
                st.session_state.pop("session_jeton", None)  # session d'un joueur précédent : une neuve suivra
    except Exception:  # noqa: BLE001 — base injoignable : l'indicateur d'état l'affiche déjà
        pass


def noter_connexion(joueur_id: str, maintenant: datetime) -> None:
    """Dernière connexion du joueur, pour le tableau de l'administrateur ; un échec n'empêche pas de jouer."""
    try:
        depot().noter_connexion(joueur_id, maintenant)
    except Exception:  # noqa: BLE001 — base injoignable, ou colonne absente tant que la migration n'est pas faite
        pass


def session_a_verifier(maintenant: datetime) -> bool:
    """Vrai au plus une fois par VERIFICATION_SESSION_S : la session est alors relue en base."""
    derniere = st.session_state.get("session_verifiee_le")
    if derniere is not None and (maintenant - derniere).total_seconds() < VERIFICATION_SESSION_S:
        return False
    st.session_state["session_verifiee_le"] = maintenant
    return True


def oublier_le_joueur() -> None:
    """Déconnecte cet onglet : joueur et accès Spotify oubliés, cookie effacé au prochain affichage."""
    for cle in ("import_etat", "import_verifie_le", "joueur_id", "booster", "session_jeton", "session_verifiee_le",
                "suppression_ouverte"):
        st.session_state.pop(cle, None)
    st.session_state["deconnecte"] = True  # le cookie reste lisible jusqu'au rechargement de la page
    st.session_state["cookie_a_ecrire"] = ("", 0)


def ecrire_cookie_en_attente() -> None:
    """Écrit (ou efface, avec une durée de 0) le cookie de session."""
    if en_attente := st.session_state.pop("cookie_a_ecrire", None):
        composant_session.ecrire_cookie(*en_attente)


def diagnostic_session() -> None:
    """Pour l'équipe : où le cookie « rester connecté » se perd, s'il se perd."""
    etat = LECTURES.get("cookie", {})
    oui_non = lambda v: "oui" if v else "non"  # noqa: E731
    texte = (
        f"Cookie de session : reçu par le serveur **{oui_non(etat.get('serveur'))}** · "
        f"présent dans le navigateur **{oui_non(etat.get('navigateur'))}**"
    )
    if "reconnu" in etat:
        texte += f" · reconnu par la base **{oui_non(etat['reconnu'])}**"
    st.caption(texte)


def bouton_deconnexion() -> None:
    if st.button("Se déconnecter"):
        sessions.fermer_session(depot(), st.session_state.get("session_jeton"))
        oublier_le_joueur()
        st.rerun()


def onglet_compte(arrivee: bool = False) -> None:
    """Profil (cercle d'XP, niveau, pseudo), puis trois sections repliables : Statistiques, Plateforme
    (Spotify, historique d'écoute, déconnexion) et Options (pseudo, suppression du compte).
    `arrivee` : l'écran vient d'être ouvert, le contour d'XP se remplit. (Réglages du jeu et état de la
    base sont dans l'onglet Administrateur.)"""
    st.title("Compte")
    if VISIBLES.tutoriel:
        st.info("Bienvenue ! Votre compte est prêt. Ouvrez l'onglet **Collection** : vos premières cartes "
                "à obtenir vous y attendent.")
    joueur_id = st.session_state["joueur_id"]  # l'écran Compte n'existe que pour un joueur connecté
    profil_joueur(joueur_id, arrivee)
    section_statistiques(joueur_id)
    section_plateforme(joueur_id)
    section_options(joueur_id)


def zone_danger(joueur_id: str) -> None:
    """Tout en bas de l'écran Compte (section Options) : « Supprimer mon compte », avec une confirmation explicite où le joueur
    tape son pseudo (section 7.3). L'administrateur désigné ne peut pas supprimer son compte."""
    with st.container(border=True, key="zone_danger_compte"):
        st.markdown("**⚠️ Zone danger · Supprimer mon compte**")
        if est_admin():
            st.caption("Vous êtes l'administrateur : retirez d'abord votre identifiant du secret ADMIN_JOUEUR_ID "
                       "et de la table administrateur (docs/SETUP.md, section 8), puis revenez ici.")
            st.button("Supprimer mon compte…", key="suppression_ouvrir", disabled=True)
            return
        if not st.session_state.get("suppression_ouverte"):
            st.caption("Action définitive : vos cartes, votre progression et vos écoutes seront effacées.")
            if st.button("Supprimer mon compte…", key="suppression_ouvrir"):
                st.session_state["suppression_ouverte"] = True
                st.rerun()
            return
        st.markdown(effets_suppression("votre"))
        st.caption("Vous pouvez aussi retirer l'accès de Musytaste à votre compte Spotify : "
                   "spotify.com › Compte › Gérer les applications.")
        attendu = suppression.texte_de_confirmation((fiche_joueur(joueur_id) or (None,))[0])
        with st.form("suppression_confirmer"):
            tape = st.text_input(f"Pour confirmer, tapez votre pseudo : **{echapper_markdown(attendu)}**",
                                 key="suppression_pseudo")
            confirme = st.form_submit_button("Supprimer définitivement", type="primary")
        if st.button("Annuler", key="suppression_annuler"):
            st.session_state.pop("suppression_ouverte", None)
            st.rerun()
        if confirme:
            supprimer_mon_compte(joueur_id, tape)


def supprimer_mon_compte(joueur_id: str, tape: str) -> None:
    """Supprime le compte, puis déconnecte : retour à l'écran du visiteur, avec un message."""
    for essai in range(2):  # une seconde tentative si un import d'écoutes d'un autre joueur a gêné la première
        try:
            jeu.supprimer_mon_compte(depot(), joueur_id, st.session_state.get("session_jeton"), tape, admin_id(),
                                     datetime.now(timezone.utc))
            break
        except ConfirmationIncorrecte:
            st.error("Le texte tapé ne correspond pas à votre pseudo : rien n'a été supprimé.")
            return
        except (AccesRefuse, CompteAdministrateur, BoosterEnCours, JoueurInconnu) as refus:
            st.error(f"{refus} Rien n'a été supprimé.")
            return
        except Exception:  # noqa: BLE001 — base injoignable ou migration pas encore appliquée
            if essai:
                st.error("Suppression impossible pour l'instant : rien n'a été supprimé. Réessayez plus tard.")
                return
    oublier_le_joueur()
    st.session_state["compte_supprime"] = True
    st.rerun()


def onglet_amis() -> None:
    """Onglet Amis : pas encore en jeu (section 5 du document de conception)."""
    st.title("Amis")
    echanges = REGLAGES["progression"]["deblocages"]["echanges"]
    st.info(f"Bientôt : ajoutez vos amis, voyez leurs écoutes et leurs listes de souhaits. "
            f"Les échanges de cartes entre amis se débloqueront au niveau {echanges}.")


def onglet_administration() -> None:
    """Onglet Administrateur : état de la base, outils de test, puis trois sections réservées à l'administrateur
    (vérifié aussi par la logique et la base) : Joueurs, Catalogue et Réglages du jeu."""
    st.title("Administrateur")
    indicateur_base()
    if outils_de_test():
        outils_apercu()
    if not est_admin():
        return
    if message := st.session_state.pop("admin_message", None):  # booster offert à tous, réglages enregistrés
        st.success(message)

    st.header("Joueurs")
    ecran_joueurs.afficher(
        depot_administre(), st.session_state["joueur_id"], admin_id(), REGLAGES,
        apres_la_liste=lambda: ecran_admin.boosters_offerts(
            depot_administre(), st.session_state["joueur_id"], admin_id(), charger_defauts()["temps"]["fuseau_horaire"]
        ),
    )
    ecran_admin.inviter_un_joueur()

    st.header("Catalogue")
    ecran_creations.afficher(
        depot_administre(), st.session_state["joueur_id"], admin_id(), REGLAGES, charger_defauts(),
        reglages_du_jeu.clear, cle_chiffrement_absente=config_spotify() is not None and coffre_spotify() is None,
    )
    cartes_du_jeu = catalogue()
    possedees = collection_du_joueur(st.session_state["joueur_id"])[0] if cartes_du_jeu else {}
    if touchee := toutes_les_cartes(cartes_du_jeu, possedees, collection.TOUS, collection.TOUTES):
        ouvrir_fiche(touchee, possedees)

    ecran_admin_du_jeu()


def depot_administre():
    """Le dépôt ; en mémoire, sans table `administrateur`, on y recopie le secret ADMIN_JOUEUR_ID."""
    base = depot()
    if isinstance(base, DepotMemoire):
        base.administrateur = admin_id()
    return base


def ecran_admin_du_jeu() -> None:
    """Section « Réglages du jeu » de l'onglet Administrateur, réservée à l'administrateur."""
    base = depot()
    memoire = isinstance(base, DepotMemoire)
    if memoire:  # en mémoire, pas de table `administrateur` : on recopie le secret
        base.administrateur = admin_id()
    ecran_admin.afficher(
        base, st.session_state.get("joueur_id"), admin_id(), charger_defauts(), ALERTE_REGLAGES,
        reglages_du_jeu.clear, memoire,
    )




def lien_spotify(conf: dict, changer_de_compte: bool = False) -> str:
    """Adresse de connexion Spotify. `changer_de_compte` : après un compte refusé, Spotify laisse choisir
    un autre compte au lieu de reprendre celui déjà ouvert dans le navigateur. L'écran actuel est noté :
    au retour de Spotify (dans le même onglet), le joueur y revient."""
    state, verificateur = demandes_spotify().creer(retour=st.session_state.get("ecran"))
    return spotify.url_autorisation(conf["client_id"], conf["redirect_uri"], state, verificateur, changer_de_compte)


def bouton_relier_spotify(conf: dict, texte: str, cle: str, changer_de_compte: bool = False) -> None:
    """Ouvre Spotify dans le même onglet ; un lien de secours ouvre un nouvel onglet si le navigateur bloque."""
    url = lien_spotify(conf, changer_de_compte)
    composant_lien.lien_meme_onglet(texte, url, cle)
    st.caption(f"Rien ne s'ouvre ? [Ouvrir Spotify dans un nouvel onglet]({url})")


def choix_import_auto(joueur_id: str) -> bool | None:
    """Interrupteur « Importer mes écoutes automatiquement » ; rend le choix, ou None si la base ne répond pas."""
    try:
        actif = depot().import_auto(joueur_id)
    except Exception:  # noqa: BLE001 — base injoignable ou migration pas encore appliquée
        st.caption("Choix de l'import automatique indisponible pour l'instant.")
        return None

    def changer() -> None:
        try:
            depot().fixer_import_auto(joueur_id, st.session_state["import_auto_choix"])
        except Exception:  # noqa: BLE001 — affiché au prochain affichage
            st.session_state["spotify_erreur"] = "Votre choix n'a pas pu être enregistré : réessayez."
            return
        st.session_state.pop("import_etat", None)
        st.session_state.pop("import_verifie_le", None)  # réactivé : l'import reprend dès cet affichage

    st.toggle("Importer mes écoutes automatiquement", value=actif, key="import_auto_choix", on_change=changer)
    return actif


def dernieres_ecoutes(joueur_id: str) -> None:
    """Dernières écoutes gardées dans l'historique (lues en base, sans appel à Spotify)."""
    n = REGLAGES["catalogue"]["ecoutes_recentes_affichees"]
    try:
        recentes = depot().historique(joueur_id)[-n:] if n else []
        entites = {e.carte_id: e for e in entites_du_catalogue()}
    except Exception:  # noqa: BLE001 — base injoignable : l'indicateur d'état l'affiche déjà
        return
    if not recentes:
        return
    st.write("Vos dernières écoutes enregistrées :")
    for ecoute in reversed(recentes):
        morceau = entites.get(f"morceau:{ecoute.morceau_id}")
        if morceau is None:
            continue
        artistes = ", ".join(entites[f"artiste:{a}"].nom for a in morceau.artistes if f"artiste:{a}" in entites)
        st.write(f"- **{echapper_markdown(morceau.nom)}** — {echapper_markdown(artistes)}")


def onglet_spotify(liaison: tuple[bool, datetime | None] | None = None) -> None:
    conf = config_spotify()
    if conf is None:
        st.info("La connexion Spotify n'est pas encore disponible : vous pouvez jouer en mode démo.")
        if outils_de_test():
            st.caption("Aperçu : ajoutez client_id et redirect_uri dans les secrets (voir docs/SETUP.md).")
        return

    if erreur := st.session_state.pop("spotify_erreur", None):
        st.error(erreur)

    joueur_id = st.session_state.get("joueur_id")
    etat = st.session_state.get("import_etat")
    nom = depot().nom_joueur(joueur_id) if liaison is not None else None
    if liaison is None:
        st.warning("Base injoignable : l'état de votre compte Spotify n'est pas lisible pour l'instant.")
        bouton_deconnexion()
        return
    if not liaison[0]:
        # Joueur retrouvé (cookie), mais aucun accès Spotify gardé : jamais relié, ou accès retiré chez Spotify.
        # (Un visiteur sans compte n'arrive pas ici : il a son propre écran, `ecran_visiteur`.)
        st.success(f"Connecté : {nom or 'joueur'}")
        if etat is not None and etat.message and etat.etat == import_auto.A_RELIER:
            st.warning(etat.message)
        st.write("Reliez votre compte Spotify : vos écoutes seront ensuite importées automatiquement.")
        bouton_relier_spotify(conf, "Relier Spotify", "relier_spotify_compte")
        bouton_deconnexion()
        return

    st.success(f"Compte relié : {nom or 'Spotify'}")
    actif = choix_import_auto(joueur_id)
    intervalle = REGLAGES["catalogue"]["import_intervalle_minutes"]
    if actif is False:
        st.caption("Import suspendu : vos écoutes ne sont plus lues. Votre compte Spotify reste relié ; "
                   "réactivez l'interrupteur pour reprendre.")
    elif actif:
        dernier = liaison[1]
        quand = (f" Dernier import : {dernier.astimezone(ZoneInfo(REGLAGES['temps']['fuseau_horaire'])):%d/%m à %H:%M}."
                 if dernier else "")
        st.caption(f"Vos écoutes sont importées automatiquement à l'ouverture de l'app (au plus toutes les "
                   f"{intervalle} min) et font monter la maîtrise de vos cartes.{quand}")
        if etat is not None and etat.message and etat.etat in ETATS_A_MONTRER:
            st.warning(etat.message)
    if not creation_active(REGLAGES):
        st.caption("La création de nouvelles cartes est en pause : vos écoutes continuent de faire monter "
                   "la maîtrise des cartes existantes.")
    dernieres_ecoutes(joueur_id)
    bouton_deconnexion()


# --- Visiteur sans compte (étape 0 du parcours) ---


def ecran_visiteur(v: parcours.Visibles) -> None:
    """Le booster de démo et « Relier mon compte Spotify » ; rien d'autre.

    Pas de demande de compte : pendant la phase de test, seuls les comptes Spotify invités par
    l'administrateur (User Management chez Spotify) passent la connexion, qui crée alors le joueur.
    Rien ne dépend de l'appareil : n'importe quel navigateur peut relier le compte, à tout moment."""
    if st.session_state.pop("compte_supprime", False):
        st.success("Votre compte a été supprimé, avec toutes vos données. Merci d'avoir joué à Musytaste !")
    if st.session_state.pop("session_terminee", False):
        st.info("Votre session a pris fin : reliez votre compte Spotify pour vous reconnecter.")
    if outils_de_test():
        outils_apercu()
    if erreur := st.session_state.pop("spotify_erreur", None):
        st.warning(erreur)
    if v.demo:
        section_boosters(None, demo.jeu_de_demo(REGLAGES))
        st.caption("Booster de démonstration : cartes fictives, rien n'est gardé.")
    if not v.relier_spotify:
        return
    conf = config_spotify()
    if conf is None:
        st.info("La connexion Spotify n'est pas encore disponible : revenez un peu plus tard. En attendant, "
                "ouvrez autant de boosters de démo que vous voulez.")
        return
    # Après un compte refusé par Spotify, le bouton laisse choisir un autre compte (jusqu'à la fin de la visite).
    changer = st.session_state.get("spotify_changer_de_compte", False)
    bouton_relier_spotify(conf, "Relier un autre compte Spotify" if changer else "Relier mon compte Spotify",
                          "relier_spotify_visiteur", changer_de_compte=changer)
    st.caption("Phase de test : réservé aux joueurs invités par l'administrateur. Déjà joueur ? Le même bouton "
               "vous reconnecte. Spotify s'ouvre dans cet onglet ; après votre accord, vous revenez ici.")


conf_spotify = config_spotify()
if conf_spotify:
    traiter_retour_spotify(conf_spotify)
maintenir_session()
# L'import automatique des écoutes se fait tout en bas, après l'affichage de la page (il ne la retarde pas).

def garder_booster(booster: list) -> None:
    """Garde le booster tiré pour l'afficher ; un nouvel identifiant remet ses cartes face cachée.
    Booster d'un joueur connecté (jeu.BoosterOuvert) : il porte aussi ses Vinyles et l'XP de ses cartes."""
    st.session_state["booster"] = booster
    st.session_state["booster_id"] = uuid.uuid4().hex
    st.session_state.pop("cartes_comptees", None)


def crediter_retournees(joueur_id: str, booster: BoosterOuvert, positions: list) -> None:
    """Crédite en base l'XP des cartes que le joueur vient de retourner (le bandeau l'a déjà animée).
    Seules les positions pas encore créditées dans cette session partent à la base. En cas d'échec,
    l'XP reste de côté : renvoyée au prochain retournement, ou donnée au prochain chargement."""
    st.session_state.setdefault("retournees", {})[booster.booster_id] = set(jeu.positions_valides(positions))
    creditees = st.session_state.setdefault("retournees_creditees", {}).setdefault(booster.booster_id, set())
    a_crediter = set(jeu.positions_valides(positions)) - creditees
    if not a_crediter:
        return
    try:
        total = crediter_cartes_retournees(
            depot(), joueur_id, booster.booster_id, sorted(a_crediter), datetime.now(timezone.utc)
        )
    except Exception:  # noqa: BLE001 — base injoignable : l'XP reste de côté
        return
    creditees |= a_crediter
    st.session_state["xp_affichee"] = (joueur_id, total)  # déjà montrée par le bandeau : pas de « +N » en double
    # Dernière carte retournée (avance rapide comprise) : la page entière est réaffichée pour ouvrir la
    # fenêtre « Gain de niveau » si le niveau a monté pendant le booster (le fragment ne l'ouvre pas).
    termine = montee_niveau.booster_termine(nombre_de_faces(booster), st.session_state["retournees"][booster.booster_id])
    if termine and progression.etat_niveau(total, REGLAGES).niveau > niveau_deja_annonce(joueur_id, 0):
        st.rerun(scope="app")


@st.fragment
def cartes_du_booster(joueur_id: str | None) -> None:
    """Les cartes du booster ouvert, à retourner. Fragment : retourner une carte ne réaffiche que ce
    bloc (pour créditer son XP), pas toute la page ; le bandeau s'anime de son côté, dans le navigateur."""
    booster = st.session_state.get("booster")
    if not booster:
        return
    maitrises, phares = maitrises_du_joueur(joueur_id), phares_du_joueur(joueur_id)
    # Gommette « 1er » : seulement dans le booster où la carte a été tirée pour la première fois du jeu ;
    # retirée plus tard, même par ce joueur, elle ne la porte plus (la collection la garde).
    premieres = getattr(booster, "positions_premier_tirage", set())
    # Gommette « New » : carte entrée dans la collection avec ce booster (une homonyme déjà possédée,
    # comme le même titre en single, n'est donc pas prise pour un doublon).
    nouvelles_cartes = getattr(booster, "positions_nouvelles", set())
    faces = [carte_html(c, premier=i in premieres, maitrise=maitrises.get(c.id),
                        progression=collection.progression_maitrise(maitrises.get(c.id)), phares=phares.get(c.id),
                        reglages=REGLAGES, nouvelle=i in nouvelles_cartes) for i, c in enumerate(booster)]
    dos, libelles, xp, nouvelles = [], [], None, None
    # Joueur connecté : une 7e carte, face cachée comme les autres, montre les Vinyles gagnés.
    if (mouvements := getattr(booster, "vinyles", None)) is not None:
        faces.append(carte_vinyles_html(mouvements, list(booster)))
        dos = [""] * len(booster) + [ICONE_VINYLE]  # "" : dos commun
        libelles = [f"Retourner la carte {i + 1}" for i in range(len(booster))] + ["Retourner la carte des Vinyles"]
    suivi = joueur_id is not None and isinstance(booster, BoosterOuvert) and booster.booster_id is not None
    if suivi:
        xp = booster.xp_par_carte + [0] * (len(faces) - len(booster))
        nouvelles = [i in booster.positions_nouvelles for i in range(len(faces))]
    # Cartes qui résistent (section 4.5) : taps tirés à l'ouverture ; la carte des Vinyles se retourne en 1 tap.
    taps = resistance.taps_par_position(getattr(booster, "taps", None), len(booster)) + [1] * (len(faces) - len(booster))
    couleurs = [COULEURS[c.rarete] for c in booster] + [""] * (len(faces) - len(booster))
    positions = composant_booster.cartes_a_retourner(
        st.session_state.get("booster_id", ""), faces, dos, libelles, xp, nouvelles, taps, couleurs
    )
    if suivi and positions:
        crediter_retournees(joueur_id, booster, positions)
    if hors := len(getattr(booster, "hors_perimetre", ())):
        st.caption(f"{hors} carte{'s' if hors > 1 else ''} tirée{'s' if hors > 1 else ''} hors de votre catalogue : "
                   "il n'avait pas encore de carte de cette rareté.")


def ouvrir_booster(joueur_id: str | None, cartes_du_jeu: list, maintenant: datetime, type_booster: str,
                   offert: int | None = None) -> None:
    """Déclenché par le glissement sur le paquet ou par le bouton « Ouvrir sans glisser ».
    `offert` : booster offert par l'administrateur, ouvert à la place du booster horaire."""
    if type_booster == jeu.ECOUTE and joueur_id is not None:
        ouvrir_booster_d_ecoute(joueur_id, cartes_du_jeu, maintenant)
        return
    if joueur_id is None:
        # Mode démo (jeu fictif de musytaste.demo) : rien n'est lu ni écrit dans la base, ni XP, ni Vinyles,
        # ni compteur de tirages, ni « premier tirage ».
        garder_booster(jeu.ouvrir_booster_demo(cartes_du_jeu, REGLAGES, random.Random()))
        st.rerun()
    st.session_state.pop("choix_booster", None)  # ouvert ou refusé : le choix est à refaire ou terminé
    try:
        garder_booster(ouvrir_booster_quotidien(
            depot(), joueur_id, cartes_du_jeu, REGLAGES, random.Random(), maintenant, entites=entites_du_catalogue(),
            type_booster=type_booster, offert=offert,
        ))
        demander_synchro_xp()  # paliers atteints à l'obtention (pré-maîtrise)
        premier_booster_ouvert(joueur_id)
        st.rerun()  # réaffiche la page : les cartes remplacent le paquet, la collection est à jour
    except BoosterDejaOuvert:
        st.warning("Ce booster offert a déjà été ouvert." if offert is not None
                   else "Vous avez déjà ouvert votre booster horaire : le prochain arrive à la recharge.")
    except BoosterEnCours:
        st.warning("Un booster est déjà en cours d'ouverture.")
    except CarteRetiree:
        st.warning("Le catalogue vient de changer : une carte de ce booster a été retirée. Ouvrez-le à nouveau.")
    except CatalogueTropPetit as erreur:
        st.warning(message_catalogue_trop_petit(erreur.ecoutees, erreur.minimum))
    except CatalogueVide:
        st.info(MESSAGE_CATALOGUE_VIDE)
    except deblocages.NiveauInsuffisant as erreur:
        st.warning(f"Les boosters horaires se débloquent au niveau {erreur.niveau_requis} "
                   f"(vous êtes niveau {erreur.niveau}).")


def ouvrir_booster_d_ecoute(joueur_id: str, cartes_du_jeu: list, maintenant: datetime) -> None:
    """Ouvre le plus ancien booster d'écoute gagné ; ses cartes s'affichent dans l'onglet « Écoute »."""
    try:
        garder_booster(jeu.ouvrir_booster_ecoute(
            depot(), joueur_id, cartes_du_jeu, REGLAGES, random.Random(), maintenant, entites=entites_du_catalogue(),
        ))
        st.session_state[ONGLET_BOOSTERS] = jeu.ECOUTE
        demander_synchro_xp()
        premier_booster_ouvert(joueur_id)
        st.rerun()
    except BoosterDejaOuvert:
        st.warning("Aucun booster d'écoute à ouvrir : le prochain arrive avec vos minutes d'écoute.")
    except BoosterEnCours:
        st.warning("Un booster est déjà en cours d'ouverture.")
    except CarteRetiree:
        st.warning("Le catalogue vient de changer : une carte de ce booster a été retirée. Ouvrez-le à nouveau.")
    except CatalogueVide:
        st.info(MESSAGE_CATALOGUE_VIDE)
    except deblocages.NiveauInsuffisant as erreur:
        st.warning(f"Le booster d'écoute se débloque au niveau {erreur.niveau_requis} "
                   f"(vous êtes niveau {erreur.niveau}).")


def message_catalogue_trop_petit(ecoutees: int, minimum: int) -> str:
    return (f"{ecoutees} / {minimum} cartes écoutées : écoutez encore un peu de musique pour ouvrir "
            "« Mon catalogue ».")


def premier_booster_ouvert(joueur_id: str) -> None:
    """Parcours d'arrivée : le premier booster ouvert dévoile « Ma collection » (fin du parcours)."""
    try:
        avant = etape_du_joueur(joueur_id)
        if avant != parcours.TERMINE and jeu.avancer_parcours(depot(), joueur_id, parcours.BOOSTER_OUVERT) == parcours.TERMINE:
            st.session_state["message_parcours"] = (
                "🎉 Premier booster ouvert ! Vos cartes sont maintenant dans « Ma collection »."
            )
    except Exception:  # noqa: BLE001 — base injoignable : l'étape avancera au booster suivant
        pass


def boosters_du_jour_disponibles(joueur_id: str | None, cartes_du_jeu: list, maintenant: datetime) -> tuple[int, str | None]:
    """(boosters horaires à ouvrir : créneaux de la réserve pas encore ouverts, type du booster ouvert dans le
    créneau courant)."""
    if joueur_id is None:
        # En démo, on peut toujours ouvrir un nouveau paquet ; le dernier booster reste affiché jusque-là.
        return int(bool(cartes_du_jeu) and not st.session_state.get("booster")), None
    if not cartes_du_jeu:
        return 0, None
    a_ouvrir = jeu.boosters_du_jour_a_ouvrir(depot(), joueur_id, maintenant, REGLAGES)
    return len(a_ouvrir), jeu.choix_du_jour(depot(), joueur_id, maintenant, REGLAGES)


def boosters_offerts(joueur_id: str | None) -> list[int]:
    """Boosters offerts par l'administrateur que le joueur n'a pas encore ouverts (aucun en démo)."""
    if joueur_id is None:
        return []
    try:
        return depot().boosters_offerts(joueur_id)
    except Exception:  # noqa: BLE001 — base injoignable ou migration pas encore appliquée : aucun offert
        return []


def options_du_jour(joueur_id: str, cartes_du_jeu: list, maintenant: datetime) -> list[dict]:
    """Les deux boosters horaires pour le composant : apparence, nombre de cartes, stickers et disponibilité."""
    try:
        perimetre = jeu.perimetre_mon_catalogue(depot(), joueur_id, cartes_du_jeu, entites_du_catalogue(), REGLAGES)
    except Exception:  # noqa: BLE001 — base injoignable : « Mon catalogue » indisponible, le commun reste proposé
        perimetre = {}
    possedees, maitrises = collection_du_joueur(joueur_id)[0], maitrises_du_joueur(joueur_id)
    minimum = REGLAGES["boosters"][jeu.MON_CATALOGUE]["cartes_min"]
    options = []
    for type_booster in jeu.TYPES_QUOTIDIENS:
        manque = jeu.cartes_manquantes(perimetre, REGLAGES) if type_booster == jeu.MON_CATALOGUE else 0
        stickers = jeu.stickers_du_jour(type_booster, joueur_id, cartes_du_jeu, perimetre, possedees, maitrises,
                                        maintenant, REGLAGES)
        options.append({
            "type": type_booster, **PRESENTATION_BOOSTERS[type_booster],
            "nombre": boosters.nombre_de_cartes(type_booster, niveau_affiche(joueur_id), REGLAGES),
            "stickers": composant_booster.donnees_stickers(stickers),
            "disponible": not manque,
            "raison": f"{len(perimetre)} / {minimum} cartes écoutées" if manque else "",
        })
    return options


def paquet_a_ouvrir(joueur_id: str | None, type_booster: str, cartes_du_jeu: list, maintenant: datetime,
                    stickers: list[dict], offert: int | None = None) -> None:
    """Le paquet choisi, à déchirer ; l'animation d'ouverture est celle du composant."""
    presentation = PRESENTATION_BOOSTERS[type_booster]
    nombre = boosters.nombre_de_cartes(type_booster, niveau_affiche(joueur_id), REGLAGES)
    dechire = composant_booster.paquet_ferme(
        presentation["titre"], nombre, presentation["theme"], presentation["logo"], stickers, vue=type_booster
    )
    if dechire or st.button("Ouvrir sans glisser", type="tertiary"):
        ouvrir_booster(joueur_id, cartes_du_jeu, maintenant, type_booster, offert)


LARGEUR_BOOSTER = 704  # px : le booster garde sa taille de page étroite dans la collection, affichée en large


ONGLET_BOOSTERS = "onglet_boosters"  # dernier onglet de la section Boosters choisi pendant la visite
HORAIRES = "horaires"


def jauge_ecoute(joueur_id: str | None, maintenant: datetime) -> jeu.JaugeEcoute | None:
    """État du booster d'écoute du joueur, ou None (visiteur, niveau trop bas, base injoignable)."""
    if joueur_id is None or not deblocages.est_debloque("booster_ecoute", niveau_affiche(joueur_id) or 1, REGLAGES):
        return None
    try:
        return jeu.jauge_ecoute(depot(), joueur_id, maintenant, REGLAGES)
    except Exception:  # noqa: BLE001 — base injoignable ou migration du booster d'écoute pas encore lancée
        return None


def onglet_par_defaut(horaires: int, ecoute: int) -> str:
    """Le dernier choisi pendant la visite ; sinon celui qui a un booster à ouvrir, « Horaires » d'abord."""
    return st.session_state.get(ONGLET_BOOSTERS) or (jeu.ECOUTE if ecoute and not horaires else HORAIRES)


def onglets_boosters(horaires: int, ecoute: int) -> str:
    """« Horaires (N) » · « Écoute (M) » : boutons côte à côte, même sur téléphone. Le choix est recopié hors
    du widget, que Streamlit oublie quand la section n'est pas affichée."""
    st.session_state["onglets_boosters"] = onglet_par_defaut(horaires, ecoute)
    noms = {HORAIRES: f"Horaires ({horaires})", jeu.ECOUTE: f"Écoute ({ecoute})"}

    def garder_le_choix() -> None:  # avant le réaffichage : le choix touché remplace le précédent
        st.session_state[ONGLET_BOOSTERS] = st.session_state["onglets_boosters"]

    return st.segmented_control("Boosters", list(noms), key="onglets_boosters", required=True, on_change=garder_le_choix,
                                format_func=noms.get, label_visibility="collapsed", width="stretch")


def section_boosters(joueur_id: str | None, cartes_du_jeu: list) -> None:
    """En haut de la collection : ouverte s'il y a un booster à ouvrir ou des cartes à retourner, fermée
    pendant l'attente du suivant. Sa clé suit cet état : le choix du joueur (replier, déplier) est gardé
    tant que l'état ne change pas, puis la section reprend son état par défaut.
    Booster d'écoute débloqué : deux onglets, « Horaires » et « Écoute »."""
    maintenant = datetime.now(timezone.utc)
    nombre, choix = boosters_du_jour_disponibles(joueur_id, cartes_du_jeu, maintenant)
    disponible = nombre > 0
    offerts = boosters_offerts(joueur_id) if cartes_du_jeu else []
    jauge = jauge_ecoute(joueur_id, maintenant) if cartes_du_jeu else None
    ecoute = jauge.disponibles if jauge else 0
    etat = "a_ouvrir" if disponible or offerts or ecoute else "ouvert" if st.session_state.get("booster") else "attente"
    titre = f"Boosters ({nombre + len(offerts) + ecoute})" if joueur_id else "Booster démo"
    with st.expander(titre, expanded=etat != "attente", key=f"boosters_{etat}"):
        with st.container(width=LARGEUR_BOOSTER):
            if jauge is not None and onglets_boosters(nombre + len(offerts), ecoute) == jeu.ECOUTE:
                contenu_ecoute(joueur_id, cartes_du_jeu, maintenant, jauge)
            else:
                contenu_boosters(joueur_id, cartes_du_jeu, maintenant, disponible, choix, offerts)


def contenu_ecoute(joueur_id: str, cartes_du_jeu: list, maintenant: datetime, jauge: jeu.JaugeEcoute) -> None:
    """Onglet « Écoute » : boosters prêts et réserve, paquet à déchirer ou cartes à retourner, puis la jauge
    des minutes vers le prochain booster."""
    booster = st.session_state.get("booster")
    affiche = booster if getattr(booster, "type_booster", None) == jeu.ECOUTE else None
    st.markdown(f"🎵 **Boosters d'écoute prêts : {jauge.disponibles} / {jauge.reserve}**")
    if affiche:
        cartes_du_booster(joueur_id)
        if jauge.disponibles and st.button(f"🎵 Ouvrir le booster d'écoute suivant ({jauge.disponibles})", type="primary"):
            st.session_state.pop("booster", None)
            st.rerun()
    elif jauge.disponibles:
        paquet_a_ouvrir(joueur_id, jeu.ECOUTE, cartes_du_jeu, maintenant, [])
    st.progress(min(1.0, jauge.minutes / jauge.minutes_par_booster),
                text=f"Prochain booster : {jauge.minutes} / {jauge.minutes_par_booster} min")
    if jauge.bloque == "reserve":
        st.caption("Réserve pleine : ouvrez un booster d'écoute pour que vos minutes comptent à nouveau.")
    elif jauge.bloque == "jour":
        st.caption(f"Plafond atteint pour aujourd'hui ({jauge.par_jour} boosters d'écoute) : vos minutes comptent à nouveau à minuit.")
    else:
        st.caption(f"Un booster toutes les {jauge.minutes_par_booster} min d'écoute, {jauge.par_jour} par jour au plus.")


def contenu_boosters(
    joueur_id: str | None, cartes_du_jeu: list, maintenant: datetime, disponible: bool, choix: str | None = None,
    offerts: list[int] | None = None,
) -> None:
    """Choix du booster horaire, paquet à ouvrir, cartes à retourner ou compte à rebours, et l'outil de
    debug de l'aperçu. `choix` : type du booster horaire déjà ouvert dans le créneau en cours.
    `offerts` : boosters offerts par l'administrateur, ouverts après le booster horaire, au même choix."""
    booster = st.session_state.get("booster")
    if getattr(booster, "type_booster", None) == jeu.ECOUTE:
        booster = None  # ses cartes sont dans l'onglet « Écoute »
    offerts = offerts or []
    # Booster offert : proposé quand le booster horaire est ouvert et qu'aucune carte n'est affichée.
    offert = offerts[0] if offerts and not disponible and not booster else None
    if disponible and joueur_id is None:
        stickers = composant_booster.donnees_stickers(demo.stickers_de_demo(REGLAGES, jeu.jour_de_jeu(maintenant, REGLAGES)))
        paquet_a_ouvrir(None, "demo", cartes_du_jeu, maintenant, stickers)
        return
    if disponible or offert is not None:
        if offert is not None:
            st.markdown(f"🎁 **Booster offert**{f' (encore {len(offerts) - 1} après celui-ci)' if len(offerts) > 1 else ''} : "
                        "il s'ajoute à votre booster horaire, choisissez son catalogue.")
        options = options_du_jour(joueur_id, cartes_du_jeu, maintenant)
        choisi = next((o for o in options if o["type"] == st.session_state.get("choix_booster") and o["disponible"]), None)
        if choisi is None:
            vue = hashlib.sha1(json.dumps([options, offert], sort_keys=True).encode()).hexdigest()[:12]
            if type_choisi := composant_booster.choix_boosters(options, vue):
                st.session_state["choix_booster"] = type_choisi
                st.rerun()
            return
        if st.button("← Changer de booster", type="tertiary"):
            st.session_state.pop("choix_booster", None)
            st.rerun()
        paquet_a_ouvrir(joueur_id, choisi["type"], cartes_du_jeu, maintenant, choisi["stickers"], offert)
        return

    if booster:
        cartes_du_booster(joueur_id)
        if joueur_id and offerts and st.button(f"🎁 Ouvrir un booster offert ({len(offerts)})", type="primary"):
            st.session_state.pop("booster", None)
            st.rerun()
        if joueur_id is None and cartes_du_jeu and st.button("Nouveau booster (démo)", type="tertiary"):
            st.session_state.pop("booster", None)
            st.rerun()
    elif joueur_id and cartes_du_jeu:
        prochain = prochain_booster_quotidien(maintenant, niveau_affiche(joueur_id), REGLAGES)
        secondes = (prochain - maintenant).total_seconds()
        presentation = PRESENTATION_BOOSTERS.get(choix or "", {})
        if composant_booster.paquet_vide(max(0, round(secondes)), presentation.get("titre", ""),
                                         presentation.get("theme", ""), presentation.get("logo", "🎴")):
            st.rerun()

    # Outil de debug temporaire, visible seulement dans l'aperçu (MODE_APERCU), pour l'administrateur s'il est désigné.
    # Il ouvre un booster du même type que le choix du créneau (catalogue commun s'il n'y en a pas encore).
    type_debug = choix if choix in jeu.TYPES_QUOTIDIENS else jeu.CATALOGUE_COMMUN
    if joueur_id and cartes_du_jeu and outils_de_test() and st.button("🛠️ Debug : ouvrir un autre booster"):
        try:
            garder_booster(ouvrir_booster_quotidien(
                depot(), joueur_id, cartes_du_jeu, REGLAGES, random.Random(), maintenant, ignorer_limite=True,
                entites=entites_du_catalogue(), type_booster=type_debug,
            ))
        except BoosterEnCours:
            st.warning("Un booster est déjà en cours d'ouverture.")
            return
        except CatalogueTropPetit as erreur:
            st.warning(message_catalogue_trop_petit(erreur.ecoutees, erreur.minimum))
            return
        demander_synchro_xp()
        premier_booster_ouvert(joueur_id)
        st.rerun()


GRILLE_COLLECTION = "mt-grille mt-collection"  # 4 colonnes sur téléphone, 8 sur ordinateur
# Onglets de « Ma collection » : nom court (téléphone) et rappel sous les filtres.
ONGLETS_COLLECTION = {
    collection.ONGLET_TOUTES: ("Toutes", ""),
    collection.ONGLET_CREATIONS: ("Créations", "cartes entrées dans le jeu grâce à vos écoutes"),
    collection.ONGLET_ECOUTES: ("Écoutes", "cartes que vous avez écoutées, créations comprises"),
    collection.ONGLET_BAC: ("Bac", "cartes que vous n'avez pas écoutées, venues de l'écoute des autres"),
}
CLE_BOUTONS_FILTRES = "boutons_filtres"  # clé du composant des trois lignes de filtres


def options_des_filtres() -> dict[str, list[str]]:
    """Clé de session → choix possibles ; le premier est le défaut (« tous », « toutes »)."""
    return {"filtre_type": collection.options_type(), "filtre_rarete": collection.options_rarete(REGLAGES),
            "filtre_palier": collection.options_palier(REGLAGES), "onglet_collection": list(collection.ONGLETS)}


def garder_les_filtres() -> None:
    """Recopiés à chaque affichage : sans cela, Streamlit oublie la valeur d'un widget (les onglets) dès
    qu'un écran (Compte) ne l'affiche pas. Une valeur devenue invalide (rareté retirée) revient au défaut."""
    for cle, options in options_des_filtres().items():
        st.session_state[cle] = collection.choix_valide(st.session_state.get(cle, options[0]), options)


def appliquer_le_filtre_touche() -> None:
    """Bouton de filtre touché : sa valeur remplace le choix de sa ligne, avant le nouvel affichage."""
    if (touche := composant_filtres.choix_touche(CLE_BOUTONS_FILTRES)) is None:
        return
    filtre, valeur = touche
    options = options_des_filtres()
    if filtre in options and filtre != "onglet_collection":
        st.session_state[filtre] = collection.choix_valide(valeur, options[filtre])


def filtres_collection() -> None:
    """Type, Rareté et Palier : trois lignes de boutons-icônes, chacune avec un seul choix à la fois."""
    etat = st.session_state
    composant_filtres.boutons_filtres(
        ligne_filtres_html("filtre_type", "Type", boutons_type(), etat["filtre_type"])
        + ligne_filtres_html("filtre_rarete", "Rareté", boutons_rarete(REGLAGES), etat["filtre_rarete"])
        + ligne_filtres_html("filtre_palier", "Palier de maîtrise", boutons_palier(REGLAGES), etat["filtre_palier"]),
        CLE_BOUTONS_FILTRES,
        appliquer_le_filtre_touche,
    )


def cartes_ecoutees(joueur_id: str) -> set[str]:
    """Cartes écoutées par le joueur (périmètre du booster « Mon catalogue »), lues une fois par affichage."""
    if "ecoutees" not in LECTURES:
        try:
            LECTURES["ecoutees"] = set(jeu.perimetre_mon_catalogue(
                depot(), joueur_id, catalogue(), entites_du_catalogue(), REGLAGES
            ))
        except Exception:  # noqa: BLE001 — base injoignable : l'indicateur d'état l'affiche déjà
            LECTURES["ecoutees"] = set()
    return LECTURES["ecoutees"]


def onglets_collection(nombres: dict[str, int]) -> None:
    """Sous les filtres : Toutes · Créations · Écoutes · Bac, avec le nombre de cartes possédées de
    chacun (filtres compris). Boutons côte à côte, même sur téléphone ; toujours un choisi."""
    st.segmented_control(
        "Cartes affichées", list(collection.ONGLETS), key="onglet_collection", required=True,
        format_func=lambda o: f"{ONGLETS_COLLECTION[o][0]} {nombre(nombres[o])}",
        label_visibility="collapsed", width="stretch",
    )


def filtres_actifs(type_carte: str, rarete: str) -> str:
    """« Albums, Épique » : rappelé dans le titre de « À obtenir », dont les filtres sont dans « Ma collection »."""
    actifs = [PLURIELS[type_carte]] if type_carte != collection.TOUS else []
    actifs += [LIBELLES[rarete]] if rarete != collection.TOUTES else []
    return ", ".join(actifs)


def texte_compteurs(compteurs: collection.Compteurs, palier: str, au_palier: int) -> str:
    """« Possédées : X / Y » (catalogue). Avec un palier choisi, seules les cartes possédées en ont un :
    « Au palier Or : X sur N possédées » (N : possédées qui passent Type et Rareté)."""
    if palier == collection.TOUS:
        return f"Possédées : {nombre(compteurs.possedees)} / {nombre(compteurs.total)}"
    nom = PALIERS[palier].split(" ", 1)[1]
    return f"Au palier {nom} : {nombre(au_palier)} sur {nombre(compteurs.possedees)} possédées"


def onglet_collection(v: parcours.Visibles) -> None:
    """Boosters en haut, puis « Ma collection » (avec les filtres Type, Rareté et Palier) et « À obtenir » (pas
    encore obtenues mais déjà écoutées), masquées. Chaque section n'apparaît qu'à son étape du parcours
    d'arrivée (`v`). Outils de test et « Toutes les cartes » sont dans l'onglet Administrateur."""
    if message := st.session_state.pop("import_message", None):
        st.success(message)
    if erreur := st.session_state.pop("import_erreur", None):
        st.warning(erreur)
    if message := st.session_state.pop("message_parcours", None):
        st.success(message)

    joueur_id = st.session_state["joueur_id"]
    cartes_du_jeu = catalogue()
    if v.boosters:
        if cartes_du_jeu:
            section_boosters(joueur_id, cartes_du_jeu)
        else:
            st.info(MESSAGE_CATALOGUE_VIDE)
    if v.ma_collection and not cartes_du_jeu:
        return

    possedees = collection_du_joueur(joueur_id)[0] if cartes_du_jeu else {}
    # Avant « Ma collection », pas de filtres à l'écran : « À obtenir » montre tout.
    type_carte, rarete, palier = (
        (st.session_state["filtre_type"], st.session_state["filtre_rarete"], st.session_state["filtre_palier"])
        if v.ma_collection else (collection.TOUS, collection.TOUTES, collection.TOUS)
    )
    # Le palier ne filtre que les cartes possédées : « À obtenir » n'en a pas (et n'en dévoile pas).
    choisies = collection.filtrer(cartes_du_jeu, type_carte, rarete, REGLAGES)
    cachees = collection.inconnues(choisies, possedees, maitrises_du_joueur(joueur_id), REGLAGES, "inconnue-")

    touchee = None
    if v.ma_collection:
        # Onglets : d'où viennent les cartes (créées, écoutées, catalogue commun).
        onglet = st.session_state["onglet_collection"]
        creees, ecoutees = collection.creees_par(entites_du_catalogue(), joueur_id), cartes_ecoutees(joueur_id)
        paliers = collection.paliers_atteints(possedees, maitrises_du_joueur(joueur_id), REGLAGES)
        mes_cartes = collection.possedees(
            collection.filtrer(choisies, collection.TOUS, collection.TOUTES, REGLAGES, palier, paliers), possedees, REGLAGES
        )
        nombres = {o: len(collection.dans_l_onglet(mes_cartes, o, creees, ecoutees)) for o in collection.ONGLETS}
        a_moi = collection.dans_l_onglet(mes_cartes, onglet, creees, ecoutees)
        dans_l_onglet = collection.dans_l_onglet(cartes_du_jeu, onglet, creees, ecoutees)
        compteurs = collection.compter(dans_l_onglet, possedees, type_carte, rarete, REGLAGES)
        # Clés fixes : l'état ouvert ou fermé est gardé même quand le nombre du titre change.
        with st.expander(f"Ma collection ({len(a_moi)})", expanded=True, key="possedees"):
            filtres_collection()
            onglets_collection(nombres)
            rappel_onglet = ONGLETS_COLLECTION[onglet][1]
            st.caption(f"{texte_compteurs(compteurs, palier, len(a_moi))}"
                       f"{f' · {rappel_onglet}' if rappel_onglet else ''}")
            if a_moi:
                touchee = afficher_cartes(a_moi, possedees, "grille_possedees", GRILLE_COLLECTION)
            else:
                st.caption("Aucune carte possédée dans cet onglet avec ces filtres." if rappel_onglet
                           else "Aucune carte possédée avec ces filtres.")
    rappel = filtres_actifs(type_carte, rarete)
    exemples = demo.exemples_a_obtenir(REGLAGES) if v.exemples and not cachees else []
    a_obtenir = None
    # Seule section avant la fin du parcours : ouverte (clé distincte, pour garder ensuite son état fermé).
    with st.expander(f"À obtenir{f' · {rappel}' if rappel else ''} ({len(cachees)})", expanded=not v.ma_collection,
                     key="inconnues" if v.ma_collection else "inconnues_parcours"):
        en_grand = st.container()  # la carte touchée pendant le parcours s'affiche ici, en grand
        if cachees:
            st.caption("Pas encore obtenues, mais vos écoutes leur ont déjà donné des points.")
            a_obtenir = afficher_cartes([], possedees, "grille_inconnues", GRILLE_COLLECTION, cachees)
        elif exemples:
            st.caption("Vos écoutes n'ont pas encore été récupérées : voici des cartes d'exemple. "
                       "Touchez-en une pour découvrir comment lire une carte.")
            a_obtenir = afficher_cartes([], {}, "grille_exemples", GRILLE_COLLECTION, exemples)
        else:
            st.caption("Écoutez de la musique : les cartes que vous faites progresser sans les avoir apparaîtront ici.")
    if a_obtenir and v.tutoriel:
        montrer_en_grand(en_grand, {i.carte_id: i for i in cachees + exemples}[a_obtenir])
        fenetre_explicative()
    else:
        touchee = a_obtenir or touchee
    if v.ma_collection:
        st.caption(f"À découvrir : {nombre(len(cartes_du_jeu))}")
    if v.aides:
        section_aides()
    if touchee:
        ouvrir_fiche(touchee, possedees)


def montrer_en_grand(zone, inconnue: collection.CarteInconnue) -> None:
    """Parcours d'arrivée : la carte touchée, en grand et masquée, sous la fenêtre explicative."""
    carte = inconnue.carte
    zone.markdown(f'<div class="mt-grille mt-seule">{carte_inconnue_html(inconnue, REGLAGES)}</div>', unsafe_allow_html=True)
    nature = "Carte d'exemple" if demo.est_exemple(inconnue.carte_id) else "Pas encore dans votre collection"
    zone.caption(f"{carte.categorie_label} · {LIBELLES[carte.rarete]} · {nature}")


def fermer_la_fenetre() -> None:
    """Fenêtre explicative fermée (bouton ou croix) : XP de tutoriel, une seule fois, et étape suivante.
    Le bandeau anime le « +N XP » à l'affichage suivant ; un message annonce le booster débloqué."""
    joueur_id = st.session_state.get("joueur_id")
    if joueur_id is None:
        return
    try:
        avant, apres = terminer_tutoriel(depot(), joueur_id, REGLAGES, datetime.now(timezone.utc))
    except Exception:  # noqa: BLE001 — base injoignable : la fenêtre se rouvrira au prochain toucher
        return
    niveau = progression.etat_niveau(apres, REGLAGES).niveau
    message = f"+{nombre(apres - avant)} XP : niveau {niveau} ! " if apres > avant else ""
    if deblocages.est_debloque("booster_quotidien", niveau, REGLAGES):
        message += ("🎉 Les boosters horaires sont débloqués : à chaque recharge, choisissez « Mon catalogue » ou "
                    "« Catalogue commun », en haut de la Collection, dans « Boosters ».")
    if message:
        st.session_state["message_parcours"] = message


@st.dialog("Comment lire une carte", on_dismiss=fermer_la_fenetre)
def fenetre_explicative() -> None:
    """Une carte fictive entièrement remplie, chaque élément annoté (`interface.carte_annotee_html`)."""
    FENETRE["ouverte"] = True
    exemple = demo.carte_exemple(REGLAGES)
    st.html(carte_annotee_html(exemple.carte, exemple.maitrise, exemple.progression, REGLAGES))
    if st.button("J'ai compris", type="primary", width="stretch", key="tutoriel_compris"):
        fermer_la_fenetre()
        st.rerun()


def section_aides() -> None:
    """Tout en bas de la collection, fermée : légende des raretés, détail d'une carte et paliers de maîtrise."""
    with st.expander("Aides", expanded=False, key="aides"):
        st.markdown("**Raretés** (contour et icône de la carte)")
        st.html(legende_raretes(REGLAGES["raretes"]["ordre"]))
        st.markdown("**Paliers de maîtrise** (couleur du nom de la carte)")
        st.html(legende_paliers(REGLAGES["maitrise"]["paliers"]))
        st.caption("Une carte pas encore obtenue a le nom gris-blanc, comme Vierge. La jauge montre le pourcentage "
                   "du chemin vers le palier suivant, dans sa couleur ; sur une carte pas encore obtenue, la part "
                   "déjà atteinte des points gardés.")
        st.caption("Touchez une carte pour voir son album, sa rareté, sa maîtrise et qui l'a tirée en premier.")
        st.markdown("**Points à atteindre**")
        st.markdown(aide_paliers(REGLAGES))


def toutes_les_cartes(cartes_du_jeu: list, possedees: dict, type_carte: str, rarete: str) -> str | None:
    """Outil de debug de l'administrateur (onglet Administrateur) : tout le catalogue, avec les noms, par type."""
    ordre = REGLAGES["raretes"]["ordre"]
    touchee = None
    with st.expander("Toutes les cartes (administrateur)", expanded=False, key="toutes_admin"):
        for categorie in CATEGORIES_DYNAMIQUES:
            if type_carte not in (collection.TOUS, categorie):
                continue
            choisies = sorted(
                collection.filtrer(cartes_du_jeu, categorie, rarete, REGLAGES),
                key=lambda c: (-ordre.index(c.rarete), c.nom),
            )
            if choisies:
                compteurs = collection.compter(cartes_du_jeu, possedees, categorie, rarete, REGLAGES)
                st.subheader(f"{REGLAGES['categories'][categorie]['label']} · {compteurs.possedees}/{compteurs.total}")
                touchee = afficher_cartes(
                    choisies, possedees, f"grille_toutes_{categorie}", GRILLE_COLLECTION
                ) or touchee
    return touchee


st.html(STYLE)  # styles de la grille des cartes, injectés une fois par page
if st.session_state.get("joueur_id") is None:
    # Visiteur (étape 0 du parcours) : ni bandeau ni navigation, seulement son écran.
    bandeau_erreur_base()
    ecran_visiteur(ce_qui_est_visible())
    ecrire_cookie_en_attente()
    st.stop()

annoncer_import()  # toast du dernier import automatique, s'il a apporté des écoutes
pseudo_par_defaut()
crediter_xp_restante()  # avant la synchro et le bandeau : XP des cartes jamais retournées
synchro_xp()  # avant le bandeau : il montre l'XP à jour
bandeau_joueur()
VISIBLES = ce_qui_est_visible()  # après la synchro : le niveau est à jour
# `ecran` est l'écran affiché ; l'onglet sélectionné le suit (aucun sur l'écran Compte).
# Le retour de Spotify et le bandeau changent `ecran` ; un appui sur un onglet aussi.
# Un écran disparu (l'ancien écran Booster est dans Collection) ou propre au visiteur mène à Collection.
ONGLETS_DU_JOUEUR = onglets_visibles(VISIBLES)
if st.session_state.get("ecran") not in (*ONGLETS_DU_JOUEUR, "compte"):
    st.session_state["ecran"] = "collection"
garder_les_filtres()


def changer_d_onglet() -> None:
    if choisi := st.session_state["onglet"]:  # None : second appui sur l'onglet actif, on ne change rien
        st.session_state["ecran"] = choisi


st.session_state["onglet"] = st.session_state["ecran"] if st.session_state["ecran"] in ONGLETS_DU_JOUEUR else None
st.segmented_control(
    "Navigation",
    list(ONGLETS_DU_JOUEUR),
    format_func=ONGLETS_DU_JOUEUR.get,
    key="onglet",
    on_change=changer_d_onglet,
    label_visibility="collapsed",
    width="stretch",
)
ecran = st.session_state["ecran"]
# Vrai au premier affichage d'un écran (pas aux clics suivants) : le profil anime son contour d'XP.
ARRIVEE = st.session_state.get("ecran_affiche") != ecran
st.session_state["ecran_affiche"] = ecran
if ecran != "admin":  # l'onglet Administrateur montre déjà l'état de la base
    bandeau_erreur_base()

if ecran == "collection":
    # Page large pour la collection seulement : 8 cartes par ligne sur ordinateur.
    st.set_page_config(layout="wide")
    onglet_collection(VISIBLES)
elif ecran == "amis":
    onglet_amis()
elif ecran == "admin":  # n'est dans ONGLETS_DU_JOUEUR que pour qui y a accès
    onglet_administration()
else:
    onglet_compte(ARRIVEE)

ecrire_cookie_en_attente()
retour_dans_l_onglet()
if conf_spotify:
    import_automatique(conf_spotify)  # après l'affichage : la page n'attend pas Spotify
# Fenêtres, une à la fois : explicative du parcours (dans l'écran), récapitulatif d'absence (après l'import,
# pour des chiffres complets), puis « Gain de niveau ».
annoncer_recapitulatif(conf_spotify)
annoncer_montee_de_niveau(ecran)
