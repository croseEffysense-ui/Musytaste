import random

import pytest

from musytaste.booster import taux_emplacement, tirer_booster, tirer_rarete
from musytaste.catalogue import catalogue_demo
from musytaste.reglages import charger

REGLAGES = charger()
CATALOGUE = catalogue_demo(REGLAGES)
ORDRE = REGLAGES["raretes"]["ordre"]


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


def test_chaque_rarete_existe_dans_le_catalogue():
    assert {carte.rarete for carte in CATALOGUE} == set(ORDRE)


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
