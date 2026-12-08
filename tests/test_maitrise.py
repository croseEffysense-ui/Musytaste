"""Maîtrise liée à l'écoute et pré-maîtrise (section 2.3 du document de conception)."""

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


def ecoute(morceau_id="sim:track:1", minute=0, duree=150.0, artistes=(PRINCIPAL, INVITE)) -> Ecoute:
    morceau = MorceauSource(morceau_id, f"Titre {morceau_id}", DUREE_MS, artistes)
    return Ecoute(morceau, ALBUM, DEBUT + timedelta(minutes=minute), duree, "simulation", "haute")


def maitrise_de(ecoutes: list[Ecoute], obtentions: dict | None = None) -> dict:
    entites = lot_depuis_ecoutes(ecoutes, REGLAGES)
    return calculer([EcouteHistorique.depuis(e) for e in ecoutes], entites, obtentions or {}, REGLAGES)


def obtenue(minute: int = -10) -> datetime:
    return DEBUT + timedelta(minutes=minute)


# --- Paliers ---


def test_seuils_par_categorie():
    assert seuils("artiste", REGLAGES) == CONF["seuils"]["artiste"]
    assert seuils("morceau", REGLAGES) == CONF["seuils"]["morceau"]
    for categorie in ("album", "label", "genre", "producteur"):
        assert seuils(categorie, REGLAGES) == CONF["seuils"]["album_label_genre_producteur"]


@pytest.mark.parametrize("categorie", ["artiste", "morceau", "album"])
def test_paliers_atteints_aux_seuils(categorie):
    valeurs = seuils(categorie, REGLAGES)
    for rang, seuil in enumerate(valeurs):
        assert palier_de(categorie, seuil, REGLAGES).palier == CONF["paliers"][rang]
        if seuil:
            assert palier_de(categorie, seuil - 1, REGLAGES).palier == CONF["paliers"][rang - 1]
    dernier = palier_de(categorie, valeurs[-1] * 10, REGLAGES)
    assert dernier.palier == CONF["paliers"][-1] and dernier.seuil_suivant is None


def test_carte_obtenue_sans_ecoute_en_bronze():
    m = maitrise_de([], {MORCEAU: obtenue()})[MORCEAU]
    assert (m.palier, m.points) == ("bronze", 0)
    assert m.seuil_suivant == seuils("morceau", REGLAGES)[1] and m.palier_suivant == "argent"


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
    argent = seuils("morceau", REGLAGES)[1]
    ecoutes = [ecoute(minute=5 * i) for i in range(argent)]
    assert maitrise_de(ecoutes, {MORCEAU: obtenue()})[MORCEAU].palier == "argent"


# --- Pré-maîtrise ---


def test_carte_pas_encore_obtenue_garde_ses_points():
    m = maitrise_de([ecoute(minute=0), ecoute(minute=5)])[MORCEAU]
    assert not m.obtenue
    assert m.en_attente == m.points == 2


def test_pre_maitrise_appliquee_a_l_obtention_plafonnee_a_or():
    plafond = plafond_pre_maitrise("morceau", REGLAGES)
    assert plafond == seuils("morceau", REGLAGES)[CONF["paliers"].index("or")]
    avant = [ecoute(minute=i) for i in range(plafond + 7)]
    attente = maitrise_de(avant)[MORCEAU]
    assert attente.en_attente == plafond + 7 and attente.points == plafond

    obtention = obtenue(minute=plafond + 7 + 5)  # après la fin de toutes ces écoutes
    m = maitrise_de(avant, {MORCEAU: obtention})[MORCEAU]
    assert m.points == plafond and m.palier == "or"


def test_points_apres_l_obtention_sans_plafond():
    plafond = plafond_pre_maitrise("morceau", REGLAGES)
    avant = [ecoute(minute=i) for i in range(plafond + 7)]
    obtention = obtenue(minute=plafond + 10)
    apres = [ecoute(minute=plafond + 20 + i) for i in range(3)]
    m = maitrise_de(avant + apres, {MORCEAU: obtention})[MORCEAU]
    assert m.points == plafond + 3


def test_ecoute_importee_en_retard_compte_comme_pre_maitrise():
    """Une écoute faite avant l'obtention mais importée après reste de la pré-maîtrise (date de l'écoute)."""
    plafond = plafond_pre_maitrise("morceau", REGLAGES)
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
