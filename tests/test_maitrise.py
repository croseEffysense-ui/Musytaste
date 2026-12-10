"""Maîtrise liée à l'écoute et pré-maîtrise (section 2.3 du document de conception)."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from musytaste.catalogue import lot_depuis_ecoutes
from musytaste.depot import DepotMemoire
from musytaste.ecoutes import AlbumSource, ArtisteSource, Ecoute, EcouteHistorique, MorceauSource
from musytaste.jeu import import_spotify_du, importer_ecoutes, maitrises
from musytaste.maitrise import calculer, palier_de, plafond_pre_maitrise, seuils
from musytaste.reglages import charger

REGLAGES = charger()
CONF = REGLAGES["maitrise"]
VALIDE = REGLAGES["anti_triche"]["ecoute_valide_secondes"]
DEBUT = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
DUREE_MS = 200_000  # morceau de 200 s

PRINCIPAL = ArtisteSource("sim:artist:a", "Néon Club")
INVITE = ArtisteSource("sim:artist:b", "Cobalt Atlas")
ALBUM = AlbumSource("sim:album:1", "Velours Express", (PRINCIPAL,))
MORCEAU = "morceau:sim:track:1"
C = "commune"  # les tests des points utilisent les seuils de base (multiplicateur 1)


def ecoute(morceau_id="sim:track:1", minute=0, duree=150.0, artistes=(PRINCIPAL, INVITE)) -> Ecoute:
    morceau = MorceauSource(morceau_id, f"Titre {morceau_id}", DUREE_MS, artistes)
    return Ecoute(morceau, ALBUM, DEBUT + timedelta(minutes=minute), duree, "simulation", "haute")


def maitrise_de(ecoutes: list[Ecoute], obtentions: dict | None = None, rarete: str = C) -> dict:
    entites = [replace(e, rarete=rarete) for e in lot_depuis_ecoutes(ecoutes, REGLAGES)]
    return calculer([EcouteHistorique.depuis(e) for e in ecoutes], entites, obtentions or {}, REGLAGES)


def obtenue(minute: int = -10) -> datetime:
    return DEBUT + timedelta(minutes=minute)


# --- Paliers ---


def test_seuils_par_categorie():
    assert seuils("artiste", C, REGLAGES) == CONF["seuils"]["artiste"]
    assert seuils("morceau", C, REGLAGES) == CONF["seuils"]["morceau"]
    for categorie in ("album", "label", "genre", "producteur"):
        assert seuils(categorie, C, REGLAGES) == CONF["seuils"]["album_label_genre_producteur"]


@pytest.mark.parametrize("categorie", ["artiste", "morceau", "album"])
def test_paliers_atteints_aux_seuils(categorie):
    valeurs = seuils(categorie, C, REGLAGES)
    for rang, seuil in enumerate(valeurs):
        assert palier_de(categorie, C, seuil, REGLAGES).palier == CONF["paliers"][rang]
        if seuil:
            assert palier_de(categorie, C, seuil - 1, REGLAGES).palier == CONF["paliers"][rang - 1]
    dernier = palier_de(categorie, C, valeurs[-1] * 10, REGLAGES)
    assert dernier.palier == CONF["paliers"][-1] and dernier.seuil_suivant is None


def test_carte_obtenue_sans_ecoute_vierge():
    m = maitrise_de([], {MORCEAU: obtenue()})[MORCEAU]
    assert (m.palier, m.points) == ("vierge", 0)
    assert m.seuil_suivant == seuils("morceau", C, REGLAGES)[1] and m.palier_suivant == "bronze"


def test_bronze_a_5_points_puis_argent():
    # Seuils d'une carte Commune : Bronze à 5 points pour tous les types ; Argent à 10 pour un morceau.
    for categorie, argent in (("artiste", 10), ("morceau", 10), ("album", 15)):
        assert seuils(categorie, C, REGLAGES)[:3] == [0, 5, argent], categorie
    assert maitrise_de([ecoute(minute=5 * i) for i in range(4)], {MORCEAU: obtenue()})[MORCEAU].palier == "vierge"
    assert maitrise_de([ecoute(minute=5 * i) for i in range(5)], {MORCEAU: obtenue()})[MORCEAU].palier == "bronze"


# --- Seuils selon la rareté ---

ORDRE = REGLAGES["raretes"]["ordre"]
SEUILS_ATTENDUS = {  # tableau de la section 2.3 du document de conception
    ("artiste", "peu_commune"): [0, 7, 13, 63, 188, 625],
    ("artiste", "rare"): [0, 8, 15, 75, 225, 750],
    ("artiste", "epique"): [0, 10, 20, 100, 300, 1000],
    ("artiste", "legendaire"): [0, 15, 30, 150, 450, 1500],
    ("morceau", "peu_commune"): [0, 7, 13, 25, 63, 125],
    ("morceau", "rare"): [0, 8, 15, 30, 75, 150],
    ("morceau", "legendaire"): [0, 15, 30, 60, 150, 300],
    ("album", "rare"): [0, 8, 23, 90, 270, 750],
    ("album", "legendaire"): [0, 15, 45, 180, 540, 1500],
}


def test_multiplicateurs_coherents():
    from musytaste.coherence import maitrise  # règle partagée avec l'écran d'administration

    assert maitrise(REGLAGES) == []


@pytest.mark.parametrize("cle,attendu", SEUILS_ATTENDUS.items())
def test_seuils_multiplies_selon_la_rarete(cle, attendu):
    assert seuils(*cle, REGLAGES) == attendu


@pytest.mark.parametrize("categorie", ["artiste", "morceau", "album"])
def test_seuils_croissants_avec_la_rarete(categorie):
    par_rarete = [seuils(categorie, r, REGLAGES) for r in ORDRE]
    for moins_rare, plus_rare in zip(par_rarete, par_rarete[1:]):
        assert all(a <= b for a, b in zip(moins_rare, plus_rare))
        assert moins_rare[-1] < plus_rare[-1]


def test_carte_rare_monte_moins_vite_qu_une_commune():
    bronze_commune = seuils("morceau", C, REGLAGES)[1]
    ecoutes = [ecoute(minute=5 * i) for i in range(bronze_commune)]
    assert maitrise_de(ecoutes, {MORCEAU: obtenue()})[MORCEAU].palier == "bronze"
    rare = maitrise_de(ecoutes, {MORCEAU: obtenue()}, rarete="rare")[MORCEAU]
    assert rare.palier == "vierge" and rare.seuil_suivant == seuils("morceau", "rare", REGLAGES)[1]


def test_plafond_de_pre_maitrise_selon_la_rarete():
    plafond = plafond_pre_maitrise("morceau", "legendaire", REGLAGES)
    assert plafond == seuils("morceau", "legendaire", REGLAGES)[CONF["paliers"].index(CONF["pre_maitrise_plafond"])]
    avant = [ecoute(minute=i) for i in range(plafond + 3)]
    m = maitrise_de(avant, {MORCEAU: obtenue(minute=plafond + 10)}, rarete="legendaire")[MORCEAU]
    assert m.points == plafond and m.palier == CONF["pre_maitrise_plafond"]


# --- Points par catégorie ---


def test_morceau_un_point_par_ecoute_de_plus_de_la_moitie():
    moitie = DUREE_MS / 1000 * CONF["morceau_part_ecoutee_min_pct"] / 100
    ecoutes = [ecoute(minute=0, duree=moitie + 1), ecoute(minute=5, duree=moitie), ecoute(minute=10, duree=moitie + 1)]
    m = maitrise_de(ecoutes, {MORCEAU: obtenue()})[MORCEAU]
    assert m.points == 2 * CONF["points"]["morceau_par_ecoute"]


def test_artiste_un_point_par_ecoute_valide_featurings_compris():
    moitie = DUREE_MS / 1000 * CONF["morceau_part_ecoutee_min_pct"] / 100
    ecoutes = [ecoute(minute=0), ecoute(minute=5, duree=moitie)]  # même une écoute courte du morceau compte
    resultat = maitrise_de(ecoutes, {"artiste:sim:artist:a": obtenue(), "artiste:sim:artist:b": obtenue()})
    attendu = 2 * CONF["points"]["artiste_par_ecoute"]
    assert resultat["artiste:sim:artist:a"].points == attendu
    assert resultat["artiste:sim:artist:b"].points == attendu  # artiste invité


def test_ecoute_trop_courte_ne_rapporte_rien():
    resultat = maitrise_de([ecoute(duree=VALIDE - 1)], {MORCEAU: obtenue(), "artiste:sim:artist:a": obtenue()})
    assert resultat[MORCEAU].points == 0
    assert resultat["artiste:sim:artist:a"].points == 0


def test_album_un_point_par_morceau_distinct():
    ecoutes = [ecoute("sim:track:1", 0), ecoute("sim:track:1", 5), ecoute("sim:track:2", 10)]
    m = maitrise_de(ecoutes, {"album:sim:album:1": obtenue()})["album:sim:album:1"]
    assert m.points == 2 * CONF["points"]["album_par_morceau_distinct"]


def test_morceau_monte_d_un_palier():
    argent = seuils("morceau", C, REGLAGES)[2]
    ecoutes = [ecoute(minute=5 * i) for i in range(argent)]
    assert maitrise_de(ecoutes, {MORCEAU: obtenue()})[MORCEAU].palier == "argent"


# --- Pré-maîtrise ---


def test_carte_pas_encore_obtenue_garde_ses_points():
    m = maitrise_de([ecoute(minute=0), ecoute(minute=5)])[MORCEAU]
    assert not m.obtenue
    assert m.en_attente == m.points == 2


def test_pre_maitrise_appliquee_a_l_obtention_plafonnee_a_or():
    plafond = plafond_pre_maitrise("morceau", C, REGLAGES)
    assert plafond == seuils("morceau", C, REGLAGES)[CONF["paliers"].index("or")]
    avant = [ecoute(minute=i) for i in range(plafond + 7)]
    attente = maitrise_de(avant)[MORCEAU]
    assert attente.en_attente == plafond + 7 and attente.points == plafond

    obtention = obtenue(minute=plafond + 7 + 5)  # après la fin de toutes ces écoutes
    m = maitrise_de(avant, {MORCEAU: obtention})[MORCEAU]
    assert m.points == plafond and m.palier == "or"


def test_points_apres_l_obtention_sans_plafond():
    plafond = plafond_pre_maitrise("morceau", C, REGLAGES)
    avant = [ecoute(minute=i) for i in range(plafond + 7)]
    obtention = obtenue(minute=plafond + 10)
    apres = [ecoute(minute=plafond + 20 + i) for i in range(3)]
    m = maitrise_de(avant + apres, {MORCEAU: obtention})[MORCEAU]
    assert m.points == plafond + 3


def test_ecoute_importee_en_retard_compte_comme_pre_maitrise():
    """Une écoute faite avant l'obtention mais importée après reste de la pré-maîtrise (date de l'écoute)."""
    plafond = plafond_pre_maitrise("morceau", C, REGLAGES)
    ecoutes = [ecoute(minute=i) for i in range(plafond + 5)]
    m = maitrise_de(ecoutes, {MORCEAU: obtenue(minute=plafond + 10)})[MORCEAU]
    assert m.points == plafond


# --- Historique et import ---


def nouveau_joueur():
    depot = DepotMemoire()
    return depot, depot.joueur_par_spotify("sp1", "Testeur")


def test_import_garde_les_ecoutes_valides_dans_l_historique():
    depot, joueur = nouveau_joueur()
    resultat = importer_ecoutes(depot, joueur, [ecoute(minute=0), ecoute(minute=5, duree=VALIDE - 1)], REGLAGES, DEBUT)
    assert resultat.ecoutes_ajoutees == 1
    assert [e.morceau_id for e in depot.historique(joueur)] == ["sim:track:1"]


def test_une_ecoute_importee_deux_fois_compte_une_fois():
    """Spotify rend les 50 dernières écoutes à chaque import : elles se recoupent."""
    depot, joueur = nouveau_joueur()
    importer_ecoutes(depot, joueur, [ecoute(minute=0), ecoute(minute=5)], REGLAGES, DEBUT)
    resultat = importer_ecoutes(depot, joueur, [ecoute(minute=5), ecoute(minute=10)], REGLAGES, DEBUT)
    assert resultat.ecoutes_ajoutees == 1
    assert len(depot.historique(joueur)) == 3


def test_historique_propre_a_chaque_joueur():
    depot, alice = nouveau_joueur()
    bob = depot.joueur_par_spotify("sp2", "Bob")
    importer_ecoutes(depot, alice, [ecoute()], REGLAGES, DEBUT)
    assert importer_ecoutes(depot, bob, [ecoute()], REGLAGES, DEBUT).ecoutes_ajoutees == 1
    assert len(depot.historique(alice)) == len(depot.historique(bob)) == 1


def test_maitrise_du_joueur_avec_la_date_d_obtention_de_la_collection():
    depot, joueur = nouveau_joueur()
    importer_ecoutes(depot, joueur, [ecoute(minute=i) for i in range(3)], REGLAGES, DEBUT)
    depot.ajouter_carte(joueur, MORCEAU, 6, DEBUT + timedelta(hours=1))
    depot.ajouter_carte(joueur, MORCEAU, 6, DEBUT + timedelta(hours=2))  # un doublon ne change pas la date
    assert depot.obtentions(joueur)[MORCEAU] == DEBUT + timedelta(hours=1)
    importer_ecoutes(depot, joueur, [ecoute(minute=90)], REGLAGES, DEBUT)
    m = maitrises(depot, joueur, depot.entites_catalogue(), REGLAGES)[MORCEAU]
    assert m.obtenue and m.points == 4


def test_import_spotify_au_plus_toutes_les_n_minutes():
    intervalle = timedelta(minutes=REGLAGES["catalogue"]["import_intervalle_minutes"])
    assert import_spotify_du(None, DEBUT, REGLAGES)
    assert not import_spotify_du(DEBUT, DEBUT + intervalle - timedelta(seconds=1), REGLAGES)
    assert import_spotify_du(DEBUT, DEBUT + intervalle, REGLAGES)


def test_jeton_spotify_garde_puis_supprime():
    depot, joueur = nouveau_joueur()
    assert depot.jeton_spotify(joueur) is None
    depot.enregistrer_jeton_spotify(joueur, "jeton-1")
    assert depot.jeton_spotify(joueur) == ("jeton-1", None)
    depot.noter_import_spotify(joueur, DEBUT)
    depot.enregistrer_jeton_spotify(joueur, "jeton-2")  # Spotify peut le remplacer à chaque renouvellement
    assert depot.jeton_spotify(joueur) == ("jeton-2", DEBUT)
    depot.supprimer_jeton_spotify(joueur)
    assert depot.jeton_spotify(joueur) is None
