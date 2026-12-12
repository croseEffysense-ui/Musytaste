"""Sections « Création de cartes » et « Journal des cartes créées » de l'onglet Administrateur.

Réservées à l'administrateur (vérifié aussi par la logique de jeu et par la base).
- L'interrupteur suspend la création de cartes à partir des écoutes : c'est le réglage
  `catalogue.creation_cartes_active`, enregistré comme les autres réglages du jeu (historique avec auteur et
  date, administrateur vérifié par la base). Les écoutes des cartes existantes comptent toujours.
- Le journal liste les cartes créées (date, créateur, type, nom, rareté), filtrées, la plus récente d'abord,
  par pages, avec les totaux par joueur et un export CSV.
"""

from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import streamlit as st

from interface import LIBELLES as NOMS_RARETES
from musytaste import admin, journal
from musytaste.admin import AccesRefuse, ReglagesRefuses
from musytaste.catalogue import CATEGORIES_DYNAMIQUES
from musytaste.jeu import creation_active

CHEMIN_CREATION = "catalogue.creation_cartes_active"
MIGRATION = "supabase/migrations/20261223090000_import_auto_admin.sql"
HISTORIQUE_LU = 200  # dernières modifications lues pour retrouver celle de l'interrupteur (affichage seulement)
PAGE = "admin_journal_page"
FILTRES = "admin_journal_filtres"
CSV = "admin_journal_csv"
TOUS = "__tous__"


def afficher(base, admin_connecte: str, admin_id: str, reglages: dict, defauts: dict, apres_enregistrement,
             cle_chiffrement_absente: bool = False) -> None:
    if not admin.est_admin(admin_connecte, admin_id):  # deuxième vérification : l'écran ne suffit pas à y entrer
        return
    if cle_chiffrement_absente:
        st.warning("Secret `SPOTIFY_CLE_CHIFFREMENT` absent ou invalide : l'accès Spotify des joueurs n'est pas "
                   "gardé et l'import automatique ne fonctionne pas (docs/SETUP.md, section 5).")
    fuseau = ZoneInfo(reglages["temps"]["fuseau_horaire"])
    interrupteur_creation(base, admin_connecte, admin_id, reglages, defauts, apres_enregistrement, fuseau)
    journal_des_creations(base, admin_connecte, admin_id, reglages, fuseau)


def derniere_bascule(base, fuseau: ZoneInfo) -> str | None:
    """« le 11/12 à 14:02 par Pseudo » : dernier changement de l'interrupteur, lu dans l'historique des réglages."""
    try:
        modification = next((m for m in base.historique_reglages(HISTORIQUE_LU) if m.chemin == CHEMIN_CREATION), None)
        if modification is None:
            return None
        auteur = base.pseudo_joueur(modification.auteur) if modification.auteur else None
    except Exception:  # noqa: BLE001 — base injoignable : rien à afficher
        return None
    quand = f"le {modification.moment.astimezone(fuseau):%d/%m à %H:%M}" if modification.moment else ""
    return f"{quand} par {auteur or 'joueur supprimé'}".strip()


def interrupteur_creation(base, admin_connecte: str, admin_id: str, reglages: dict, defauts: dict,
                          apres_enregistrement, fuseau: ZoneInfo) -> None:
    active = creation_active(reglages)
    st.subheader("Création de cartes")
    choix = st.toggle("Créer des cartes à partir des écoutes", value=active, key=f"admin_creation_{active}")
    if active:
        st.caption("Les écoutes des joueurs font entrer les artistes, albums et morceaux nouveaux dans le catalogue.")
    else:
        st.warning("Création suspendue : aucune nouvelle carte. Les écoutes des cartes existantes comptent "
                   "toujours pour la maîtrise ; celles de morceaux nouveaux sont ignorées. Les joueurs voient une "
                   "ligne discrète dans « Plateforme ».")
    if quand := derniere_bascule(base, fuseau):
        st.caption(f"Dernier changement {quand} (historique des réglages ci-dessous).")
    if choix == active:
        return
    try:
        admin.enregistrer(base, admin_connecte, admin_id, {CHEMIN_CREATION: choix}, defauts, datetime.now(timezone.utc))
    except (AccesRefuse, ReglagesRefuses) as refus:
        st.error(str(refus))
        return
    except Exception as erreur:  # noqa: BLE001 — base injoignable au moment d'écrire
        st.error(f"Rien n'a été enregistré : base injoignable ({type(erreur).__name__}).")
        return
    apres_enregistrement()
    st.rerun()


def _choix(libelle: str, options: dict[str, str], cle: str) -> str | None:
    """Liste déroulante avec « Tous » en tête ; rend la clé choisie, ou None pour « Tous »."""
    valeur = st.selectbox(libelle, [TOUS, *options], format_func=lambda o: "Tous" if o == TOUS else options[o],
                          key=cle)
    return None if valeur == TOUS else valeur


def filtres_du_journal(base, reglages: dict, fuseau: ZoneInfo) -> journal.Filtres:
    try:
        joueurs = {j.id: j.pseudo or j.nom or j.id for j in base.liste_joueurs()}
    except Exception:  # noqa: BLE001 — sans la liste, pas de filtre par joueur
        joueurs = {}
    colonnes = st.columns(3)
    with colonnes[0]:
        joueur = _choix("Joueur", joueurs, "admin_journal_joueur")
    with colonnes[1]:
        categorie = _choix("Type", {c: reglages["categories"][c]["label"] for c in CATEGORIES_DYNAMIQUES},
                           "admin_journal_type")
    with colonnes[2]:
        rarete = _choix("Rareté", {r: NOMS_RARETES[r] for r in reglages["raretes"]["ordre"]}, "admin_journal_rarete")
    periode = st.date_input("Période (facultative)", value=(), format="DD/MM/YYYY", key="admin_journal_periode")
    du = au = None
    if isinstance(periode, tuple) and periode:
        du = datetime.combine(periode[0], time.min, fuseau)
        fin = periode[1] if len(periode) > 1 else periode[0]
        au = datetime.combine(fin + timedelta(days=1), time.min, fuseau)  # jour de fin compris
    return journal.Filtres(joueur, categorie, rarete, du, au)


def journal_des_creations(base, admin_connecte: str, admin_id: str, reglages: dict, fuseau: ZoneInfo) -> None:
    with st.expander("Journal des cartes créées", expanded=False, key="admin_journal_creations"):
        filtres = filtres_du_journal(base, reglages, fuseau)
        if st.session_state.get(FILTRES) != filtres:  # filtres changés : retour à la première page
            st.session_state[FILTRES] = filtres
            st.session_state[PAGE] = 1
            st.session_state.pop(CSV, None)
        try:
            page, totaux = journal.page(base, admin_connecte, admin_id, filtres, st.session_state.get(PAGE, 1), reglages)
        except AccesRefuse as refus:
            st.error(str(refus))
            return
        except Exception as erreur:  # noqa: BLE001 — base injoignable : affiché ici, sans bloquer l'onglet
            st.error(f"Journal illisible ({type(erreur).__name__}). Migration à appliquer : `{MIGRATION}`.")
            return
        st.session_state[PAGE] = page.numero
        noms_categories = {c: reglages["categories"][c]["label"] for c in CATEGORIES_DYNAMIQUES}
        st.caption(f"{page.total} carte(s) créée(s) pour ces filtres.")
        if not page.creations:
            return
        st.dataframe(
            [
                {"Date": c.cree_le.astimezone(fuseau).strftime("%d/%m/%Y %H:%M") if c.cree_le else "",
                 "Créateur": c.createur or ("joueur supprimé" if c.createur_id is None else "?"),
                 "Type": noms_categories.get(c.categorie, c.categorie),
                 "Nom": c.nom,
                 "Rareté": NOMS_RARETES.get(c.rarete, c.rarete)}
                for c in page.creations
            ],
            hide_index=True,
            width="stretch",
        )
        precedente, position, suivante = st.columns([1, 2, 1])
        if precedente.button("◀", key="admin_journal_precedente", disabled=page.numero <= 1, width="stretch"):
            st.session_state[PAGE] = page.numero - 1
            st.rerun()
        position.caption(f"Page {page.numero} / {page.pages}")
        if suivante.button("▶", key="admin_journal_suivante", disabled=page.numero >= page.pages, width="stretch"):
            st.session_state[PAGE] = page.numero + 1
            st.rerun()

        st.markdown("**Totaux par joueur**")
        st.dataframe(
            [{"Joueur": t.createur or ("joueur supprimé" if t.createur_id is None else "?"), "Cartes créées": t.cartes}
             for t in totaux],
            hide_index=True,
            width="stretch",
        )

        if st.button("Préparer l'export CSV", key="admin_journal_preparer_csv"):
            try:
                st.session_state[CSV] = journal.export_csv(
                    base, admin_connecte, admin_id, filtres, reglages, fuseau, noms_categories, NOMS_RARETES,
                )
            except Exception as erreur:  # noqa: BLE001 — base injoignable au moment de lire
                st.error(f"Export impossible ({type(erreur).__name__}).")
        if export := st.session_state.get(CSV):
            texte, lignes = export
            maximum = reglages["administration"]["journal_export_max"]
            if lignes >= maximum and page.total > maximum:
                st.caption(f"Export limité aux {maximum} cartes les plus récentes.")
            st.download_button(f"Télécharger le CSV ({lignes} cartes)", texte.encode("utf-8-sig"),
                               file_name="cartes_creees.csv", mime="text/csv", key="admin_journal_csv")
