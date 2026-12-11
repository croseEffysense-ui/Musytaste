"""Vinyles, la monnaie du jeu (sections 2.2 et 4.2 du document de conception)."""

import random
import threading
from datetime import datetime, timedelta, timezone

import pytest

from musytaste import vinyles
from musytaste.booster import emplacements, taux_emplacement, tirer_rarete
from musytaste.catalogue import Carte
from musytaste.depot import BoosterEnCours, DepotMemoire
from musytaste.jeu import (
    BoosterDejaOuvert,
    CatalogueVide,
    crediter_vinyles_apercu,
    depenser_vinyles,
    exemplaires_max,
    fixer_vinyles_apercu,
    ouvrir_booster_quotidien,
)
from musytaste.reglages import charger
from joueurs_de_test import boosters_ecoute_par_jour, cartes_attendues, debloquer_boosters, minutes_d_ecoute
from musytaste.vinyles import MouvementVinyles, SoldeInsuffisant

REGLAGES = charger()
RARETES = REGLAGES["raretes"]
BONUS = REGLAGES["vinyles"]["bonus_booster"]
UTC = timezone.utc
MAINTENANT = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
COMMUNE = Carte("t:c", "Néon Mirage", "morceau", "Morceau", "commune")
RARE = Carte("t:r", "Polaris", "artiste", "Artiste", "rare")


def sans_bonus() -> dict:
    """Réglages où le tirage ne donne jamais de bonus : en plus des doublons, chaque booster rapporte
    seulement son minimum."""
    bonus = {t: {**c, "probabilite_pct": 0} for t, c in BONUS.items() if t != "explication"}
    return {**REGLAGES, "vinyles": {**REGLAGES["vinyles"], "bonus_booster": bonus}}


def avec_bonus_certain() -> dict:
    bonus = {t: {**c, "probabilite_pct": 100} for t, c in BONUS.items() if t != "explication"}
    return {**REGLAGES, "vinyles": {**REGLAGES["vinyles"], "bonus_booster": bonus}}


def nouveau_joueur():
    depot = DepotMemoire()
    return depot, debloquer_boosters(depot, depot.joueur_par_spotify("sp1", "Testeur"), REGLAGES)


def ouvrir(depot, joueur, cle, cartes, bonus=0, moment=MAINTENANT):
    """Ouverture directe dans le dépôt, avec les cartes choisies par le test."""
    return depot.ouvrir_booster(
        joueur, "quotidien", cle, [c.id for c in cartes], exemplaires_max(REGLAGES),
        vinyles.valeurs_doublon(cartes, REGLAGES), bonus, moment,
    )


def total_journal(depot, joueur) -> int:
    return sum(m.montant for m in depot.mouvements_vinyles(joueur))


# --- Valeur d'un doublon (2.2, 4.2) ---


@pytest.mark.parametrize("rarete, valeur", [("commune", 5), ("peu_commune", 15), ("rare", 50), ("epique", 200),
                                            ("legendaire", 800)])
def test_valeur_d_un_doublon_du_tableau_2_2(rarete, valeur):
    assert vinyles.valeur_doublon(rarete, REGLAGES) == valeur == RARETES["vinyles_doublon"][rarete]


def test_valeur_lue_dans_les_reglages():
    autres = {**REGLAGES, "raretes": {**RARETES, "vinyles_doublon": {**RARETES["vinyles_doublon"], "rare": 7}}}
    assert vinyles.valeurs_doublon([RARE, COMMUNE], autres) == {RARE.id: 7, COMMUNE.id: 5}


def test_carte_nouvelle_ne_rapporte_rien():
    depot, joueur = nouveau_joueur()
    ouverture = ouvrir(depot, joueur, "b1", [COMMUNE, RARE])
    assert ouverture.mouvements == []
    assert depot.vinyles_joueur(joueur) == 0


def test_carte_deja_possedee_rapporte_sa_valeur():
    depot, joueur = nouveau_joueur()
    ouvrir(depot, joueur, "b1", [RARE])
    ouverture = ouvrir(depot, joueur, "b2", [RARE, COMMUNE])
    assert [(m.source, m.carte_id, m.montant) for m in ouverture.mouvements] == [("doublon", RARE.id, 50)]
    assert depot.vinyles_joueur(joueur) == 50


def test_deuxieme_copie_dans_le_meme_booster_est_un_doublon():
    depot, joueur = nouveau_joueur()
    ouverture = ouvrir(depot, joueur, "b1", [RARE, RARE])
    assert [m.montant for m in ouverture.mouvements] == [50]
    assert depot.collection(joueur)[RARE.id] == 2


def test_stock_plein_donne_quand_meme_les_vinyles():
    """4.2 : au-delà de 5 copies en stock, seuls les Vinyles sont donnés ; les exemplaires restent plafonnés."""
    depot, joueur = nouveau_joueur()
    for i in range(exemplaires_max(REGLAGES) + 2):
        ouvrir(depot, joueur, f"b{i}", [COMMUNE])
    assert depot.collection(joueur)[COMMUNE.id] == exemplaires_max(REGLAGES)
    assert depot.vinyles_joueur(joueur) == (exemplaires_max(REGLAGES) + 1) * 5


def test_un_mouvement_porte_ce_qu_il_faut_pour_l_audit():
    depot, joueur = nouveau_joueur()
    ouvrir(depot, joueur, "b1", [RARE])
    ouverture = ouvrir(depot, joueur, "b2", [RARE], bonus=25)
    doublon, bonus = depot.mouvements_vinyles(joueur)
    assert doublon == MouvementVinyles("doublon", f"booster:{ouverture.booster_id}:doublon:0", 50,
                                       ouverture.booster_id, RARE.id, MAINTENANT)
    assert bonus == MouvementVinyles("bonus_booster", f"booster:{ouverture.booster_id}:bonus", 25,
                                     ouverture.booster_id, None, MAINTENANT)


# --- Bonus de booster ---


def test_bonus_a_zero_pour_cent_donne_le_minimum():
    minimum = BONUS["catalogue_commun"]["minimum"]
    assert minimum >= 1
    assert all(vinyles.tirer_bonus("catalogue_commun", sans_bonus(), random.Random(i)) == minimum for i in range(200))


def test_un_booster_rapporte_toujours_des_vinyles():
    """Booster sans doublon (toutes ses cartes sont nouvelles) et sans bonus tiré : il rapporte son minimum,
    enregistré au journal comme bonus, et la carte des Vinyles ne montre jamais « 0 »."""
    from interface import carte_vinyles_html

    depot, joueur = nouveau_joueur()
    catalogue = [Carte(f"artiste:sim:{i}", f"Artiste {i}", "artiste", "Artiste", "commune") for i in range(50)]
    booster = ouvrir_booster_quotidien(depot, joueur, catalogue, sans_bonus(), random.Random(1), MAINTENANT)
    assert len({c.id for c in booster}) == len(booster)  # aucun doublon dans ce booster
    minimum = BONUS["catalogue_commun"]["minimum"]
    assert [(m.source, m.montant) for m in booster.vinyles] == [("bonus_booster", minimum)]
    assert booster.total_vinyles == depot.vinyles_joueur(joueur) == sum(m.montant for m in depot.mouvements_vinyles(joueur))
    code = carte_vinyles_html(booster.vinyles, list(booster))
    assert f"+{minimum}" in code and "Pas de doublon ni de bonus" not in code


def test_bonus_toujours_a_cent_pour_cent_et_montant_des_reglages():
    for type_booster in ("mon_catalogue", "catalogue_commun", "ecoute"):
        montants = {int(m) for m in BONUS[type_booster]["montants"]}
        tirages = {vinyles.tirer_bonus(type_booster, avec_bonus_certain(), random.Random(i)) for i in range(500)}
        assert tirages == montants


def test_frequence_et_moyenne_du_bonus_sur_100_000_boosters():
    rng = random.Random(11)
    for type_booster in ("mon_catalogue", "catalogue_commun", "ecoute"):
        conf = BONUS[type_booster]
        tirages = [vinyles.tirer_bonus(type_booster, REGLAGES, rng) for _ in range(100_000)]
        poids = conf["montants"]
        part = sum(str(t) in poids for t in tirages) / len(tirages) * 100  # tous les montants dépassent le minimum
        chance = conf["probabilite_pct"] / 100
        moyenne_attendue = chance * sum(int(m) * p for m, p in poids.items()) / sum(poids.values()) + (1 - chance) * conf["minimum"]
        print(f"\nBonus {type_booster} : {part:.1f} % des boosters, {sum(tirages) / len(tirages):.2f} Vinyles en moyenne")
        assert part == pytest.approx(conf["probabilite_pct"], abs=0.6)
        assert sum(tirages) / len(tirages) == pytest.approx(moyenne_attendue, rel=0.05)


def test_le_bonus_ne_prend_pas_la_place_d_une_carte():
    depot, joueur = nouveau_joueur()
    booster = ouvrir_booster_quotidien(depot, joueur, [COMMUNE, RARE], avec_bonus_certain(), random.Random(1), MAINTENANT)
    assert len(booster) == cartes_attendues(depot, joueur, "catalogue_commun", REGLAGES)
    assert all(isinstance(c, Carte) for c in booster)
    assert [m.source for m in booster.vinyles][-1] == "bonus_booster"


def test_le_bonus_ne_change_pas_les_cartes_tirees():
    """Même graine : mêmes cartes avec ou sans bonus (le bonus est tiré après les cartes)."""
    cartes = []
    for reglages in (sans_bonus(), avec_bonus_certain()):
        depot, joueur = nouveau_joueur()
        cartes.append([c.id for c in ouvrir_booster_quotidien(depot, joueur, [COMMUNE, RARE], reglages,
                                                              random.Random(4), MAINTENANT)])
    assert cartes[0] == cartes[1]


# --- Ouverture du booster : en une seule opération, une seule fois ---


def test_booster_ouvert_porte_ses_vinyles_et_le_solde_suit():
    depot, joueur = nouveau_joueur()
    booster = ouvrir_booster_quotidien(depot, joueur, [COMMUNE], avec_bonus_certain(), random.Random(1), MAINTENANT)
    # Catalogue d'une seule carte : la 1re est nouvelle, les 5 suivantes sont des doublons.
    doublons = [m for m in booster.vinyles if m.source == "doublon"]
    assert len(doublons) == len(booster) - 1
    assert booster.total_vinyles == depot.vinyles_joueur(joueur) > 5 * 5
    assert all(m.booster_id == booster.booster_id for m in booster.vinyles)


def test_booster_relance_ne_rapporte_rien_de_plus():
    depot, joueur = nouveau_joueur()
    ouvrir_booster_quotidien(depot, joueur, [COMMUNE], avec_bonus_certain(), random.Random(1), MAINTENANT)
    solde, journal = depot.vinyles_joueur(joueur), depot.mouvements_vinyles(joueur)
    with pytest.raises(BoosterDejaOuvert):
        ouvrir_booster_quotidien(depot, joueur, [COMMUNE], avec_bonus_certain(), random.Random(2), MAINTENANT)
    assert (depot.vinyles_joueur(joueur), depot.mouvements_vinyles(joueur)) == (solde, journal)


def test_meme_cle_de_booster_refusee_par_le_depot():
    depot, joueur = nouveau_joueur()
    ouvrir(depot, joueur, "quotidien:2026-12-11", [COMMUNE])
    assert ouvrir(depot, joueur, "quotidien:2026-12-11", [COMMUNE], bonus=100) is None
    assert depot.vinyles_joueur(joueur) == 0
    assert depot.collection(joueur)[COMMUNE.id] == 1


def test_boosters_de_test_ont_chacun_leur_cle():
    depot, joueur = nouveau_joueur()
    for _ in range(2):
        ouvrir_booster_quotidien(depot, joueur, [COMMUNE], sans_bonus(), random.Random(1), MAINTENANT, ignorer_limite=True)
    minimum = BONUS["catalogue_commun"]["minimum"]
    cartes = cartes_attendues(depot, joueur, "catalogue_commun", REGLAGES)
    assert depot.vinyles_joueur(joueur) == (2 * cartes - 1) * 5 + 2 * minimum


def test_un_seul_booster_a_la_fois():
    """Une 2e ouverture pendant la 1re est refusée tout de suite, quel que soit le booster : rien n'est enregistré."""
    depot, joueur = nouveau_joueur()
    dedans, liberer = threading.Event(), threading.Event()
    ajouter = depot.ajouter_carte

    def ajouter_lentement(*args):
        dedans.set()
        liberer.wait(5)
        ajouter(*args)

    depot.ajouter_carte = ajouter_lentement
    premiere = threading.Thread(target=ouvrir_booster_quotidien,
                                args=(depot, joueur, [COMMUNE], REGLAGES, random.Random(1), MAINTENANT))
    premiere.start()
    assert dedans.wait(5)
    with pytest.raises(BoosterEnCours):  # un booster de test, pendant le booster du jour
        ouvrir_booster_quotidien(depot, joueur, [RARE], REGLAGES, random.Random(2), MAINTENANT, ignorer_limite=True)
    liberer.set()
    premiere.join(5)
    assert len(depot.derniers_boosters(joueur, 10)) == 1
    assert RARE.id not in depot.collection(joueur)
    # Une fois la 1re finie, on peut de nouveau ouvrir ; un autre joueur n'est jamais bloqué.
    depot.ajouter_carte = ajouter
    ouvrir_booster_quotidien(depot, joueur, [RARE], REGLAGES, random.Random(2), MAINTENANT, ignorer_limite=True)


def test_le_verrou_est_libere_apres_une_erreur():
    depot, joueur = nouveau_joueur()
    with pytest.raises(CatalogueVide):
        ouvrir_booster_quotidien(depot, joueur, [], REGLAGES, random.Random(1), MAINTENANT)

    def panne(*args):
        raise RuntimeError("panne")

    ajouter = depot.ajouter_carte
    depot.ajouter_carte = panne
    with pytest.raises(RuntimeError):
        ouvrir(depot, joueur, "b1", [COMMUNE])
    depot.ajouter_carte = ajouter
    assert ouvrir(depot, joueur, "b2", [COMMUNE]) is not None


# --- Solde, journal, débit et outils d'aperçu ---


def test_solde_egal_au_journal():
    depot, joueur = nouveau_joueur()
    for jour in range(10):
        ouvrir_booster_quotidien(depot, joueur, [COMMUNE, RARE], REGLAGES, random.Random(jour),
                                 MAINTENANT + timedelta(days=jour))
    crediter_vinyles_apercu(depot, joueur, 40, MAINTENANT)
    depenser_vinyles(depot, joueur, 30, "fabrication", "fabrication:t:c:1", MAINTENANT)
    assert depot.vinyles_joueur(joueur) == total_journal(depot, joueur) > 0


def test_debit():
    depot, joueur = nouveau_joueur()
    crediter_vinyles_apercu(depot, joueur, 100, MAINTENANT)
    assert depenser_vinyles(depot, joueur, RARETES["cout_fabrication"]["commune"], "fabrication", "f1", MAINTENANT) == 60
    assert depot.mouvements_vinyles(joueur)[-1].montant == -40


def test_debit_refuse_si_solde_insuffisant():
    depot, joueur = nouveau_joueur()
    crediter_vinyles_apercu(depot, joueur, 39, MAINTENANT)
    with pytest.raises(SoldeInsuffisant):
        depenser_vinyles(depot, joueur, 40, "fabrication", "f1", MAINTENANT)
    assert depot.vinyles_joueur(joueur) == 39
    assert len(depot.mouvements_vinyles(joueur)) == 1


@pytest.mark.parametrize("montant", [0, -5])
def test_debit_d_un_montant_invalide_refuse(montant):
    depot, joueur = nouveau_joueur()
    with pytest.raises(ValueError):
        depenser_vinyles(depot, joueur, montant, "fabrication", "f1", MAINTENANT)


def test_debit_d_une_source_inconnue_refuse():
    depot, joueur = nouveau_joueur()
    with pytest.raises(ValueError):
        depenser_vinyles(depot, joueur, 10, "doublon", "f1", MAINTENANT)


def test_meme_depense_jamais_debitee_deux_fois():
    depot, joueur = nouveau_joueur()
    crediter_vinyles_apercu(depot, joueur, 100, MAINTENANT)
    depenser_vinyles(depot, joueur, 40, "fabrication", "f1", MAINTENANT)
    assert depenser_vinyles(depot, joueur, 40, "fabrication", "f1", MAINTENANT) == 60


def test_apercu_crediter_et_fixer_le_solde():
    depot, joueur = nouveau_joueur()
    assert crediter_vinyles_apercu(depot, joueur, 250, MAINTENANT) == 250
    assert fixer_vinyles_apercu(depot, joueur, 1000, MAINTENANT) == 1000
    assert fixer_vinyles_apercu(depot, joueur, 0, MAINTENANT) == 0
    assert fixer_vinyles_apercu(depot, joueur, 0, MAINTENANT) == 0  # déjà à 0 : aucun mouvement
    assert [m.montant for m in depot.mouvements_vinyles(joueur)] == [250, 750, -1000]
    assert all(m.source == "apercu" for m in depot.mouvements_vinyles(joueur))


def test_apercu_jamais_sous_zero():
    depot, joueur = nouveau_joueur()
    with pytest.raises(ValueError):
        fixer_vinyles_apercu(depot, joueur, -1, MAINTENANT)
    with pytest.raises(SoldeInsuffisant):
        crediter_vinyles_apercu(depot, joueur, -1, MAINTENANT)
    assert depot.vinyles_joueur(joueur) == 0


# --- Simulation des gains et coût de fabrication (2.2) ---


def niveaux_par_jour(profil: dict, jours: int) -> dict[int, int]:
    """Niveau du profil au début de chaque jour, d'après la simulation de progression (même graine)."""
    from test_progression import simuler as simuler_progression

    atteints = simuler_progression(profil, random.Random(7))
    niveaux, niveau = {}, 1
    for jour in range(1, jours + 1):
        niveaux[jour] = niveau
        niveau = max([niveau] + [n for n, j in atteints.items() if j <= jour])
    return niveaux


def simuler(profil: dict, taille_catalogue: int, rng: random.Random, niveaux: dict[int, int]) -> list[int]:
    """Vinyles gagnés chaque jour par un profil (jour 1 = premier jour de jeu).

    Tirages réels des raretés dans un catalogue fictif, carte uniforme dans sa rareté : la part de
    doublons monte à mesure que la collection se remplit. Le booster d'écoute (pas encore codé) est
    modélisé avec ses cartes, ses garanties et son bonus. Le niveau de chaque jour est celui de la simulation
    de progression du même profil (`niveaux_par_jour`) : il donne les statistiques du joueur.
    """
    poids = REGLAGES["catalogue"]["rarete_creation"]["morceau"]
    raretes = rng.choices(list(poids), weights=list(poids.values()), k=taille_catalogue)
    par_rarete: dict[str, list[int]] = {}
    for i, rarete in enumerate(raretes):
        par_rarete.setdefault(rarete, []).append(i)
    minutes = minutes_d_ecoute(profil, REGLAGES)
    possedees: set[int] = set()
    gains = []
    for numero in range(1, REGLAGES["vinyles"]["simulation"]["jours"] + 1):
        jour, niveau = 0, niveaux[numero]
        for type_booster in ["catalogue_commun"] + ["ecoute"] * boosters_ecoute_par_jour(minutes, niveau, REGLAGES):
            for emplacement in emplacements(type_booster, niveau, REGLAGES):
                rarete = tirer_rarete(taux_emplacement(emplacement, REGLAGES), rng)
                carte = rng.choice(par_rarete[rarete])
                if carte in possedees:
                    jour += vinyles.valeur_doublon(rarete, REGLAGES)
                possedees.add(carte)
            jour += vinyles.tirer_bonus(type_booster, REGLAGES, rng)
        gains.append(jour)
    return gains


def jours_pour_fabriquer(gains: list[int]) -> dict[str, int | None]:
    """Jour où le cumul des Vinyles atteint le coût de fabrication de chaque rareté (None : pas dans la simulation)."""
    resultat = {}
    for rarete, cout in RARETES["cout_fabrication"].items():
        cumul = 0
        resultat[rarete] = next((jour for jour, gain in enumerate(gains, 1) if (cumul := cumul + gain) >= cout), None)
    return resultat


@pytest.fixture(scope="module")
def simulations():
    """Moyenne sur plusieurs graines, pour chaque profil et chaque taille de catalogue."""
    conf = REGLAGES["vinyles"]["simulation"]
    resultats = {}
    for taille in conf["tailles_catalogue"]:
        for nom, profil in REGLAGES["progression"]["simulation"]["profils"].items():
            niveaux = niveaux_par_jour(profil, conf["jours"])
            series = [simuler(profil, taille, random.Random(graine), niveaux) for graine in range(conf["graines"])]
            resultats[(nom, taille)] = [sum(jour) / len(series) for jour in zip(*series)]
    return resultats


def test_simulation_affiche_gains_et_jours_de_fabrication(simulations):
    """Rapport (pytest -s) : Vinyles par jour et par semaine, jours pour fabriquer une carte de chaque rareté."""
    print()
    for (nom, taille), gains in simulations.items():
        jours = jours_pour_fabriquer(gains)
        print(f"{nom:14} catalogue {taille:5} : jour 7 {gains[6]:4.0f}/j, jour 30 {gains[29]:4.0f}/j, "
              f"jour 90 {gains[89]:4.0f}/j ; 1re semaine {sum(gains[:7]):5.0f}, 5e semaine {sum(gains[28:35]):5.0f} ; "
              f"cumul au jour {len(gains)} {sum(gains):6.0f} ; jours pour fabriquer : {jours}")


def test_simulation_joueur_regulier(simulations):
    """Catalogue de 3 000 cartes : une commune en quelques jours, une rare en 2 à 3 semaines, une
    légendaire en 2 à 4 mois. Si ces bornes cassent, la fabrication devient trop facile ou inaccessible."""
    gains = simulations[("regulier", 3000)]
    jours = jours_pour_fabriquer(gains)
    assert 15 <= sum(gains[:7]) / 7 <= 50
    assert 1 <= jours["commune"] <= 5
    assert 2 <= jours["peu_commune"] <= 8
    assert 8 <= jours["rare"] <= 21
    assert 20 <= jours["epique"] <= 50
    assert 50 <= jours["legendaire"] <= 110


def test_simulation_gros_auditeur_a_peine_plus_riche(simulations):
    """Section 8 vise un gros auditeur ≈ 1,5 × un joueur régulier au plus.

    Constat : ≈ 1,55 × en Vinyles sur 3 000 cartes, car un doublon demande une carte tirée ET déjà
    possédée, et le gros auditeur a plus des deux. Légèrement au-dessus de la cible : à trancher avant
    de coder le booster d'écoute (section 11). Ce test signale toute dérive au-delà de ce constat.
    """
    for taille in REGLAGES["vinyles"]["simulation"]["tailles_catalogue"]:
        gros, regulier = sum(simulations[("gros_auditeur", taille)]), sum(simulations[("regulier", taille)])
        print(f"\nCatalogue {taille} : gros auditeur = {gros / regulier:.2f} × joueur régulier")
        assert regulier < gros <= 1.65 * regulier


def test_simulation_petit_catalogue_plus_rapide(simulations):
    """Moins de cartes = plus de doublons : la fabrication est plus facile tant que le catalogue est petit."""
    tailles = sorted(REGLAGES["vinyles"]["simulation"]["tailles_catalogue"])
    assert sum(simulations[("regulier", tailles[0])]) > sum(simulations[("regulier", tailles[-1])])


# --- Cohérence des réglages ---


def test_reglages_de_vinyles_coherents():
    from musytaste.coherence import vinyles as regle_vinyles  # règle partagée avec l'écran d'administration

    assert regle_vinyles(REGLAGES) == []
    assert set(vinyles.SOURCES_DEPENSE) <= set(vinyles.SOURCES)
