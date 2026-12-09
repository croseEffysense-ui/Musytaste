"""Pseudo des joueurs : règles de `joueurs.pseudo` dans les réglages, unicité sans tenir compte des majuscules."""

import pytest

from musytaste import pseudo
from musytaste.depot import DepotMemoire
from musytaste.jeu import choisir_pseudo, donner_pseudo_par_defaut, suggerer_pseudo
from musytaste.pseudo import PseudoInvalide, PseudoPris
from musytaste.reglages import charger

REGLAGES = charger()
CONF = REGLAGES["joueurs"]["pseudo"]


def test_longueur_lue_dans_les_reglages():
    assert pseudo.erreur("a" * CONF["longueur_min"], REGLAGES) is None
    assert pseudo.erreur("a" * CONF["longueur_max"], REGLAGES) is None
    assert pseudo.erreur("a" * (CONF["longueur_min"] - 1), REGLAGES)
    assert pseudo.erreur("a" * (CONF["longueur_max"] + 1), REGLAGES)
    autres = {**REGLAGES, "joueurs": {"pseudo": {**CONF, "longueur_min": 1}}}
    assert pseudo.erreur("a", autres) is None


@pytest.mark.parametrize("texte", ["Camille", "Zoé_93", "dj.kéké", "the-band", "ABC123"])
def test_caracteres_autorises(texte):
    assert pseudo.erreur(texte, REGLAGES) is None


@pytest.mark.parametrize("texte", ["avec espace", "émoji🎧", "<script>", "a/b", "nom@mail"])
def test_caracteres_refuses(texte):
    assert "Caractères autorisés" in pseudo.erreur(texte, REGLAGES)


def test_espaces_autour_retires():
    depot = DepotMemoire()
    joueur = depot.joueur_par_spotify("sp", "A")
    assert choisir_pseudo(depot, joueur, "  Camille  ", REGLAGES) == "Camille"
    assert depot.pseudo_joueur(joueur) == "Camille"


def test_pseudo_unique_sans_tenir_compte_des_majuscules():
    depot = DepotMemoire()
    a, b = depot.joueur_par_spotify("a", "A"), depot.joueur_par_spotify("b", "B")
    choisir_pseudo(depot, a, "Camille", REGLAGES)
    with pytest.raises(PseudoPris):
        choisir_pseudo(depot, b, "camille", REGLAGES)
    choisir_pseudo(depot, a, "CAMILLE", REGLAGES)  # le joueur peut changer la casse de son propre pseudo
    assert depot.pseudo_joueur(a) == "CAMILLE"


def test_pseudo_invalide_refuse_avec_un_message():
    depot = DepotMemoire()
    joueur = depot.joueur_par_spotify("a", "A")
    with pytest.raises(PseudoInvalide, match="entre"):
        choisir_pseudo(depot, joueur, "ab", REGLAGES)
    assert depot.pseudo_joueur(joueur) is None


def test_pseudo_modifiable():
    depot = DepotMemoire()
    joueur = depot.joueur_par_spotify("a", "A")
    choisir_pseudo(depot, joueur, "Camille", REGLAGES)
    choisir_pseudo(depot, joueur, "Camille_2", REGLAGES)
    assert depot.pseudo_joueur(joueur) == "Camille_2"
    assert not depot.pseudo_pris("Camille")  # l'ancien pseudo est libéré


def test_suggestion_a_partir_du_nom_spotify():
    depot = DepotMemoire()
    joueur = depot.joueur_par_spotify("a", "A")
    assert suggerer_pseudo(depot, joueur, "Jean Dupont !", REGLAGES) == "Jean_Dupont"
    assert suggerer_pseudo(depot, joueur, None, REGLAGES) == CONF["par_defaut"]
    assert suggerer_pseudo(depot, joueur, "🎧", REGLAGES) == CONF["par_defaut"]
    long = suggerer_pseudo(depot, joueur, "x" * 50, REGLAGES)
    assert len(long) == CONF["longueur_max"] and pseudo.erreur(long, REGLAGES) is None


def test_suggestion_toujours_libre_et_valide():
    depot = DepotMemoire()
    for i, nom in enumerate(["Camille", "camille", "Camille"]):
        joueur = depot.joueur_par_spotify(f"sp{i}", nom)
        choisir_pseudo(depot, joueur, suggerer_pseudo(depot, joueur, nom, REGLAGES), REGLAGES)
    pseudos = [depot.pseudo_joueur(j) for j in depot._pseudos]
    assert pseudos == ["Camille", "camille2", "Camille3"]
    plein = "y" * CONF["longueur_max"]
    j1, j2 = depot.joueur_par_spotify("p1", plein), depot.joueur_par_spotify("p2", plein)
    choisir_pseudo(depot, j1, plein, REGLAGES)
    deuxieme = suggerer_pseudo(depot, j2, plein, REGLAGES)
    assert deuxieme.endswith("2") and len(deuxieme) == CONF["longueur_max"]


def test_pseudo_par_defaut_le_nom_de_la_plateforme_liee():
    depot = DepotMemoire()
    a, b = depot.joueur_par_spotify("a", "Camille"), depot.joueur_par_spotify("b", "Camille")
    assert donner_pseudo_par_defaut(depot, a, "Camille", REGLAGES) == "Camille"
    assert donner_pseudo_par_defaut(depot, b, "Camille", REGLAGES) == "Camille2"  # déjà pris : numéro
    assert donner_pseudo_par_defaut(depot, a, "Autre nom", REGLAGES) is None  # un pseudo existant ne change pas
    assert depot.pseudo_joueur(a) == "Camille"
