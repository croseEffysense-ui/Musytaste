import random

import pytest

from musytaste.booster import taux_emplacement, tirer_booster, tirer_rarete
from musytaste.catalogue import Carte
from musytaste.reglages import charger

REGLAGES = charger()
ORDRE = REGLAGES["raretes"]["ordre"]
# Catalogue fictif avec toutes les raretés, pour tester les taux et garanties indépendamment du catalogue réel.
CATALOGUE = [Carte(f"test:{r}:{i}", f"Carte {i}", "morceau", "Morceau", r) for r in ORDRE for i in range(3)]


def tous_les_taux():
    yield "standard", REGLAGES["raretes"]["taux_standard"]
    for nom, booster in REGLAGES["boosters"].items():
        for i, emplacement in enumerate(booster["emplacements"]):
            yield f"{nom}[{i}]", taux_emplacement(emplacement, REGLAGES)


@pytest.mark.parametrize("nom,taux", list(tous_les_taux()))
def test_les_taux_totalisent_100(nom, taux):
    assert sum(taux.values()) == pytest.approx(100), nom


def test_ecoute_ami_superieur_a_decouverte():
    reserves = REGLAGES["tirage"]["reserves"]
    assert reserves["ecoute_ami"] > reserves["decouverte"]
    assert sum(reserves.values()) == 100


def test_catalogue_vide_donne_un_booster_vide():
    assert tirer_booster("quotidien", [], REGLAGES, random.Random(1)) == []


def test_repli_rarete_absente_vers_tout_le_catalogue():
    # Catalogue d'aujourd'hui : uniquement des communes. Chaque emplacement donne quand même une carte.
    communes = [c for c in CATALOGUE if c.rarete == "commune"]
    rng = random.Random(3)
    for _ in range(200):
        booster = tirer_booster("quotidien", communes, REGLAGES, rng)
        assert len(booster) == REGLAGES["boosters"]["quotidien"]["cartes"]
        assert all(c in communes for c in booster)


def test_la_rarete_tiree_est_respectee_quand_elle_existe():
    # Communes et rares seulement. Emplacement 6 : rare tirée dans 80 % des cas → carte rare ;
    # épique ou légendaire tirée (20 %) → repli sur tout le catalogue.
    catalogue = [c for c in CATALOGUE if c.rarete in ("commune", "rare")]
    rng = random.Random(5)
    n = 5000
    rares = sum(tirer_booster("quotidien", catalogue, REGLAGES, rng)[5].rarete == "rare" for _ in range(n))
    part_rare = REGLAGES["boosters"]["quotidien"]["emplacements"][5]["taux"]["rare"]
    assert 100 * rares / n >= part_rare - 2


@pytest.mark.parametrize("type_booster", ["quotidien", "ecoute"])
def test_nombre_de_cartes(type_booster):
    attendu = REGLAGES["boosters"][type_booster]["cartes"]
    assert len(tirer_booster(type_booster, CATALOGUE, REGLAGES, random.Random(1))) == attendu


def test_garanties_du_booster_quotidien():
    rng = random.Random(7)
    for _ in range(2000):
        booster = tirer_booster("quotidien", CATALOGUE, REGLAGES, rng)
        assert ORDRE.index(booster[4].rarete) >= ORDRE.index("peu_commune")
        assert ORDRE.index(booster[5].rarete) >= ORDRE.index("rare")


def test_simulation_des_taux_standard():
    taux = REGLAGES["raretes"]["taux_standard"]
    rng = random.Random(42)
    n = 100_000
    tirages = [tirer_rarete(taux, rng) for _ in range(n)]
    for rarete, attendu in taux.items():
        observe = 100 * tirages.count(rarete) / n
        assert observe == pytest.approx(attendu, abs=0.5), rarete
