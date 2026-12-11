import random
from dataclasses import replace

import pytest

from musytaste import coherence
from musytaste.booster import (
    atteint_rarete_visee,
    bonus_pitie,
    emplacements,
    facteur_usure,
    poids_carte,
    taux_avec_pitie,
    taux_emplacement,
    tirer_booster,
    tirer_rarete,
)
from musytaste.catalogue import Carte
from musytaste.reglages import charger
from musytaste.stats_joueur import stat_joueur

REGLAGES = charger()
ORDRE = REGLAGES["raretes"]["ordre"]
# Catalogue fictif avec toutes les raretés, pour tester les taux et garanties indépendamment du catalogue réel.
CATALOGUE = [Carte(f"test:{r}:{i}", f"Carte {i}", "morceau", "Morceau", r) for r in ORDRE for i in range(3)]


def tous_les_taux():
    yield "standard", REGLAGES["raretes"]["taux_standard"]
    for nom, booster in REGLAGES["boosters"].items():
        for i, garantie in enumerate(booster["garanties"]):
            yield f"{nom}[{i}]", taux_emplacement(garantie, REGLAGES)


def test_les_taux_totalisent_100():
    # Règle partagée avec l'écran d'administration (musytaste/coherence.py, tests dans test_coherence.py).
    assert coherence.taux_a_100(REGLAGES) == []


def test_ecoute_ami_superieur_a_decouverte():
    assert coherence.reserves_de_tirage(REGLAGES) == []


def test_catalogue_vide_donne_un_booster_vide():
    assert tirer_booster("catalogue_commun", [], REGLAGES, random.Random(1), niveau=1) == []


def test_repli_rarete_absente_vers_tout_le_catalogue():
    # Catalogue d'aujourd'hui : uniquement des communes. Chaque emplacement donne quand même une carte.
    communes = [c for c in CATALOGUE if c.rarete == "commune"]
    rng = random.Random(3)
    for _ in range(200):
        booster = tirer_booster("catalogue_commun", communes, REGLAGES, rng, niveau=1)
        assert len(booster) == stat_joueur("cartes_par_booster.catalogue_commun", 1, REGLAGES)
        assert all(c in communes for c in booster)


def test_la_rarete_tiree_est_respectee_quand_elle_existe():
    # Communes et rares seulement. Dernier emplacement : rare tirée dans 80 % des cas → carte rare ;
    # épique ou légendaire tirée (20 %) → ni épique ni mieux : dernier recours, tout le catalogue.
    catalogue = [c for c in CATALOGUE if c.rarete in ("commune", "rare")]
    rng = random.Random(5)
    n = 5000
    rares = sum(tirer_booster("catalogue_commun", catalogue, REGLAGES, rng, niveau=1)[-1].rarete == "rare" for _ in range(n))
    part_rare = REGLAGES["boosters"]["catalogue_commun"]["garanties"][-1]["taux"]["rare"]
    assert 100 * rares / n >= part_rare - 2


@pytest.mark.parametrize("niveau", [1, 10, 25, 50])
@pytest.mark.parametrize("type_booster", ["mon_catalogue", "catalogue_commun", "ecoute"])
def test_nombre_de_cartes_egal_a_la_statistique_du_joueur(type_booster, niveau):
    attendu = stat_joueur(f"cartes_par_booster.{type_booster}", niveau, REGLAGES)
    assert len(tirer_booster(type_booster, CATALOGUE, REGLAGES, random.Random(1), niveau=niveau)) == attendu


def test_le_booster_de_demo_a_un_nombre_fixe_de_cartes():
    assert len(tirer_booster("demo", CATALOGUE, REGLAGES, random.Random(1))) == REGLAGES["boosters"]["demo"]["cartes"]


def test_sans_niveau_un_booster_de_joueur_est_refuse():
    with pytest.raises(ValueError, match="niveau"):
        tirer_booster("catalogue_commun", CATALOGUE, REGLAGES, random.Random(1))


@pytest.mark.parametrize("niveau", [1, 10, 25, 50])
@pytest.mark.parametrize("type_booster", ["mon_catalogue", "catalogue_commun", "ecoute"])
def test_cartes_en_plus_au_taux_standard_garanties_en_dernier(type_booster, niveau):
    """Plus de cartes : plus d'emplacements standard ; les garanties ne changent pas et restent à la fin."""
    garanties = REGLAGES["boosters"][type_booster]["garanties"]
    liste = emplacements(type_booster, niveau, REGLAGES)
    standard = stat_joueur(f"cartes_par_booster.{type_booster}", niveau, REGLAGES) - len(garanties)
    assert liste == [{"taux": "standard"}] * standard + garanties


@pytest.mark.parametrize("type_booster", ["mon_catalogue", "catalogue_commun", "demo"])
def test_garanties_des_boosters_du_jour(type_booster):
    """Avant-dernière carte : Peu commune ou mieux ; dernière : Rare ou mieux."""
    rng = random.Random(7)
    for _ in range(2000):
        booster = tirer_booster(type_booster, CATALOGUE, REGLAGES, rng, niveau=1)
        assert ORDRE.index(booster[-2].rarete) >= ORDRE.index("peu_commune")
        assert ORDRE.index(booster[-1].rarete) >= ORDRE.index("rare")


def test_simulation_des_taux_standard():
    taux = REGLAGES["raretes"]["taux_standard"]
    rng = random.Random(42)
    n = 100_000
    tirages = [tirer_rarete(taux, rng) for _ in range(n)]
    for rarete, attendu in taux.items():
        observe = 100 * tirages.count(rarete) / n
        assert observe == pytest.approx(attendu, abs=0.5), rarete


# --- Usure : une carte souvent tirée pèse moins dans sa rareté ---

USURE = REGLAGES["tirage"]["usure"]


def test_facteur_usure_doux_avec_plancher():
    demi_vie, plancher = USURE["demi_vie_tirages"], USURE["plancher"]
    assert facteur_usure(0, REGLAGES) == 1
    assert facteur_usure(demi_vie, REGLAGES) == pytest.approx(plancher + (1 - plancher) / 2)
    valeurs = [facteur_usure(n, REGLAGES) for n in range(0, 20 * demi_vie, 7)]
    assert all(a > b for a, b in zip(valeurs, valeurs[1:]))  # toujours décroissant
    assert facteur_usure(10**9, REGLAGES) >= plancher > 0  # jamais impossible à tirer


def test_les_poids_se_multiplient():
    conf = REGLAGES["tirage"]
    usee = Carte("test:usee", "Usée", "morceau", "Morceau", "commune", tirages=10**6)
    assert poids_carte(usee, REGLAGES, possedee=True) == pytest.approx(
        facteur_usure(usee.tirages, REGLAGES) * conf["poids_carte_possedee"]
    )
    assert poids_carte(usee, REGLAGES, possedee=True) > 0
    neuve = replace(usee, tirages=0)
    assert poids_carte(neuve, REGLAGES, souhaitee=True, tendance=True) == pytest.approx(
        conf["poids_souhait_ami"] * conf["poids_tendance_groupe"]
    )


def test_l_usure_ne_change_pas_la_rarete_tiree():
    # Les communes très tirées restent aussi souvent communes : seul leur poids dans leur rareté baisse.
    usees = [replace(c, tirages=10**6) if c.rarete == "commune" else c for c in CATALOGUE]
    n = 20_000
    rng = random.Random(11)
    communes = sum(tirer_booster("catalogue_commun", usees, REGLAGES, rng, niveau=1)[0].rarete == "commune" for _ in range(n))
    assert 100 * communes / n == pytest.approx(REGLAGES["raretes"]["taux_standard"]["commune"], abs=1.5)


def test_simulation_effet_du_compteur_sur_la_repartition():
    """100 000 boosters : chaque carte d'une même rareté sort en proportion de son facteur d'usure."""
    demi_vie = USURE["demi_vie_tirages"]
    compteurs = [0, demi_vie, 2 * demi_vie, 4 * demi_vie, 20 * demi_vie]
    catalogue = [Carte(f"test:{n}", f"Carte {n}", "morceau", "Morceau", "commune", tirages=n) for n in compteurs]
    rng = random.Random(21)
    vus = {c.id: 0 for c in catalogue}
    for _ in range(100_000):
        for carte in tirer_booster("catalogue_commun", catalogue, REGLAGES, rng, niveau=1):
            vus[carte.id] += 1
    total, poids_total = sum(vus.values()), sum(facteur_usure(n, REGLAGES) for n in compteurs)
    print("\nRépartition selon le compteur (tirages : observé / attendu)")
    for carte in catalogue:
        observe, attendu = 100 * vus[carte.id] / total, 100 * facteur_usure(carte.tirages, REGLAGES) / poids_total
        print(f"  {carte.tirages:>5} : {observe:5.2f} % / {attendu:5.2f} %")
        assert observe == pytest.approx(attendu, abs=0.5)
    assert vus["test:0"] > vus[f"test:{demi_vie}"] > vus[f"test:{20 * demi_vie}"]


# --- Pitié : un peu plus de chances d'Épique après des boosters sans Épique ---

PITIE = REGLAGES["tirage"]["pitie"]


def test_bonus_de_pitie_progressif_puis_plafonne():
    assert bonus_pitie(0, REGLAGES) == 0
    assert bonus_pitie(1, REGLAGES) == PITIE["pas_pct"]
    assert bonus_pitie(3, REGLAGES) == pytest.approx(min(3 * PITIE["pas_pct"], PITIE["max_pct"]))
    assert bonus_pitie(10_000, REGLAGES) == PITIE["max_pct"]


def test_pitie_reste_legere():
    # Effet discret : au plus quelques points, sur une rareté qui existe.
    assert PITIE["rarete_visee"] in ORDRE
    assert 0 < PITIE["pas_pct"] <= PITIE["max_pct"] <= 5


@pytest.mark.parametrize("nom,taux", list(tous_les_taux()))
def test_pitie_deplace_le_bonus_vers_la_rarete_visee(nom, taux):
    bonus = PITIE["max_pct"]
    ajuste = taux_avec_pitie(taux, bonus, REGLAGES)
    assert sum(ajuste.values()) == pytest.approx(100), nom
    assert set(ajuste) == set(taux), nom  # aucune rareté ajoutée : les garanties restent celles de l'emplacement
    assert all(v >= 0 for v in ajuste.values()), nom
    gagne = sum(ajuste[r] - taux[r] for r in taux if atteint_rarete_visee(r, REGLAGES))
    basses = sum(taux[r] for r in taux if not atteint_rarete_visee(r, REGLAGES))
    assert gagne == pytest.approx(min(bonus, basses) if basses else 0), nom


def test_sans_bonus_les_taux_ne_changent_pas():
    taux = REGLAGES["raretes"]["taux_standard"]
    assert taux_avec_pitie(taux, 0, REGLAGES) == taux


def test_garanties_conservees_avec_pitie_maximale():
    rng = random.Random(8)
    for _ in range(2000):
        booster = tirer_booster("catalogue_commun", CATALOGUE, REGLAGES, rng, PITIE["max_pct"], niveau=1)
        assert ORDRE.index(booster[-2].rarete) >= ORDRE.index("peu_commune")
        assert ORDRE.index(booster[-1].rarete) >= ORDRE.index("rare")


def simuler_joueur(n: int, pitie: bool, graine: int) -> tuple[dict, float]:
    """Un joueur ouvre n boosters quotidiens d'affilée. Rend le taux de chaque rareté (par carte)
    et la part des boosters avec au moins une carte de la rareté visée."""
    rng = random.Random(graine)
    rates, vus, reussis = 0, {r: 0 for r in ORDRE}, 0
    for _ in range(n):
        booster = tirer_booster("catalogue_commun", CATALOGUE, REGLAGES, rng, bonus_pitie(rates, REGLAGES) if pitie else 0,
                                niveau=1)
        for carte in booster:
            vus[carte.rarete] += 1
        if any(atteint_rarete_visee(c.rarete, REGLAGES) for c in booster):
            rates, reussis = 0, reussis + 1
        else:
            rates += 1
    total = sum(vus.values())
    return {r: 100 * v / total for r, v in vus.items()}, 100 * reussis / n


def test_simulation_taux_de_rarete_avec_et_sans_pitie():
    """100 000 boosters quotidiens : la pitié augmente un peu les Épiques et plus, sans bouleverser les taux."""
    n = 100_000
    sans, reussis_sans = simuler_joueur(n, pitie=False, graine=31)
    avec, reussis_avec = simuler_joueur(n, pitie=True, graine=31)
    visee = PITIE["rarete_visee"]
    print(f"\nTaux par carte sur {n} boosters quotidiens (sans pitié -> avec pitié)")
    for r in ORDRE:
        print(f"  {r:<11} {sans[r]:6.2f} % -> {avec[r]:6.2f} %")
        assert abs(avec[r] - sans[r]) < 1, r  # chaque rareté bouge de moins d'un point
    print(f"  boosters avec {visee} ou mieux : {reussis_sans:.1f} % -> {reussis_avec:.1f} %")
    assert reussis_sans < reussis_avec < reussis_sans + 5
    assert avec["commune"] < sans["commune"]
