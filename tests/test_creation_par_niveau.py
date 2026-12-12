"""Statistiques du joueur liées à la création de cartes (sections 2.6 et 6.6 du document de conception) :
cartes créées par jour et chance d'obtenir une carte à sa création."""

import random
from datetime import datetime, timedelta, timezone

import pytest

from musytaste.depot import DepotMemoire
from musytaste.ecoutes import AlbumSource, ArtisteSource, Ecoute, MorceauSource
from musytaste.jeu import importer_ecoutes, synchroniser_xp
from musytaste.reglages import appliquer, charger
from musytaste.stats_joueur import stat_joueur
from joueurs_de_test import mettre_au_niveau

REGLAGES = charger()
SEUIL = REGLAGES["anti_triche"]["ecoute_valide_secondes"]
MAINTENANT = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)  # 13 h à Paris
SANS_CHANCE = appliquer(REGLAGES, {"progression.statistiques.chance_obtenir_creation_pct": {"1": 0}})[0]


def ecoute(n: int, minutes_avant: int = 0) -> Ecoute:
    """Une écoute valide d'un morceau neuf : 3 cartes nouvelles (artiste, album, morceau)."""
    artiste = ArtisteSource(f"sim:artist:{n}", f"Artiste {n}")
    return Ecoute(MorceauSource(f"sim:track:{n}", f"Morceau {n}", 200_000, (artiste,)),
                  AlbumSource(f"sim:album:{n}", f"Album {n}", (artiste,)),
                  MAINTENANT - timedelta(minutes=minutes_avant + 5), SEUIL, "simulation", "haute")


def nouveau_joueur(niveau: int = 1):
    depot = DepotMemoire()
    joueur = depot.joueur_par_spotify("sp1", "Testeur")
    return depot, mettre_au_niveau(depot, joueur, niveau, REGLAGES) if niveau > 1 else joueur


def crees_par(depot, joueur) -> int:
    return sum(1 for e in depot.entites_catalogue() if e.cree_par == joueur)


# --- Cartes créées par jour ---


@pytest.mark.parametrize("niveau", [1, 10, 25, 40])
def test_plafond_de_cartes_creees_par_jour(niveau):
    plafond = stat_joueur("cartes_creees_par_jour", niveau, REGLAGES)
    depot, joueur = nouveau_joueur(niveau)
    resultat = importer_ecoutes(depot, joueur, [ecoute(i, i) for i in range(100)], SANS_CHANCE, MAINTENANT)
    gardees = plafond // 3  # écoutes entières : jamais une partie d'écoute
    assert resultat.elements_crees == crees_par(depot, joueur) == 3 * gardees <= plafond
    assert resultat.ecoutes_ajoutees == gardees and resultat.ecoutes_au_dela_du_plafond == 100 - gardees
    assert len(depot.historique(joueur)) == gardees  # l'écoute ignorée n'entre pas dans l'historique


def test_plafond_au_niveau_1_vaut_50():
    assert stat_joueur("cartes_creees_par_jour", 1, REGLAGES) == 50


def test_plafond_cumule_sur_la_journee_puis_le_lendemain():
    depot, joueur = nouveau_joueur()
    importer_ecoutes(depot, joueur, [ecoute(i, i) for i in range(10)], SANS_CHANCE, MAINTENANT)  # 30 cartes
    second = importer_ecoutes(depot, joueur, [ecoute(i, i) for i in range(10, 20)], SANS_CHANCE,
                              MAINTENANT + timedelta(hours=2))
    assert second.elements_crees == 18 and second.ecoutes_au_dela_du_plafond == 4  # 30 + 18 ≤ 50
    # Le lendemain (jour de jeu suivant), la même écoute renvoyée par la source est reprise.
    lendemain = importer_ecoutes(depot, joueur, [ecoute(i, i) for i in range(10, 20)], SANS_CHANCE,
                                 MAINTENANT + timedelta(days=1))
    assert lendemain.elements_crees == 12 and lendemain.ecoutes_au_dela_du_plafond == 0


def test_ecoute_sans_carte_nouvelle_passe_toujours():
    depot, joueur = nouveau_joueur()
    importer_ecoutes(depot, joueur, [ecoute(i, i) for i in range(16)], SANS_CHANCE, MAINTENANT)  # 48 cartes
    reecoute = importer_ecoutes(depot, joueur, [ecoute(0, 1000), ecoute(99, 0)], SANS_CHANCE,
                                MAINTENANT + timedelta(minutes=30))
    assert reecoute.ecoutes_ajoutees == 1 and reecoute.ecoutes_au_dela_du_plafond == 1  # 48 + 3 > 50


def test_seules_les_cartes_creees_par_le_joueur_comptent():
    depot, joueur = nouveau_joueur()
    autre = depot.joueur_par_spotify("sp2", "Autre")
    importer_ecoutes(depot, autre, [ecoute(i, i) for i in range(16)], SANS_CHANCE, MAINTENANT)
    resultat = importer_ecoutes(depot, joueur, [ecoute(i, i) for i in range(16, 32)], SANS_CHANCE, MAINTENANT)
    assert resultat.elements_crees == 48 and resultat.ecoutes_au_dela_du_plafond == 0


def test_interrupteur_de_l_administrateur_prioritaire():
    suspendue = appliquer(SANS_CHANCE, {"catalogue.creation_cartes_active": False})[0]
    depot, joueur = nouveau_joueur(40)
    resultat = importer_ecoutes(depot, joueur, [ecoute(i, i) for i in range(5)], suspendue, MAINTENANT)
    assert resultat.elements_crees == 0 and crees_par(depot, joueur) == 0 and resultat.ecoutes_ignorees == 5


# --- Chance d'obtenir une carte à sa création ---


def test_chance_de_0_ou_100_pour_cent():
    depot, joueur = nouveau_joueur()
    assert importer_ecoutes(depot, joueur, [ecoute(1)], SANS_CHANCE, MAINTENANT).cartes_obtenues == ()
    toujours = appliquer(REGLAGES, {"progression.statistiques.chance_obtenir_creation_pct": {"1": 100}})[0]
    resultat = importer_ecoutes(depot, joueur, [ecoute(2)], toujours, MAINTENANT)
    assert len(resultat.cartes_obtenues) == 3 and set(depot.collection(joueur)) == set(resultat.cartes_obtenues)


def test_carte_creee_par_un_autre_joueur_jamais_obtenue():
    toujours = appliquer(REGLAGES, {"progression.statistiques.chance_obtenir_creation_pct": {"1": 100}})[0]
    depot, joueur = nouveau_joueur()
    autre = depot.joueur_par_spotify("sp2", "Autre")
    importer_ecoutes(depot, autre, [ecoute(1)], SANS_CHANCE, MAINTENANT)
    assert importer_ecoutes(depot, joueur, [ecoute(1, 1)], toujours, MAINTENANT).cartes_obtenues == ()
    assert depot.collection(joueur) == {}


def test_carte_obtenue_rapporte_l_xp_d_une_nouvelle_carte():
    toujours = appliquer(REGLAGES, {"progression.statistiques.chance_obtenir_creation_pct": {"1": 100}})[0]
    depot, joueur = nouveau_joueur()
    importer_ecoutes(depot, joueur, [ecoute(1)], toujours, MAINTENANT)
    assert synchroniser_xp(depot, joueur, depot.entites_catalogue(), toujours, MAINTENANT) > 0
    sources = {g.source for g, _ in depot.journal_xp(joueur)}
    assert "nouvelle_carte" in sources


@pytest.mark.parametrize("niveau", [1, 10, 25, 40])
def test_probabilite_mesuree_par_simulation(niveau):
    """30 000 cartes créées (sans plafond) : la part obtenue suit la statistique du joueur."""
    reglages = appliquer(REGLAGES, {"progression.statistiques.cartes_creees_par_jour": {"1": 100_000}})[0]
    depot, joueur = nouveau_joueur(niveau)
    resultat = importer_ecoutes(depot, joueur, [ecoute(i, i) for i in range(10_000)], reglages, MAINTENANT,
                                random.Random(niveau))
    attendu = stat_joueur("chance_obtenir_creation_pct", niveau, reglages)
    mesure = 100 * len(resultat.cartes_obtenues) / resultat.elements_crees
    print(f"\nNiveau {niveau} : {mesure:.2f} % obtenues (attendu {attendu} %) sur {resultat.elements_crees} cartes créées")
    assert resultat.elements_crees == 30_000
    assert mesure == pytest.approx(attendu, abs=0.6)
