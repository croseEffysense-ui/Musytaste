"""Fonctionnalités débloquées par niveau (section 6.3 du document de conception) : `musytaste.deblocages`,
table `progression.deblocages`, vérification dans la logique de jeu, articulation avec le parcours
d'arrivée, écran d'administration et accord avec la documentation."""

import copy
import random
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest

from musytaste import admin, coherence, jeu, parcours, progression
from musytaste.deblocages import (
    Deblocage,
    FonctionnaliteInconnue,
    NiveauInsuffisant,
    est_debloque,
    etat_deblocages,
    exiger,
    niveau_requis,
    nouveaux_deblocages,
)
from musytaste.catalogue import cartes
from musytaste.depot import DepotMemoire
from musytaste.ecoutes import ecoutes_simulees
from musytaste.reglages import appliquer, charger
from joueurs_de_test import cartes_attendues, debloquer_boosters

REGLAGES = charger()
TABLE = REGLAGES["progression"]["deblocages"]
MAX = REGLAGES["progression"]["niveau_max"]
MAINTENANT = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
DOC = (Path(__file__).resolve().parent.parent / "docs" / "game-design.md").read_text(encoding="utf-8")


# --- est_debloque, niveau_requis, exiger ---


@pytest.mark.parametrize("fonction", TABLE)
def test_seuil_juste_en_dessous_egal_et_au_dessus(fonction):
    seuil = TABLE[fonction]
    if seuil > 1:
        assert not est_debloque(fonction, seuil - 1, REGLAGES)
    assert est_debloque(fonction, seuil, REGLAGES)
    assert est_debloque(fonction, seuil + 1, REGLAGES)


@pytest.mark.parametrize("appel", [
    lambda: est_debloque("echange", 50, REGLAGES),  # faute de frappe : jamais False en silence
    lambda: niveau_requis("echange", REGLAGES),
    lambda: exiger("echange", 50, REGLAGES),
])
def test_cle_inconnue_leve_une_erreur(appel):
    with pytest.raises(FonctionnaliteInconnue, match="echange"):
        appel()


def test_exiger_leve_une_erreur_explicite_sous_le_niveau():
    seuil = niveau_requis("echanges", REGLAGES)
    exiger("echanges", seuil, REGLAGES)
    with pytest.raises(NiveauInsuffisant) as erreur:
        exiger("echanges", seuil - 1, REGLAGES)
    assert (erreur.value.fonction, erreur.value.niveau, erreur.value.niveau_requis) == ("echanges", seuil - 1, seuil)
    assert f"niveau {seuil}" in str(erreur.value)


def test_la_table_lue_est_celle_des_reglages_passes():
    """Un niveau changé par l'administrateur s'applique (les réglages effectifs, pas le fichier)."""
    modifies, _ = appliquer(REGLAGES, {"progression.deblocages.echanges": 9})
    assert not est_debloque("echanges", 8, modifies) and est_debloque("echanges", 9, modifies)


# --- Listes : débloqué, à venir, nouveautés ---


@pytest.mark.parametrize("niveau", [1, 2, 5, 24, MAX])
def test_liste_des_deblocages(niveau):
    debloques, a_venir = etat_deblocages(niveau, REGLAGES)
    assert {d.fonction for d in debloques} | {d.fonction for d in a_venir} == set(TABLE)
    assert all(d.niveau <= niveau for d in debloques) and all(d.niveau > niveau for d in a_venir)
    assert all(d.niveau == TABLE[d.fonction] for d in debloques + a_venir)
    for liste in (debloques, a_venir):
        assert [d.niveau for d in liste] == sorted(d.niveau for d in liste)


def test_liste_des_deblocages_donne_le_niveau_requis():
    _, a_venir = etat_deblocages(1, REGLAGES)
    assert Deblocage("echanges", TABLE["echanges"]) in a_venir


def test_a_niveau_egal_l_ordre_de_la_table_est_garde():
    debloques, _ = etat_deblocages(1, REGLAGES)
    assert [d.fonction for d in debloques] == [f for f, n in TABLE.items() if n == 1]


def test_deblocages_lors_d_un_passage_de_plusieurs_niveaux():
    nouveaux = nouveaux_deblocages(1, 6, REGLAGES)
    assert {d.fonction for d in nouveaux} == {f for f, n in TABLE.items() if 1 < n <= 6}
    assert {d.niveau for d in nouveaux} == {n for n in TABLE.values() if 1 < n <= 6}
    assert [d.niveau for d in nouveaux] == sorted(d.niveau for d in nouveaux)


@pytest.mark.parametrize("avant,apres", [(3, 3), (6, 2), (3, 4)])
def test_rien_de_nouveau_sans_franchir_un_palier(avant, apres):
    franchis = {n for n in TABLE.values() if avant < n <= apres}
    assert bool(nouveaux_deblocages(avant, apres, REGLAGES)) == bool(franchis)
    if apres <= avant:
        assert nouveaux_deblocages(avant, apres, REGLAGES) == []


def test_un_palier_franchi_exactement():
    seuil = TABLE["echanges"]
    assert Deblocage("echanges", seuil) in nouveaux_deblocages(seuil - 1, seuil, REGLAGES)
    assert Deblocage("echanges", seuil) not in nouveaux_deblocages(seuil, seuil + 1, REGLAGES)


# --- Booster quotidien : même comportement qu'avant, vérifié dans la logique ---


def catalogue_et_joueur():
    depot = DepotMemoire()
    createur = depot.joueur_par_spotify("fictif", "Fictif")
    jeu.importer_ecoutes(depot, createur, ecoutes_simulees(REGLAGES, random.Random(0), MAINTENANT), REGLAGES, MAINTENANT)
    return depot, depot.joueur_par_spotify("sp1", "Testeur"), cartes(depot.entites_catalogue(), REGLAGES)


def test_booster_quotidien_au_meme_niveau_qu_avant():
    """Avant : `progression.niveau_booster_quotidien`, au niveau atteint par l'XP de tutoriel (le même que la
    ligne de la section 6.3, vérifiée plus bas). La clé `booster_quotidien` garde ce niveau."""
    seuil = niveau_requis("booster_quotidien", REGLAGES)
    tutoriel = progression.etat_niveau(REGLAGES["progression"]["xp"]["tutoriel"], REGLAGES).niveau
    assert progression.etat_niveau(0, REGLAGES).niveau < seuil <= tutoriel
    assert seuil == niveaux_de_la_doc()["booster_quotidien"]


def test_ouvrir_un_booster_du_jour_sous_le_niveau_est_refuse_sans_rien_ecrire():
    depot, joueur, catalogue = catalogue_et_joueur()
    with pytest.raises(NiveauInsuffisant) as erreur:
        jeu.ouvrir_booster_quotidien(depot, joueur, catalogue, REGLAGES, random.Random(1), MAINTENANT)
    assert erreur.value.niveau_requis == niveau_requis("booster_quotidien", REGLAGES)
    assert not depot.collection(joueur)
    assert depot.xp_joueur(joueur) == 0
    assert jeu.choix_du_jour(depot, joueur, MAINTENANT, REGLAGES) is None  # le booster du jour reste à ouvrir


def test_ouvrir_un_booster_du_jour_au_niveau_requis():
    depot, joueur, catalogue = catalogue_et_joueur()
    debloquer_boosters(depot, joueur, REGLAGES)
    assert jeu.niveau_du_joueur(depot, joueur, REGLAGES) == niveau_requis("booster_quotidien", REGLAGES)
    ouvert = jeu.ouvrir_booster_quotidien(depot, joueur, catalogue, REGLAGES, random.Random(1), MAINTENANT)
    assert len(ouvert) == cartes_attendues(depot, joueur, jeu.CATALOGUE_COMMUN, REGLAGES)


def test_booster_offert_et_booster_de_test_libres_de_niveau():
    depot, joueur, catalogue = catalogue_et_joueur()
    depot.administrateur = "admin"
    jeu.offrir_booster_a_tous(depot, "admin", "admin", MAINTENANT)
    offert = depot.boosters_offerts(joueur)[0]
    assert jeu.niveau_du_joueur(depot, joueur, REGLAGES) < niveau_requis("booster_quotidien", REGLAGES)
    assert jeu.ouvrir_booster_quotidien(depot, joueur, catalogue, REGLAGES, random.Random(1), MAINTENANT, offert=offert)
    assert jeu.ouvrir_booster_quotidien(depot, joueur, catalogue, REGLAGES, random.Random(2), MAINTENANT,
                                        ignorer_limite=True)


def test_joueur_ancien_sans_xp_de_tutoriel_la_recoit_une_fois():
    """Joueurs placés à l'étape finale par la migration du parcours : sans l'XP de tutoriel, ils resteraient
    sous le niveau du booster quotidien, que le parcours ne débloque plus à lui seul."""
    depot, joueur, _ = catalogue_et_joueur()
    depot.fixer_etape_parcours(joueur, parcours.TERMINE)
    xp = REGLAGES["progression"]["xp"]["tutoriel"]
    assert jeu.rattraper_xp_tutoriel(depot, joueur, REGLAGES, MAINTENANT) == xp
    assert jeu.rattraper_xp_tutoriel(depot, joueur, REGLAGES, MAINTENANT) == xp  # une seule fois
    assert est_debloque("booster_quotidien", jeu.niveau_du_joueur(depot, joueur, REGLAGES), REGLAGES)


def test_pas_d_xp_de_tutoriel_avant_la_fenetre_explicative():
    depot, joueur, _ = catalogue_et_joueur()
    depot.fixer_etape_parcours(joueur, parcours.COMPTE_VALIDE)
    assert jeu.rattraper_xp_tutoriel(depot, joueur, REGLAGES, MAINTENANT) == 0


# --- Parcours d'arrivée : il masque, il ne débloque jamais ---


@pytest.mark.parametrize("etape", parcours.ETAPES)
def test_le_parcours_ne_montre_jamais_les_boosters_sous_le_niveau(etape):
    for niveau in range(1, MAX + 1):
        if parcours.visibles(etape, niveau, REGLAGES).boosters:
            assert est_debloque("booster_quotidien", niveau, REGLAGES)


def test_elements_du_parcours_debloques_des_le_niveau_1():
    """« À obtenir » et « Ma collection » suivent le parcours : la collection est débloquée au niveau 1,
    pour qu'aucune étape ne montre ce que le niveau refuse."""
    assert est_debloque("collection", 1, REGLAGES)


# --- Réglages : cohérence et écran d'administration ---


def test_reglages_par_defaut_coherents():
    assert coherence.deblocages(REGLAGES) == []
    assert coherence.incoherences(REGLAGES) == []


@pytest.mark.parametrize("niveau", [0, MAX + 1, 2.5, "5", True])
def test_niveau_hors_bornes_refuse(niveau):
    reglages = copy.deepcopy(REGLAGES)
    reglages["progression"]["deblocages"]["echanges"] = niveau
    assert any("echanges" in p for p in coherence.deblocages(reglages))


def test_niveau_au_dela_d_un_niveau_maximum_abaisse():
    reglages = copy.deepcopy(REGLAGES)
    reglages["progression"]["niveau_max"] = TABLE["prestige_holo_prisme"] - 1
    assert any("prestige_holo_prisme" in p for p in coherence.deblocages(reglages))


def test_table_modifiable_dans_l_ecran_d_administration():
    champs = {c.chemin: c for c in admin.champs(REGLAGES)}
    for fonction in TABLE:
        champ = champs[f"progression.deblocages.{fonction}"]
        assert champ.section == "Déblocages par niveau" and champ.genre == "nombre" and champ.min == 1
        assert fonction in admin.charger_presentation()["noms"], f"libellé manquant pour {fonction}"


@pytest.mark.parametrize("modifiees,accepte", [
    ({"progression.deblocages.echanges": 8}, True),
    ({"progression.deblocages.echanges": 0}, False),
    ({"progression.deblocages.echanges": MAX + 1}, False),
    ({"progression.deblocages.echange": 8}, False),  # clé inconnue
    ({"progression.deblocages.booster_quotidien": 3}, False),  # l'XP de tutoriel n'y mène plus
])
def test_validation_par_l_administrateur(modifiees, accepte):
    assert (admin.valider(REGLAGES, modifiees) == []) == accepte


def test_une_cle_inconnue_n_entre_pas_dans_la_table():
    reglages, ignores = appliquer(REGLAGES, {"progression.deblocages.echange": 8})
    assert ignores == ["progression.deblocages.echange"] and reglages["progression"]["deblocages"] == TABLE


# --- Accord avec la documentation ---


def niveaux_de_la_doc() -> dict[str, int]:
    """Clé → niveau, lu dans le tableau de la section 6.3 (colonne « Clés »)."""
    section = DOC[DOC.index("### 6.3"):DOC.index("### 6.5")]
    lignes = [l for l in section.splitlines() if re.match(r"\| \d+ \|", l)]
    niveaux = {}
    for ligne in lignes:
        cases = [c.strip() for c in ligne.strip("|").split("|")]
        for cle in re.findall(r"`([a-z0-9_]+)`", cases[2]):
            assert cle not in niveaux, f"{cle} en double dans la section 6.3"
            niveaux[cle] = int(cases[0])
    return niveaux


def test_la_documentation_et_reglages_json_disent_la_meme_chose():
    assert niveaux_de_la_doc() == TABLE


# --- Dans l'app : l'outil d'aperçu « Fixer le niveau » ---


def test_fixer_le_niveau_sous_le_seuil_masque_les_boosters_dans_l_app():
    from test_app import composants, joueur_connecte

    def fixer(app, niveau):
        app.segmented_control(key="onglet").set_value("admin").run()  # outils de test
        next(n for n in app.number_input if n.label == "Niveau").set_value(niveau).run()
        next(b for b in app.button if b.label == "🛠️ Fixer le niveau").click().run()
        assert not app.exception

    seuil = niveau_requis("booster_quotidien", REGLAGES)
    app = joueur_connecte(mode_apercu=True)
    assert composants(app, "musytaste_booster")
    fixer(app, seuil - 1)
    app.segmented_control(key="onglet").set_value("collection").run()
    assert not composants(app, "musytaste_booster")  # parcours terminé, mais le niveau ne suffit plus
    fixer(app, seuil)
    app.segmented_control(key="onglet").set_value("collection").run()
    assert composants(app, "musytaste_booster")


# --- Annonce « Niveau N débloqué : … » ---

NOMS = admin.charger_presentation()["noms"]


def test_message_d_un_deblocage_avec_son_intitule():
    from interface import messages_deblocages

    seuil = TABLE["echanges"]
    assert messages_deblocages([Deblocage("echanges", seuil)], NOMS) == [f"Niveau {seuil} débloqué : {NOMS['echanges']}"]


def test_un_message_par_niveau_franchi_dans_l_ordre():
    from interface import messages_deblocages

    messages = messages_deblocages(nouveaux_deblocages(1, 6, REGLAGES), NOMS)
    niveaux = sorted({n for n in TABLE.values() if 1 < n <= 6})
    assert [int(re.match(r"Niveau (\d+) débloqué : ", m).group(1)) for m in messages] == niveaux
    a_trois = [NOMS[f] for f, n in TABLE.items() if n == 3]
    assert f"Niveau 3 débloqué : {', '.join(a_trois[:-1])} et {a_trois[-1]}" in messages


def toasts(app) -> list[str]:
    return [t.value for t in app.toast]


def niveau_affiche(app) -> int:
    from test_app import bandeau

    return bandeau(app)["niveau"]


def test_l_app_annonce_les_deblocages_a_la_montee_de_niveau():
    from test_app import joueur_connecte

    app = joueur_connecte(mode_apercu=True)
    assert not toasts(app)  # premier affichage : ce qui était déjà débloqué n'est pas annoncé
    depart = niveau_affiche(app)
    app.segmented_control(key="onglet").set_value("admin").run()  # outils de test
    assert not toasts(app)
    cible = TABLE["echanges"]
    next(n for n in app.number_input if n.label == "Niveau").set_value(cible).run()
    next(b for b in app.button if b.label == "🛠️ Fixer le niveau").click().run()
    assert len(toasts(app)) == len({d.niveau for d in nouveaux_deblocages(depart, cible, REGLAGES)})
    assert f"Niveau {cible} débloqué : {NOMS['echanges']}" in toasts(app)
    app.run()
    assert not toasts(app)  # annoncé une seule fois
    next(n for n in app.number_input if n.label == "Niveau").set_value(1).run()
    next(b for b in app.button if b.label == "🛠️ Fixer le niveau").click().run()
    assert not toasts(app)  # une baisse n'annonce rien
