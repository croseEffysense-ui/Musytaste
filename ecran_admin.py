"""Écran « Réglages du jeu » : l'administrateur modifie en direct les chiffres du jeu et offre un
booster à tous les joueurs. (Pas de demandes de compte : les joueurs sont invités chez Spotify.)

Les formulaires sont générés à partir des réglages (musytaste.admin.champs) : un paramètre ajouté à
config/reglages.json apparaît ici sans changer ce fichier. Les changements restent dans un brouillon
(st.session_state) jusqu'à « Enregistrer » ; rien n'est écrit si une valeur est refusée.
"""

import json
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import streamlit as st

from musytaste import admin, jeu, resistance
from musytaste.admin import DEFAUT, AccesRefuse, Champ, ReglagesRefuses
from musytaste.reglages import appliquer
from musytaste.stats_joueur import est_table_de_paliers

BROUILLON = "admin_brouillon"
VERSION = "admin_version"  # change pour recréer les champs (annuler, valeur par défaut, garantie ajoutée)
HISTORIQUE_AFFICHE = 20    # dernières modifications montrées (affichage, pas une règle de jeu)


def texte_valeur(valeur) -> str:
    """Valeur lisible dans une légende ou l'historique."""
    if valeur is None:
        return "—"
    if isinstance(valeur, bool):
        return "oui" if valeur else "non"
    if isinstance(valeur, (int, float)):
        return f"{valeur:g}"
    if est_table_de_paliers(valeur):
        # Statistique du joueur : « niv. 1 : 5 · niv. 10 : 6 »
        return " · ".join(f"niv. {n} : {texte_valeur(v)}" for n, v in sorted(valeur.items(), key=lambda p: int(p[0])))
    if isinstance(valeur, dict) and valeur and all(isinstance(v, list) for v in valeur.values()):
        # Table des taps : « Commune 90/100 · Rare 40/70/100 … »
        noms = admin.charger_presentation()["noms"]
        return " · ".join(f"{noms.get(r, r)} {'/'.join(texte_valeur(c) for c in ligne)}" for r, ligne in valeur.items())
    if isinstance(valeur, list) and valeur and all(isinstance(v, dict) for v in valeur):
        return f"{len(valeur)} garantie(s)"
    if isinstance(valeur, list):
        return " / ".join(texte_valeur(v) for v in valeur)
    if isinstance(valeur, str):
        return valeur
    return json.dumps(valeur, ensure_ascii=False)


def _propre(valeur):
    """5.0 → 5 : garde les entiers entiers dans la base et l'historique."""
    if isinstance(valeur, float) and valeur.is_integer():
        return int(valeur)
    if isinstance(valeur, list):
        return [_propre(v) for v in valeur]
    if isinstance(valeur, dict):
        return {k: _propre(v) for k, v in valeur.items()}
    return valeur


def _cle(champ: Champ, suffixe: str = "") -> str:
    return f"admin:{champ.chemin}:{suffixe}:{st.session_state[VERSION]}"


def _nombre(champ: Champ, libelle: str, valeur, cle: str, desactive: bool = False):
    if champ.decimal:
        return st.number_input(
            libelle, value=float(valeur), step=0.1, format="%g", key=cle, disabled=desactive,
            min_value=None if champ.min is None else float(champ.min),
            max_value=None if champ.max is None else float(champ.max),
        )
    return st.number_input(
        libelle, value=int(valeur), step=1, key=cle, disabled=desactive,
        min_value=None if champ.min is None else int(champ.min),
        max_value=None if champ.max is None else int(champ.max),
    )


def _garanties(champ: Champ, valeur: list, reglages: dict) -> list:
    """Un bloc par garantie : taux propres par rareté (total 100 %), ou taux standard."""
    ordre = reglages["raretes"]["ordre"]
    presentation = admin.charger_presentation()
    nouveaux = []
    for i, garantie in enumerate(valeur):
        with st.container(border=True):
            standard = st.toggle(
                f"Garantie {i + 1} : taux standard", value=garantie.get("taux") == "standard",
                key=_cle(champ, f"{i}:standard"),
            )
            if standard:
                nouveaux.append({"taux": "standard"})
                continue
            depart = reglages["raretes"]["taux_standard"] if garantie.get("taux") == "standard" else garantie["taux"]
            taux = {}
            for rarete in ordre:
                t = st.number_input(
                    f"{presentation['noms'].get(rarete, rarete)} (%)", value=float(depart.get(rarete, 0)),
                    min_value=0.0, max_value=100.0, step=0.5, format="%g", key=_cle(champ, f"{i}:{rarete}"),
                )
                if t:
                    taux[rarete] = _propre(t)
            total = sum(taux.values())
            (st.caption if abs(total - 100) < 1e-6 else st.error)(f"Total : {total:g} %")
            nouveaux.append({"taux": taux})
    with st.container(horizontal=True):
        if st.button("＋ Garantie", key=_cle(champ, "ajouter"), disabled=champ.max is not None and len(valeur) >= champ.max):
            st.session_state[BROUILLON][champ.chemin] = nouveaux + [{"taux": dict(reglages["raretes"]["taux_standard"])}]
            st.session_state[VERSION] += 1
            st.rerun()
        if st.button("− Dernière garantie", key=_cle(champ, "retirer"),
                     disabled=len(valeur) <= (champ.min if champ.min is not None else 0)):
            st.session_state[BROUILLON][champ.chemin] = nouveaux[:-1]
            st.session_state[VERSION] += 1
            st.rerun()
    return nouveaux


def _taps(champ: Champ, valeur: dict, reglages: dict) -> dict:
    """Tableau raretés × taps (cases de 0 à 100 %), boutons pour ajouter ou retirer la dernière colonne,
    et sous le tableau le nombre de taps minimum, moyen et maximum de chaque rareté."""
    import pandas as pd  # installé avec Streamlit

    ordre, noms = reglages["raretes"]["ordre"], admin.charger_presentation()["noms"]
    colonnes = max((len(ligne) for ligne in valeur.values()), default=1)
    # Une rareté absente de la valeur (ajoutée au fichier depuis) arrive avec une seule colonne à 100 %.
    lignes = {r: list(valeur.get(r, [100])) for r in ordre}
    lignes = {r: ligne + [100] * (colonnes - len(ligne)) for r, ligne in lignes.items()}
    titres = [f"Tap {n}" for n in range(1, colonnes + 1)]
    tableau = pd.DataFrame([lignes[r] for r in ordre], index=[noms.get(r, r) for r in ordre], columns=titres)
    saisi = st.data_editor(
        tableau, key=_cle(champ, "tableau"), width="stretch",
        column_config={t: st.column_config.NumberColumn(t, min_value=0, max_value=100, step=1, format="%g %%")
                       for t in titres},
    )
    nouvelle = {r: [_propre(float(v)) for v in saisi.iloc[i].tolist()] for i, r in enumerate(ordre)}
    erreurs = resistance.erreurs_table(nouvelle, ordre, noms)
    if erreurs:
        st.error("\n".join(f"- {e}" for e in erreurs))
    else:
        st.caption(" · ".join(
            f"{noms.get(r, r)} : {mini}–{maxi} taps, {moyenne:.1f} en moyenne".replace(".", ",")
            for r in ordre for mini, moyenne, maxi in [resistance.resume(nouvelle[r])]
        ) + ". Les cases après un premier 100 % ne servent pas.")
    with st.container(horizontal=True):
        if st.button("＋ Tap", key=_cle(champ, "ajouter"), disabled=champ.max is not None and colonnes >= champ.max,
                     help="Ajoute à droite une colonne à 100 % ; baissez ensuite l'avant-dernière pour qu'une carte puisse résister un tap de plus."):
            st.session_state[BROUILLON][champ.chemin] = {r: ligne + [100] for r, ligne in nouvelle.items()}
            st.session_state[VERSION] += 1
            st.rerun()
        if st.button("− Dernier tap", key=_cle(champ, "retirer"), disabled=colonnes <= (champ.min or 1),
                     help="Retire la dernière colonne ; la nouvelle dernière colonne doit valoir 100 %."):
            st.session_state[BROUILLON][champ.chemin] = {r: ligne[:-1] for r, ligne in nouvelle.items()}
            st.session_state[VERSION] += 1
            st.rerun()
    return nouvelle


def _paliers(champ: Champ, valeur: dict) -> dict:
    """Statistique du joueur : tableau niveau → valeur, lignes ajoutées ou retirées directement dans le
    tableau. Rend la table triée par niveau ; une ligne incomplète est ignorée."""
    import pandas as pd  # installé avec Streamlit

    tableau = pd.DataFrame(
        [{"Niveau": int(n), "Valeur": v} for n, v in sorted(valeur.items(), key=lambda p: int(p[0]))]
    )
    saisi = st.data_editor(
        tableau, key=_cle(champ, "paliers"), width="stretch", num_rows="dynamic", hide_index=True,
        column_config={
            "Niveau": st.column_config.NumberColumn("À partir du niveau", min_value=1, step=1, format="%d"),
            "Valeur": st.column_config.NumberColumn(
                "Valeur", min_value=champ.min, max_value=champ.max, step=None if champ.decimal else 1, format="%g"),
        },
    )
    nouvelle = {}
    for niveau, v in zip(saisi["Niveau"].tolist(), saisi["Valeur"].tolist()):
        if pd.isna(niveau) or pd.isna(v):
            continue
        nouvelle[str(int(niveau))] = _propre(float(v))
    return dict(sorted(nouvelle.items(), key=lambda p: int(p[0])))


def _saisie(champ: Champ, valeur, reglages: dict):
    """Le champ de saisie adapté au genre du réglage ; rend la valeur saisie."""
    if champ.genre == "nombre":
        return _nombre(champ, champ.libelle, valeur, _cle(champ), champ.lecture_seule)
    if champ.genre == "booleen":
        return st.toggle(champ.libelle, value=valeur, key=_cle(champ))
    if champ.genre == "texte":
        return st.text_input(champ.libelle, value=valeur, key=_cle(champ))
    if champ.genre == "choix":
        noms = admin.charger_presentation()["noms"]
        options = list(champ.choix)
        return st.selectbox(champ.libelle, options, index=options.index(valeur) if valeur in options else 0,
                            format_func=lambda o: noms.get(o, o), key=_cle(champ))
    if champ.genre == "liste":
        st.markdown(f"**{champ.libelle}**")
        return [_nombre(champ, element, v, _cle(champ, str(i))) for i, (element, v) in enumerate(zip(champ.elements, valeur))]
    st.markdown(f"**{champ.libelle}**")
    if champ.genre == "taps":
        return _taps(champ, valeur, reglages)
    if champ.genre == "paliers":
        return _paliers(champ, valeur)
    return _garanties(champ, valeur, reglages)


def _champ(champ: Champ, actuelle, brouillon: dict, reglages: dict) -> None:
    """Saisie, valeur par défaut et état (modifié, non enregistré) d'un réglage."""
    en_cours = brouillon.get(champ.chemin, actuelle)
    affichee = champ.defaut if en_cours == DEFAUT else en_cours
    saisie = _propre(_saisie(champ, affichee, reglages))
    if not champ.lecture_seule:
        if saisie != actuelle:
            brouillon[champ.chemin] = saisie
        else:
            brouillon.pop(champ.chemin, None)
    if champ.chemin in brouillon:
        etat = "🟡 Non enregistré"
    elif actuelle != champ.defaut:
        etat = "🟠 Modifié"
    else:
        etat = "Valeur par défaut"
    defaut = "" if etat == "Valeur par défaut" else f" · défaut : {texte_valeur(champ.defaut)}"
    with st.container(horizontal=True, vertical_alignment="center"):
        st.caption(f"{etat}{defaut}" + (f" · {champ.aide}" if champ.aide else ""))
        if not champ.lecture_seule and brouillon.get(champ.chemin, actuelle) != champ.defaut:
            if st.button("↺", key=_cle(champ, "defaut"), help="Revenir à la valeur par défaut", type="tertiary"):
                brouillon[champ.chemin] = DEFAUT
                st.session_state[VERSION] += 1
                st.rerun()


def _historique(depot, liste: list[Champ], fuseau: str) -> None:
    st.subheader("Dernières modifications")
    try:
        historique = depot.historique_reglages(HISTORIQUE_AFFICHE)
    except Exception:  # noqa: BLE001 — base injoignable : déjà signalé plus haut
        st.caption("Historique illisible pour l'instant.")
        return
    if not historique:
        st.caption("Aucune modification pour l'instant.")
        return
    libelles = {c.chemin: f"{c.groupe} › {c.libelle}" if c.groupe else c.libelle for c in liste}
    pseudos: dict = {}
    for m in historique:
        if m.auteur not in pseudos:
            try:
                pseudos[m.auteur] = depot.pseudo_joueur(m.auteur) if m.auteur else None
            except Exception:  # noqa: BLE001
                pseudos[m.auteur] = None
        quand = f"{m.moment.astimezone(ZoneInfo(fuseau)):%d/%m %H:%M}" if m.moment else ""
        retour = " (valeur par défaut)" if m.retour_au_defaut else ""
        st.caption(
            f"{quand} · {pseudos[m.auteur] or 'inconnu'} · **{libelles.get(m.chemin, m.chemin)}** : "
            f"{texte_valeur(m.ancienne)} → {texte_valeur(m.nouvelle)}{retour}"
        )


URL_TABLEAU_DE_BORD_SPOTIFY = "https://developer.spotify.com/dashboard"


def inviter_un_joueur() -> None:
    """Rappel : un joueur est invité chez Spotify, pas dans l'app (pas de demande de compte)."""
    with st.expander("Inviter un joueur", key="admin_inviter"):
        st.caption(
            "Ajoutez son compte dans le tableau de bord Spotify (votre app → User Management : nom complet et "
            "e-mail exact du compte Spotify ; 5 comptes au plus en mode développement). Il touche ensuite "
            "« Relier mon compte Spotify » dans l'app, depuis n'importe quel appareil : son compte joueur est "
            "créé à sa première connexion."
        )
        st.link_button("Ouvrir le tableau de bord Spotify", URL_TABLEAU_DE_BORD_SPOTIFY, icon=":material/open_in_new:")


def boosters_offerts(depot, joueur_id: str, admin_id: str, fuseau: str) -> None:
    """Offre un booster horaire de plus à chaque joueur inscrit, après confirmation, et montre les derniers dons."""
    try:
        offres = depot.offres(HISTORIQUE_AFFICHE)
    except Exception as erreur:  # noqa: BLE001 — sans la base (ou sans sa migration), rien à offrir
        st.error(f"Boosters offerts indisponibles : base injoignable ou pas à jour ({type(erreur).__name__}).")
        return
    with st.expander("Offrir un booster à tous", key="admin_offrir"):
        st.caption(
            "Chaque joueur inscrit reçoit un booster horaire de plus (« Mon catalogue » ou « Catalogue commun », "
            "à son choix), à ouvrir quand il veut. Son booster horaire et son compte à rebours ne changent pas."
        )
        if not st.session_state.get("admin_offrir_confirmer"):
            if st.button("🎁 Offrir un booster à tous les joueurs", key="admin_offrir_bouton", width="stretch"):
                st.session_state["admin_offrir_confirmer"] = True
                st.rerun()
        else:
            st.warning("Offrir un booster à tous les joueurs ? Cela ne s'annule pas.")
            with st.container(horizontal=True):
                if st.button("Confirmer", key="admin_offrir_confirmer_oui", type="primary"):
                    st.session_state.pop("admin_offrir_confirmer", None)
                    try:
                        nombre = jeu.offrir_booster_a_tous(depot, joueur_id, admin_id, datetime.now(timezone.utc))
                    except AccesRefuse as refus:
                        st.error(str(refus))
                        return
                    st.session_state["admin_message"] = f"Booster offert à {nombre} joueur{'s' if nombre > 1 else ''}."
                    st.rerun()
                if st.button("Annuler", key="admin_offrir_confirmer_non"):
                    st.session_state.pop("admin_offrir_confirmer", None)
                    st.rerun()
        for offre in offres:
            st.caption(f"{offre.offert_le.astimezone(ZoneInfo(fuseau)):%d/%m %H:%M} · offert à {offre.joueurs} "
                       f"joueur{'s' if offre.joueurs > 1 else ''} · ouvert par {offre.ouverts}")


def afficher(
    depot, joueur_id: str, admin_id: str, defauts: dict, alerte: str | None, apres_enregistrement, memoire: bool = False
) -> None:
    """L'écran entier. `apres_enregistrement` : vide le cache des réglages de l'app ;
    `memoire` : base non configurée, les valeurs modifiées seront perdues au redémarrage."""
    st.session_state.setdefault(BROUILLON, {})
    st.session_state.setdefault(VERSION, 0)
    brouillon: dict = st.session_state[BROUILLON]
    st.header("Réglages du jeu")  # section de l'onglet Administrateur
    if not admin.est_admin(joueur_id, admin_id):  # deuxième vérification : l'écran ne suffit pas à y entrer
        st.error("Réservé à l'administrateur.")
        return
    # Message de succès (« admin_message ») : affiché en haut de l'onglet Administrateur (app.py).
    # « Inviter un joueur » et « Offrir un booster à tous » sont dans la section Joueurs (app.py).
    if memoire:
        st.warning("Base non configurée : les réglages modifiés seront perdus au redémarrage de l'app.")
    if alerte:
        st.warning(alerte)
    try:
        actuelles = depot.reglages_modifies()
    except Exception as erreur:  # noqa: BLE001 — sans la base, on ne peut rien modifier
        st.error(f"Base injoignable ({type(erreur).__name__}) : le jeu utilise reglages.json, rien n'est modifiable.")
        return

    liste = admin.champs(defauts)
    reglages, _ = appliquer(defauts, {c: v for c, v in actuelles.items() if c in {x.chemin for x in liste}})
    st.info(
        f"{len(actuelles)} valeur(s) modifiée(s) par rapport à reglages.json. Les simulations (pytest) ne sont pas "
        "relancées à l'enregistrement : seules les règles de cohérence sont vérifiées."
    )
    if inconnues := sorted(set(actuelles) - {c.chemin for c in liste}):
        st.warning(f"Valeurs ignorées, leur réglage n'existe plus : {', '.join(inconnues)}. "
                   "« Tout remettre par défaut » les efface.")

    titres = admin.sections(liste)
    modifiees = {t: sum(1 for c in liste if c.section == t and (c.chemin in actuelles or c.chemin in brouillon))
                 for t, _ in titres}
    if resume := " · ".join(f"{t} ({n})" for t, n in modifiees.items() if n):
        st.caption(f"Sections modifiées : {resume}")
    # Un onglet par section. Libellés fixes : un compteur dans un libellé changerait l'onglet à chaque saisie.
    # `on_change="rerun"` : seul l'onglet ouvert affiche ses champs (mêmes widgets qu'avec l'ancien menu).
    onglets = st.tabs([t for t, _ in titres], key="admin_section", on_change="rerun")
    for (section, aide), onglet in zip(titres, onglets):
        if not onglet.open:
            continue
        with onglet:
            if aide:
                st.caption(aide)
            du_groupe = None
            for champ in (c for c in liste if c.section == section):
                if champ.groupe and champ.groupe != du_groupe:
                    st.markdown(f"##### {champ.groupe}")
                du_groupe = champ.groupe
                _champ(champ, actuelles.get(champ.chemin, champ.defaut), brouillon, reglages)

            if st.button("↺ Remettre la section par défaut", key="admin_defaut_section", width="stretch"):
                for c in liste:
                    if c.section == section and (c.chemin in actuelles or c.chemin in brouillon):
                        brouillon[c.chemin] = DEFAUT
                st.session_state[VERSION] += 1
                st.rerun()

    st.divider()
    en_attente = admin.modifications(defauts, actuelles, brouillon)
    if st.button(f"Enregistrer ({len(en_attente)})", type="primary", key="admin_enregistrer",
                 disabled=not en_attente, width="stretch"):
        try:
            faites = admin.enregistrer(depot, joueur_id, admin_id, brouillon, defauts, datetime.now(timezone.utc))
        except ReglagesRefuses as refus:
            st.error("Rien n'a été enregistré :\n" + "\n".join(f"- {r}" for r in refus.raisons))
        except AccesRefuse as refus:
            st.error(str(refus))
        except Exception as erreur:  # noqa: BLE001 — base injoignable au moment d'écrire
            st.error(f"Rien n'a été enregistré : base injoignable ({type(erreur).__name__}).")
        else:
            brouillon.clear()
            st.session_state[VERSION] += 1
            st.session_state["admin_message"] = f"{len(faites)} réglage(s) enregistré(s), appliqué(s) tout de suite."
            apres_enregistrement()
            st.rerun()
    if st.button("Annuler les modifications en cours", key="admin_annuler", disabled=not brouillon, width="stretch"):
        brouillon.clear()
        st.session_state[VERSION] += 1
        st.rerun()
    if st.button("Tout remettre par défaut", key="admin_defaut_tout", disabled=not actuelles, width="stretch"):
        brouillon.clear()
        brouillon.update({chemin: DEFAUT for chemin in actuelles})
        st.session_state[VERSION] += 1
        st.rerun()
    st.caption("Les retours aux valeurs par défaut s'appliquent eux aussi en appuyant sur « Enregistrer ».")

    st.divider()
    _historique(depot, liste, reglages["temps"]["fuseau_horaire"])
