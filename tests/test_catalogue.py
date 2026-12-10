import random
from datetime import datetime, timedelta, timezone

import pytest

from musytaste.catalogue import CATEGORIES_DYNAMIQUES, cartes, cartes_liees, lot_depuis_ecoutes, rarete_creation
from musytaste.depot import DepotMemoire
from musytaste.ecoutes import AlbumSource, ArtisteSource, Ecoute, MorceauSource, ecoutes_simulees
from musytaste.jeu import CatalogueVide, catalogue_du_jeu, importer_ecoutes, ouvrir_booster_quotidien
from musytaste.reglages import charger
from joueurs_de_test import debloquer_boosters

REGLAGES = charger()
SEUIL = REGLAGES["anti_triche"]["ecoute_valide_secondes"]
MAINTENANT = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)

PRINCIPAL = ArtisteSource("sim:artist:a", "Néon Club")
INVITE = ArtisteSource("sim:artist:b", "Cobalt Atlas")
ALBUM = AlbumSource("sim:album:1", "Velours Express", (PRINCIPAL,))


def ecoute(morceau_id="sim:track:1", duree=SEUIL, artistes=(PRINCIPAL, INVITE), album=ALBUM):
    morceau = MorceauSource(morceau_id, f"Titre {morceau_id}", 200_000, artistes)
    return Ecoute(morceau, album, MAINTENANT, duree, "simulation", "haute")


# --- Construction du lot ---


def test_morceau_relie_a_son_album_et_a_ses_artistes_dans_l_ordre():
    lot = {(e.categorie, e.id): e for e in lot_depuis_ecoutes([ecoute()], REGLAGES)}
    morceau = lot[("morceau", "sim:track:1")]
    assert morceau.album_id == ALBUM.id
    assert morceau.artistes == (PRINCIPAL.id, INVITE.id)  # artiste principal en premier
    assert lot[("album", ALBUM.id)].artistes == (PRINCIPAL.id,)
    assert {("artiste", PRINCIPAL.id), ("artiste", INVITE.id)} <= set(lot)


def test_pas_de_doublon_dans_un_meme_import():
    lot = lot_depuis_ecoutes([ecoute(), ecoute(), ecoute("sim:track:2")], REGLAGES)
    cles = [(e.categorie, e.id) for e in lot]
    assert len(cles) == len(set(cles))
    assert sum(e.categorie == "artiste" for e in lot) == 2
    assert sum(e.categorie == "album" for e in lot) == 1
    assert sum(e.categorie == "morceau" for e in lot) == 2


def test_ordre_d_enregistrement_artistes_albums_morceaux():
    lot = lot_depuis_ecoutes(ecoutes_simulees(REGLAGES, random.Random(2), MAINTENANT), REGLAGES)
    rangs = [CATEGORIES_DYNAMIQUES.index(e.categorie) for e in lot]
    assert rangs == sorted(rangs)


def test_carte_avec_artiste_principal_en_sous_titre():
    carte = next(c for c in cartes(lot_depuis_ecoutes([ecoute()], REGLAGES), REGLAGES) if c.categorie == "morceau")
    assert carte.id == "morceau:sim:track:1"
    assert carte.sous_titre == PRINCIPAL.nom


def test_carte_morceau_porte_le_nom_de_son_album():
    toutes = cartes(lot_depuis_ecoutes([ecoute()], REGLAGES), REGLAGES)
    morceau = next(c for c in toutes if c.categorie == "morceau")
    album = next(c for c in toutes if c.categorie == "album")
    assert morceau.album == ALBUM.nom
    assert album.album == ""  # seul un morceau a un album
    assert album.sous_titre == PRINCIPAL.nom


# --- Rareté à la création ---


def test_poids_de_rarete_coherents():
    from musytaste.coherence import taux_a_100  # règle partagée avec l'écran d'administration

    assert set(CATEGORIES_DYNAMIQUES) <= set(REGLAGES["catalogue"]["rarete_creation"])
    assert taux_a_100(REGLAGES) == []


def test_toutes_les_raretes_possibles_pour_chaque_categorie():
    ordre = REGLAGES["raretes"]["ordre"]
    for categorie in CATEGORIES_DYNAMIQUES:
        poids = REGLAGES["catalogue"]["rarete_creation"][categorie]
        assert set(poids) == set(ordre) and all(p > 0 for p in poids.values()), categorie


def test_rarete_tiree_au_hasard_et_non_liee_a_l_identifiant():
    # Le même élément peut recevoir des raretés différentes selon le tirage : rien ne dépend de son identifiant.
    vues = {rarete_creation("morceau", REGLAGES, random.Random(graine)) for graine in range(200)}
    assert len(vues) > 1


def test_repartition_conforme_aux_poids():
    poids = REGLAGES["catalogue"]["rarete_creation"]["artiste"]
    rng = random.Random(4)
    n = 20_000
    tirees = [rarete_creation("artiste", REGLAGES, rng) for _ in range(n)]
    for rarete, attendu in poids.items():
        assert 100 * tirees.count(rarete) / n == pytest.approx(attendu, abs=1.5), rarete


def test_rarete_gardee_quand_l_element_existe_deja():
    depot = DepotMemoire()
    alice, bob = depot.joueur_par_spotify("sp1", "Alice"), depot.joueur_par_spotify("sp2", "Bob")
    importer_ecoutes(depot, alice, [ecoute()], REGLAGES, MAINTENANT, random.Random(1))
    avant = {e.carte_id: e.rarete for e in depot.entites_catalogue()}
    for graine in range(20):  # d'autres tirages de rareté pour les mêmes éléments
        importer_ecoutes(depot, bob, [ecoute()], REGLAGES, MAINTENANT, random.Random(graine))
    assert {e.carte_id: e.rarete for e in depot.entites_catalogue()} == avant


def test_compteur_de_tirages_a_zero_a_la_creation():
    lot = lot_depuis_ecoutes([ecoute()], REGLAGES)
    assert all(e.tirages == 0 for e in lot)
    assert all(c.tirages == 0 for c in cartes(lot, REGLAGES))


# --- Import dans le dépôt et traçabilité ---


def nouveau_depot():
    depot = DepotMemoire()
    alice, bob = depot.joueur_par_spotify("sp1", "Alice"), depot.joueur_par_spotify("sp2", "Bob")
    return depot, debloquer_boosters(depot, alice, REGLAGES), debloquer_boosters(depot, bob, REGLAGES)


def par_cle(depot):
    return {e.carte_id: e for e in depot.entites_catalogue()}


def test_catalogue_vide_au_depart():
    assert DepotMemoire().entites_catalogue() == []


def test_import_seulement_les_ecoutes_valides():
    depot, alice, _ = nouveau_depot()
    importer_ecoutes(depot, alice, [ecoute("sim:track:1"), ecoute("sim:track:2", duree=SEUIL - 1)], REGLAGES, MAINTENANT)
    assert "morceau:sim:track:1" in par_cle(depot)
    assert "morceau:sim:track:2" not in par_cle(depot)


def test_import_remplit_les_trois_categories():
    depot, alice, _ = nouveau_depot()
    crees = importer_ecoutes(depot, alice, [ecoute()], REGLAGES, MAINTENANT).elements_crees
    assert crees == 4  # 2 artistes, 1 album, 1 morceau
    assert {e.categorie for e in depot.entites_catalogue()} == set(CATEGORIES_DYNAMIQUES)


def test_element_deja_present_non_recree_et_createur_conserve():
    depot, alice, bob = nouveau_depot()
    importer_ecoutes(depot, alice, [ecoute()], REGLAGES, MAINTENANT)
    plus_tard = MAINTENANT + timedelta(hours=1)
    crees = importer_ecoutes(depot, bob, [ecoute(), ecoute("sim:track:2")], REGLAGES, plus_tard).elements_crees
    assert crees == 1  # seul le nouveau morceau
    elements = par_cle(depot)
    assert len(elements) == 5
    assert elements["artiste:sim:artist:a"].cree_par == alice
    assert elements["artiste:sim:artist:a"].cree_le == MAINTENANT
    assert elements["morceau:sim:track:2"].cree_par == bob
    assert elements["morceau:sim:track:2"].cree_le == plus_tard


def test_premier_tirage_vide_a_la_creation():
    depot, alice, _ = nouveau_depot()
    importer_ecoutes(depot, alice, [ecoute()], REGLAGES, MAINTENANT)
    assert all(e.premier_tirage_par is None and e.premier_tirage_le is None for e in depot.entites_catalogue())


def test_premier_tirage_note_au_booster_puis_fige():
    depot, alice, bob = nouveau_depot()
    importer_ecoutes(depot, alice, [ecoute()], REGLAGES, MAINTENANT)
    catalogue = catalogue_du_jeu(depot, REGLAGES)
    tirees = ouvrir_booster_quotidien(depot, bob, catalogue, REGLAGES, random.Random(1), MAINTENANT)
    elements = par_cle(depot)
    for carte in tirees:
        assert elements[carte.id].premier_tirage_par == bob
        assert elements[carte.id].premier_tirage_le == MAINTENANT

    plus_tard = MAINTENANT + timedelta(days=1)
    ouvrir_booster_quotidien(depot, alice, catalogue, REGLAGES, random.Random(2), plus_tard)
    for carte in tirees:
        assert par_cle(depot)[carte.id].premier_tirage_par == bob
        assert par_cle(depot)[carte.id].premier_tirage_le == MAINTENANT


def test_marquer_premier_tirage_rend_les_cartes_marquees():
    depot, alice, bob = nouveau_depot()
    importer_ecoutes(depot, alice, [ecoute()], REGLAGES, MAINTENANT)
    cartes_ids = ["morceau:sim:track:1", "morceau:sim:track:1", "album:sim:album:1"]
    assert depot.marquer_premier_tirage(cartes_ids, bob, MAINTENANT) == ["morceau:sim:track:1", "album:sim:album:1"]
    assert depot.marquer_premier_tirage(cartes_ids, alice, MAINTENANT) == []


def test_booster_avec_catalogue_vide_ne_consomme_pas_le_booster_du_jour():
    depot, alice, _ = nouveau_depot()
    with pytest.raises(CatalogueVide):
        ouvrir_booster_quotidien(depot, alice, [], REGLAGES, random.Random(1), MAINTENANT)
    assert depot.dernier_booster(alice, "quotidien") is None
    importer_ecoutes(depot, alice, [ecoute()], REGLAGES, MAINTENANT)
    ouvrir_booster_quotidien(depot, alice, catalogue_du_jeu(depot, REGLAGES), REGLAGES, random.Random(1), MAINTENANT)


def test_deux_joueurs_simules_se_recoupent_sans_doublon():
    depot, alice, bob = nouveau_depot()
    importer_ecoutes(depot, alice, ecoutes_simulees(REGLAGES, random.Random(1), MAINTENANT), REGLAGES, MAINTENANT)
    avant = len(depot.entites_catalogue())
    crees = importer_ecoutes(
        depot, bob, ecoutes_simulees(REGLAGES, random.Random(2), MAINTENANT), REGLAGES, MAINTENANT
    ).elements_crees
    assert len(depot.entites_catalogue()) == avant + crees
    assert crees < avant  # univers fictif commun : une partie était déjà là


# --- Cartes liées (fiche de détail) ---

AUTRE_ALBUM = AlbumSource("sim:album:2", "Ambre Club", (INVITE,))


def lot_lie():
    ecoutes = [
        ecoute("sim:track:2"),  # « Titre sim:track:2 », album Velours Express, Néon Club + Cobalt Atlas
        ecoute("sim:track:1"),
        ecoute("sim:track:3", artistes=(INVITE,), album=AUTRE_ALBUM),
    ]
    return lot_depuis_ecoutes(ecoutes, REGLAGES)


def test_morceau_lie_a_son_album_puis_ses_artistes():
    assert cartes_liees("morceau:sim:track:1", lot_lie()) == [
        "album:sim:album:1", "artiste:sim:artist:a", "artiste:sim:artist:b",
    ]


def test_album_lie_a_ses_artistes_puis_ses_morceaux_par_nom():
    assert cartes_liees("album:sim:album:1", lot_lie()) == [
        "artiste:sim:artist:a", "morceau:sim:track:1", "morceau:sim:track:2",
    ]


def test_artiste_lie_aux_albums_dont_il_est_credite():
    lot = lot_lie()
    assert cartes_liees("artiste:sim:artist:a", lot) == ["album:sim:album:1"]
    # Invité sur un morceau de Velours Express, mais crédité seulement sur l'album Ambre Club.
    assert cartes_liees("artiste:sim:artist:b", lot) == ["album:sim:album:2"]


def test_lien_vers_un_element_absent_du_catalogue_ignore():
    lot = [e for e in lot_lie() if e.carte_id != "album:sim:album:1"]
    assert cartes_liees("morceau:sim:track:1", lot) == ["artiste:sim:artist:a", "artiste:sim:artist:b"]
    assert cartes_liees("morceau:inconnu", lot) == []
