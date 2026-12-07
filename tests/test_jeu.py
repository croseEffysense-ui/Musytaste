import random
from datetime import datetime, timedelta, timezone

import pytest

from musytaste.catalogue import catalogue_demo
from musytaste.depot import DepotMemoire
from musytaste.jeu import (
    BoosterDejaOuvert,
    exemplaires_max,
    jour_de_jeu,
    ouvrir_booster_quotidien,
)
from musytaste.reglages import charger

REGLAGES = charger()
CATALOGUE = catalogue_demo(REGLAGES)
UTC = timezone.utc


def nouveau_joueur():
    depot = DepotMemoire()
    return depot, depot.joueur_par_spotify("sp1", "Testeur")


def test_le_meme_compte_spotify_donne_le_meme_joueur():
    depot = DepotMemoire()
    assert depot.joueur_par_spotify("sp1", "A") == depot.joueur_par_spotify("sp1", "A bis")
    assert depot.joueur_par_spotify("sp2", "B") != depot.joueur_par_spotify("sp1", "A")


def test_un_seul_booster_quotidien_par_jour():
    depot, joueur = nouveau_joueur()
    matin = datetime(2026, 12, 8, 8, 0, tzinfo=UTC)
    ouvrir_booster_quotidien(depot, joueur, CATALOGUE, REGLAGES, random.Random(1), matin)
    with pytest.raises(BoosterDejaOuvert):
        ouvrir_booster_quotidien(depot, joueur, CATALOGUE, REGLAGES, random.Random(2), matin + timedelta(hours=10))
    ouvrir_booster_quotidien(depot, joueur, CATALOGUE, REGLAGES, random.Random(3), matin + timedelta(days=1))


def test_le_jour_change_a_minuit_heure_de_paris():
    # 23 h 30 UTC le 7 décembre = 0 h 30 le 8 décembre à Paris (UTC+1 en hiver)
    assert jour_de_jeu(datetime(2026, 12, 7, 23, 30, tzinfo=UTC), REGLAGES).day == 8
    depot, joueur = nouveau_joueur()
    ouvrir_booster_quotidien(depot, joueur, CATALOGUE, REGLAGES, random.Random(1), datetime(2026, 12, 7, 22, 0, tzinfo=UTC))
    ouvrir_booster_quotidien(depot, joueur, CATALOGUE, REGLAGES, random.Random(2), datetime(2026, 12, 7, 23, 30, tzinfo=UTC))


def test_les_cartes_entrent_dans_la_collection():
    depot, joueur = nouveau_joueur()
    cartes = ouvrir_booster_quotidien(depot, joueur, CATALOGUE, REGLAGES, random.Random(1), datetime.now(UTC))
    collection = depot.collection(joueur)
    assert set(collection) == {c.id for c in cartes}
    assert sum(collection.values()) == len(cartes)


def test_exemplaires_plafonnes_au_stock_maximum():
    depot, joueur = nouveau_joueur()
    for _ in range(20):
        depot.ajouter_carte(joueur, "carte-x", exemplaires_max(REGLAGES))
    assert depot.collection(joueur)["carte-x"] == 1 + REGLAGES["doublons"]["stock_max_par_carte"]


def test_outil_de_test_ignore_la_limite():
    depot, joueur = nouveau_joueur()
    maintenant = datetime.now(UTC)
    for graine in range(3):
        ouvrir_booster_quotidien(depot, joueur, CATALOGUE, REGLAGES, random.Random(graine), maintenant, ignorer_limite=True)
