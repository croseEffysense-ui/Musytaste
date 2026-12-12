"""Sections « Joueurs » et « Journal d'XP » de l'onglet Administrateur : tableau des joueurs, booster offert à
un joueur, rappels Spotify, suppression d'un joueur, et gains d'XP du joueur choisi.

Réservée à l'administrateur (vérifié aussi par la logique de jeu et par la base). La suppression suit les
mêmes règles que « Supprimer mon compte » (section 7.3 du document de conception).
Rappels : après une suppression, l'administrateur retire le compte de la liste des utilisateurs autorisés
chez Spotify (mode développement). Rien n'est gardé sur le joueur supprimé : il suffit de chercher, dans la
liste Spotify, la personne absente du tableau.
"""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import streamlit as st

from interface import echapper_markdown, effets_suppression
from musytaste import jeu, progression, suppression
from musytaste.admin import AccesRefuse
from musytaste.depot import BoosterEnCours, FicheJoueur
from musytaste.suppression import CompteAdministrateur, ConfirmationIncorrecte, JoueurInconnu

MESSAGE = "admin_joueurs_message"
CHOIX = "admin_joueur_a_supprimer"
CHOIX_DON = "admin_joueur_a_gater"
CHOIX_JOURNAL = "admin_joueur_journal_xp"
JOURNAL_AFFICHE = 100  # derniers gains montrés (affichage, pas une règle de jeu)
SOURCES_XP = {
    "booster_quotidien": "booster horaire",
    "nouvelle_carte": "nouvelle carte",
    "palier_maitrise": "palier de maîtrise",
    "tutoriel": "découverte d'une carte",
    "apercu": "outil de test",
}
MIGRATION = "supabase/migrations/20261220090000_suppression_compte.sql"
MIGRATION_DON = "supabase/migrations/20261221090000_booster_offert_a_un_joueur.sql"
MIGRATION_SUIVI = "supabase/migrations/20261222090000_suivi_des_joueurs.sql"


def afficher(base, admin_connecte: str, admin_id: str, reglages: dict, apres_la_liste=None) -> None:
    """Section « Joueurs » : liste des joueurs, puis `apres_la_liste` (« Offrir un booster à tous »), puis journal d'XP."""
    apres_la_liste = apres_la_liste or (lambda: None)
    fuseau = ZoneInfo(reglages["temps"]["fuseau_horaire"])
    if message := st.session_state.pop(MESSAGE, None):
        st.success(message)
    try:
        joueurs = base.liste_joueurs()
    except Exception as erreur:  # noqa: BLE001 — base injoignable : affiché ici, sans bloquer l'onglet
        st.error(f"Liste des joueurs illisible ({erreur}). Migration à appliquer : `{MIGRATION_SUIVI}`.")
        apres_la_liste()
        return
    with st.expander(f"Liste des joueurs ({len(joueurs)})", expanded=False, key="joueurs_admin"):
        rappels(base, admin_connecte, fuseau)
        tableau(joueurs, reglages, fuseau)
        offrir_un_booster(base, admin_connecte, admin_id, joueurs)
        supprimer_un_joueur(base, admin_connecte, admin_id, [j for j in joueurs if j.id != admin_connecte])
    apres_la_liste()
    journal_xp(base, joueurs, fuseau)


def journal_xp(base, joueurs: list[FicheJoueur], fuseau: ZoneInfo) -> None:
    """Gains d'XP du joueur choisi, du plus récent au plus ancien."""
    if not joueurs:
        return
    with st.expander("Journal d'XP", expanded=False, key="journal_xp_admin"):
        par_id = {j.id: j for j in joueurs}
        choisi = st.selectbox("Joueur", list(par_id), format_func=lambda i: libelle(par_id[i]),
                              index=None, placeholder="Choisir un joueur", key=CHOIX_JOURNAL)
        if choisi is None:
            return
        try:
            journal = base.journal_xp(choisi)
        except Exception as erreur:  # noqa: BLE001 — base injoignable : affiché ici, sans bloquer l'onglet
            st.error(f"Journal d'XP illisible ({erreur}).")
            return
        if not journal:
            st.caption("Aucun gain d'XP pour ce joueur.")
            return
        st.caption(f"{len(journal)} gain(s) · {sum(g.montant for g, _ in journal)} XP au total"
                   + (f" · {JOURNAL_AFFICHE} derniers affichés" if len(journal) > JOURNAL_AFFICHE else ""))
        st.dataframe(
            [
                {"Date": moment.astimezone(fuseau).strftime("%d/%m/%Y %H:%M"),
                 "XP": f"{'+' if gain.montant > 0 else ''}{gain.montant}",
                 "Source": SOURCES_XP.get(gain.source, gain.source)}
                for gain, moment in reversed(journal[-JOURNAL_AFFICHE:])
            ],
            hide_index=True,
            width="stretch",
        )


def rappels(base, admin_connecte: str, fuseau: ZoneInfo) -> None:
    """Comptes supprimés à retirer chez Spotify : seulement leurs dates."""
    try:
        dates = base.rappels_suppression()
    except Exception:  # noqa: BLE001 — table absente tant que la migration n'est pas appliquée
        st.caption(f"Rappels indisponibles : appliquez la migration `{MIGRATION}` (docs/SETUP.md, section 7).")
        return
    if not dates:
        return
    quand = ", ".join(f"{d.astimezone(fuseau):%d/%m}" for d in dates)
    seul = len(dates) == 1
    st.warning(
        f"{'1 compte supprimé' if seul else f'{len(dates)} comptes supprimés'} ({quand}) : "
        f"retirez-{'le' if seul else 'les'} de la liste des utilisateurs autorisés du tableau de bord Spotify "
        f"(User Management). {'C’est la personne' if seul else 'Ce sont les personnes'} de cette liste "
        f"qui {'n’apparaît' if seul else 'n’apparaissent'} plus dans le tableau ci-dessous."
    )
    if st.button("C'est fait", key="rappels_faits"):
        try:
            base.effacer_rappels_suppression(admin_connecte)
        except AccesRefuse as refus:
            st.error(str(refus))
            return
        st.rerun()


def tableau(joueurs: list[FicheJoueur], reglages: dict, fuseau: ZoneInfo) -> None:
    if not joueurs:
        st.caption("Aucun joueur inscrit.")
        return
    st.dataframe(
        [
            {
                "Pseudo": j.pseudo or "—",
                "Nom Spotify": j.nom or "—",
                "Niveau": progression.etat_niveau(j.xp, reglages).niveau,
                "Cartes": j.cartes,
                "Créées": j.cartes_creees,
                "Boosters ouverts": j.boosters_ouverts,
                "Dernière connexion": (
                    f"{j.derniere_connexion.astimezone(fuseau):%d/%m/%Y %H:%M}" if j.derniere_connexion else "—"
                ),
                "Inscrit le": f"{j.inscrit_le.astimezone(fuseau):%d/%m/%Y}" if j.inscrit_le else "—",
            }
            for j in joueurs
        ],
        hide_index=True,
        width="stretch",
    )


def offrir_un_booster(base, admin_connecte: str, admin_id: str, joueurs: list[FicheJoueur]) -> None:
    """Un booster offert à un seul joueur : il l'ouvre quand il veut, comme un booster offert à tous (section 4.1)."""
    if not joueurs:
        return
    st.markdown("**🎁 Offrir un booster à un joueur**")
    par_id = {j.id: j for j in joueurs}
    choisi = st.selectbox("Joueur qui reçoit le booster", list(par_id), format_func=lambda i: libelle(par_id[i]),
                          index=None, placeholder="Choisir un joueur", key=CHOIX_DON)
    if not st.button("🎁 Offrir un booster", key="admin_offrir_un", disabled=choisi is None):
        return
    try:
        jeu.offrir_booster(base, admin_connecte, choisi, admin_id, datetime.now(timezone.utc))
    except (AccesRefuse, JoueurInconnu) as refus:
        st.error(f"{refus} Aucun booster offert.")
        return
    except Exception as erreur:  # noqa: BLE001 — base injoignable ou migration pas encore appliquée
        st.error(f"Booster non offert ({erreur}). Migration à appliquer : `{MIGRATION_DON}`.")
        return
    st.session_state[MESSAGE] = (
        f"🎁 Booster offert à « {echapper_markdown(libelle(par_id[choisi]))} » : il le trouvera dans sa section "
        "Boosters, à ouvrir quand il veut."
    )
    st.rerun()


def libelle(joueur: FicheJoueur) -> str:
    return " · ".join(x for x in (joueur.pseudo or "(sans pseudo)", joueur.nom) if x)


def supprimer_un_joueur(base, admin_connecte: str, admin_id: str, candidats: list[FicheJoueur]) -> None:
    """Choix du joueur, puis la même confirmation que pour « Supprimer mon compte ». L'administrateur
    n'est pas proposé : son propre compte ne peut pas être supprimé."""
    with st.container(border=True, key="zone_danger_admin"):
        st.markdown("**⚠️ Zone danger · Supprimer un joueur**")
        if not candidats:
            st.caption("Aucun autre joueur à supprimer.")
            return
        par_id = {j.id: j for j in candidats}
        choisi = st.selectbox("Joueur à supprimer", list(par_id), format_func=lambda i: libelle(par_id[i]),
                              index=None, placeholder="Choisir un joueur", key=CHOIX)
        if choisi is None:
            return
        joueur = par_id[choisi]
        st.markdown(effets_suppression("son"))
        attendu = suppression.texte_de_confirmation(joueur.pseudo)
        with st.form("suppression_admin_confirmer", clear_on_submit=True):
            tape = st.text_input(f"Pour confirmer, tapez le pseudo du joueur : **{echapper_markdown(attendu)}**")
            confirme = st.form_submit_button("Supprimer définitivement ce joueur", type="primary")
        if confirme:
            supprimer(base, admin_connecte, admin_id, joueur, tape)


def supprimer(base, admin_connecte: str, admin_id: str, joueur: FicheJoueur, tape: str) -> None:
    try:
        bilan = jeu.supprimer_un_joueur(base, admin_connecte, joueur.id, tape, admin_id, datetime.now(timezone.utc))
    except ConfirmationIncorrecte:
        st.error("Le texte tapé ne correspond pas au pseudo du joueur : rien n'a été supprimé.")
        return
    except (AccesRefuse, CompteAdministrateur, BoosterEnCours, JoueurInconnu) as refus:
        st.error(f"{refus} Rien n'a été supprimé.")
        return
    except Exception as erreur:  # noqa: BLE001 — base injoignable ou migration pas encore appliquée
        st.error(f"Suppression impossible : rien n'a été supprimé ({erreur}). Migration à appliquer : `{MIGRATION}`.")
        return
    st.session_state.pop(CHOIX, None)
    st.session_state[MESSAGE] = (
        f"« {echapper_markdown(libelle(joueur))} » supprimé : {bilan.cartes_retirees} carte(s) retirée(s) du catalogue, "
        f"{bilan.cartes_gardees} gardée(s) et anonymisée(s). Retirez-le maintenant de la liste Spotify "
        "(rappel dans la section Joueurs)."
    )
    st.rerun()
