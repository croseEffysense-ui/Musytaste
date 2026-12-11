"""Statistiques du joueur (section 6.6 du document de conception) : `musytaste.stats_joueur`, table
`progression.statistiques`, validation, nombre de cartes des boosters, onglet « Niveau », annonce des
montées de niveau et accord avec la documentation."""

import copy
import random
import re
from pathlib import Path

import pytest

from interface import messages_montee_de_niveau, niveau_stats_html
from musytaste import admin, coherence, deblocages
from musytaste.booster import emplacements, taux_emplacement, tirer_booster
from musytaste.catalogue import Carte
from musytaste.deblocages import Deblocage
from musytaste.reglages import appliquer, charger
from musytaste.stats_joueur import (
    Amelioration,
    StatistiqueInconnue,
    ameliorations,
    cles,
    erreurs,
    ligne,
    paliers,
    prochain_niveau_utile,
    prochaine_amelioration,
    stat_joueur,
)

REGLAGES = charger()
MAX = REGLAGES["progression"]["niveau_max"]
PRESENTATION = admin.charger_presentation()
DOC = (Path(__file__).resolve().parent.parent / "docs" / "game-design.md").read_text(encoding="utf-8")
ORDRE = REGLAGES["raretes"]["ordre"]
NIVEAUX_TYPES = (1, 10, 25, 50)


# --- Lecture : niveau 1, palier, juste avant un palier, maximum ---


@pytest.mark.parametrize("cle", cles(REGLAGES))
def test_valeur_au_niveau_1_au_palier_et_au_maximum(cle):
    liste = paliers(cle, REGLAGES)
    assert liste[0][0] == 1
    assert stat_joueur(cle, 1, REGLAGES) == liste[0][1]
    for (niveau, valeur), (suivant, _) in zip(liste, liste[1:] + [(MAX + 1, None)]):
        assert stat_joueur(cle, niveau, REGLAGES) == valeur  # au palier
        assert stat_joueur(cle, suivant - 1, REGLAGES) == valeur  # la valeur tient jusqu'au palier suivant
    assert stat_joueur(cle, MAX, REGLAGES) == liste[-1][1]


def test_valeurs_de_depart():
    """Niveau 1 : les valeurs fixes d'avant la refonte (cartes par booster, échanges, liste, booster d'écoute)."""
    attendu = {"cartes_par_booster.mon_catalogue": 5, "cartes_par_booster.catalogue_commun": 8,
               "cartes_par_booster.ecoute": 2, "recharge.ecoute": 60, "reserve.ecoute": 2,
               "echanges_par_jour": 3, "liste_souhaits_max": 10,
               "recharge.boosters_du_jour": 24, "reserve.boosters_du_jour": 1,
               "cartes_creees_par_jour": 50, "chance_obtenir_creation_pct": 5}
    assert {c: stat_joueur(c, 1, REGLAGES) for c in attendu} == attendu


def test_cles_de_niveau_dans_n_importe_quel_ordre():
    reglages, _ = appliquer(REGLAGES, {"progression.statistiques.echanges_par_jour": {"40": 5, "1": 3, "20": 4}})
    assert [stat_joueur("echanges_par_jour", n, reglages) for n in (1, 19, 20, 39, 40)] == [3, 3, 4, 4, 5]


@pytest.mark.parametrize("cle", ["echange_par_jour", "cartes_par_booster", "cartes_par_booster.demo",
                                 "cartes_par_booster.catalogue_commun.1", "explication"])
def test_cle_inconnue_leve_une_erreur_explicite(cle):
    with pytest.raises(StatistiqueInconnue, match=re.escape(cle)):
        stat_joueur(cle, 10, REGLAGES)


def test_la_table_lue_est_celle_des_reglages_passes():
    """Une statistique changée par l'administrateur s'applique (réglages effectifs, pas le fichier)."""
    modifies, _ = appliquer(REGLAGES, {"progression.statistiques.liste_souhaits_max": {"1": 12, "8": 30}})
    assert stat_joueur("liste_souhaits_max", 7, modifies) == 12 and stat_joueur("liste_souhaits_max", 8, modifies) == 30


# --- Prochaines améliorations et montées de niveau ---


def test_prochaine_amelioration():
    assert prochaine_amelioration("cartes_par_booster.catalogue_commun", 1, REGLAGES) == (10, 9)
    assert prochaine_amelioration("cartes_par_booster.catalogue_commun", 10, REGLAGES) == (25, 10)
    assert prochaine_amelioration("cartes_par_booster.catalogue_commun", MAX, REGLAGES) is None
    assert prochaine_amelioration("recharge.ecoute", 14, REGLAGES) == (15, 50)  # une recharge qui baisse


def test_un_palier_qui_ne_change_rien_n_est_pas_une_amelioration():
    reglages, _ = appliquer(REGLAGES, {"progression.statistiques.echanges_par_jour": {"1": 3, "10": 3, "20": 4}})
    assert prochaine_amelioration("echanges_par_jour", 1, reglages) == (20, 4)
    assert [a.niveau for a in ameliorations(1, MAX, reglages) if a.cle == "echanges_par_jour"] == [20]


def test_ameliorations_d_un_passage_de_niveau():
    assert ameliorations(9, 10, REGLAGES) == [
        Amelioration("cartes_par_booster.mon_catalogue", 10, 5, 6),
        Amelioration("cartes_par_booster.catalogue_commun", 10, 8, 9),
        Amelioration("reserve.boosters_du_jour", 10, 1, 2),
        Amelioration("liste_souhaits_max", 10, 10, 15),
        Amelioration("cartes_creees_par_jour", 10, 50, 75),
        Amelioration("chance_obtenir_creation_pct", 10, 5, 10),
    ]
    assert ameliorations(10, 10, REGLAGES) == [] and ameliorations(12, 5, REGLAGES) == []
    # Plusieurs niveaux d'un coup : chaque palier franchi, dans l'ordre des niveaux.
    plusieurs = ameliorations(1, 25, REGLAGES)
    assert [a.niveau for a in plusieurs] == sorted(a.niveau for a in plusieurs)
    assert Amelioration("liste_souhaits_max", 25, 15, 20) in plusieurs


def test_prochain_niveau_utile():
    assert prochain_niveau_utile(1, REGLAGES) == 10
    assert prochain_niveau_utile(MAX, REGLAGES) is None


def test_message_de_montee_de_niveau_liste_les_statistiques_ameliorees():
    noms, libelles = PRESENTATION["noms"], PRESENTATION["statistiques"]["libelles"]
    messages = messages_montee_de_niveau(deblocages.nouveaux_deblocages(9, 10, REGLAGES), ameliorations(9, 10, REGLAGES),
                                         noms, libelles)
    assert messages == [
        "Niveau 10 débloqué : Fabrication de communes et Fabrication de peu communes · Améliorations : "
        "Cartes par booster (Mon catalogue) 5 → 6, Cartes par booster (Catalogue commun) 8 → 9, "
        "Réserve des boosters du jour 1 → 2, Liste de souhaits 10 cartes → 15 cartes, Cartes créées par jour 50 → 75, "
        "Chance d'obtenir une carte à sa création 5 % → 10 %"
    ]
    # Un niveau qui n'améliore que des statistiques : pas de « débloqué ».
    assert messages_montee_de_niveau([], ameliorations(14, 15, REGLAGES), noms, libelles) == [
        "Niveau 15 : Recharge du booster d'écoute 60 min d'écoute → 50 min d'écoute"
    ]
    # Les seuls déblocages : le message d'avant, inchangé.
    assert messages_montee_de_niveau([Deblocage("echanges", 5)], [], noms, libelles) == [
        f"Niveau 5 débloqué : {noms['echanges']}"]


# --- Verrouillage : seul est_debloque décide ---


def test_statistique_verrouillee_tant_que_sa_fonctionnalite_l_est():
    seuil = deblocages.niveau_requis("echanges", REGLAGES)
    avant = ligne("echanges_par_jour", seuil - 1, REGLAGES)
    assert avant.verrouillee_jusqu_a == seuil and avant.prochaine == (seuil, stat_joueur("echanges_par_jour", seuil, REGLAGES))
    assert ligne("echanges_par_jour", seuil, REGLAGES).verrouillee_jusqu_a is None


def test_aucune_statistique_ne_vaut_zero_pour_dire_verrouille():
    """Les nombres sont des entiers ≥ 1 : le verrouillage reste l'affaire des déblocages (section 6.3)."""
    for cle in cles(REGLAGES):
        assert all(v >= 1 for _, v in paliers(cle, REGLAGES)), cle


# --- Validation ---


def test_reglages_json_valides():
    assert erreurs(REGLAGES) == [] and coherence.statistiques_du_joueur(REGLAGES) == []


@pytest.mark.parametrize("cle,table,raison", [
    ("echanges_par_jour", {"5": 3}, "valeur au niveau 1"),
    ("echanges_par_jour", {"1": 3, "0": 2}, "entre 1 et le niveau maximum"),
    ("echanges_par_jour", {"1": 3, "51": 4}, "entre 1 et le niveau maximum"),
    ("echanges_par_jour", {"1": 0}, "entier d'au moins 1"),
    ("echanges_par_jour", {"1": -2}, "entier d'au moins 1"),
    ("echanges_par_jour", {"1": 1.5}, "entier d'au moins 1"),
    ("echanges_par_jour", {"1": "3"}, "un nombre"),
    ("echanges_par_jour", {"1": 4, "10": 3}, "ne baisse jamais"),
    ("recharge.ecoute", {"1": 45, "10": 60}, "ne remonte jamais"),
])
def test_valeur_refusee(cle, table, raison):
    reglages = copy.deepcopy(REGLAGES)
    noeud = reglages["progression"]["statistiques"]
    *parents, nom = cle.split(".")
    for p in parents:
        noeud = noeud[p]
    noeud[nom] = table
    assert any(raison in e for e in erreurs(reglages)), erreurs(reglages)


def test_probabilite_entre_0_et_100():
    reglages = copy.deepcopy(REGLAGES)
    reglages["progression"]["statistiques"]["chance_obtenir_creation_pct"] = {"1": 0, "10": 100}
    assert erreurs(reglages) == []  # 0 % : désactivé, accepté
    reglages["progression"]["statistiques"]["chance_obtenir_creation_pct"] = {"1": 5, "10": 120}
    assert any("entre 0 et 100" in e for e in erreurs(reglages))


def test_recharge_qui_baisse_acceptee():
    assert erreurs(appliquer(REGLAGES, {"progression.statistiques.recharge.ecoute": {"1": 60, "5": 30}})[0]) == []


def test_validation_par_l_ecran_d_administration():
    """Même règle avant d'enregistrer : les valeurs refusées le sont avec leur raison."""
    raisons = admin.valider(REGLAGES, {"progression.statistiques.cartes_par_booster.mon_catalogue": {"1": 5, "10": 4}})
    assert any("ne baisse jamais" in r for r in raisons)


# --- Nombre de cartes : statistique du joueur, garanties en dernier ---


def taux_attendus(type_booster: str, niveau: int) -> dict[str, float]:
    """Part de chaque rareté par carte : la moyenne des taux de ses emplacements à ce niveau."""
    liste = emplacements(type_booster, niveau, REGLAGES)
    attendus = {r: 0.0 for r in ORDRE}
    for emplacement in liste:
        for rarete, t in taux_emplacement(emplacement, REGLAGES).items():
            attendus[rarete] += t / len(liste)
    return attendus


CATALOGUE = [Carte(f"t:{r}:{i}", f"Carte {i}", "morceau", "Morceau", r) for r in ORDRE for i in range(5)]


@pytest.mark.parametrize("niveau", NIVEAUX_TYPES)
@pytest.mark.parametrize("type_booster", ["mon_catalogue", "catalogue_commun", "ecoute"])
def test_simulation_100000_boosters_par_type_et_niveau(type_booster, niveau):
    """100 000 boosters : nombre de cartes égal à la statistique, garanties tenues, raretés conformes aux taux.
    Rapport (pytest -s) : répartition des raretés par carte et part des boosters avec une Épique ou mieux."""
    n = 100_000
    rng = random.Random(2026 + niveau)
    attendu = stat_joueur(f"cartes_par_booster.{type_booster}", niveau, REGLAGES)
    garanties = REGLAGES["boosters"][type_booster]["garanties"]
    vus, epiques = {r: 0 for r in ORDRE}, 0
    for _ in range(n):
        booster = tirer_booster(type_booster, CATALOGUE, REGLAGES, rng, niveau=niveau)
        assert len(booster) == attendu
        for carte, garantie in zip(booster[-len(garanties):], garanties):
            assert carte.rarete in taux_emplacement(garantie, REGLAGES)  # la garantie est tenue
        for carte in booster:
            vus[carte.rarete] += 1
        epiques += any(ORDRE.index(c.rarete) >= ORDRE.index("epique") for c in booster)
    total = sum(vus.values())
    observes = {r: 100 * vus[r] / total for r in ORDRE}
    print(f"\n{type_booster} niveau {niveau} ({attendu} cartes) : "
          + ", ".join(f"{r} {observes[r]:.1f} %" for r in ORDRE) + f" ; Épique ou mieux : {100 * epiques / n:.1f} %")
    for rarete, part in taux_attendus(type_booster, niveau).items():
        assert observes[rarete] == pytest.approx(part, abs=0.4), rarete


# --- Onglet « Niveau » ---


def test_chaque_statistique_a_son_groupe_et_son_libelle():
    groupes = [c for g in PRESENTATION["statistiques"]["groupes"] for c in g["cles"]]
    for cle in cles(REGLAGES):
        assert groupes.count(cle) == 1, cle
        assert {"court", "long"} <= set(PRESENTATION["statistiques"]["libelles"][cle]), cle


@pytest.mark.parametrize("niveau", NIVEAUX_TYPES)
def test_onglet_niveau_valeur_et_prochaine_amelioration(niveau):
    lignes = {c: ligne(c, niveau, REGLAGES) for c in cles(REGLAGES)}
    page = niveau_stats_html(niveau, lignes, PRESENTATION["statistiques"], prochain_niveau_utile(niveau, REGLAGES))
    assert f"Niveau {niveau}" in page
    for groupe in PRESENTATION["statistiques"]["groupes"]:
        if any(c in lignes for c in groupe["cles"]):
            assert groupe["titre"] in page.replace("&#x27;", "'")
    if niveau == 1:  # boosters du jour (niveau 2) et échanges (niveau 5) encore verrouillés
        assert "🔒 Niveau 2" in page and "8 au niveau 2" in page and "🔒 Niveau 5" in page
    if niveau == 10:
        assert "→ 10 au niveau 25" in page  # Cartes · Catalogue commun : 9 → 10 au niveau 25
    if niveau == MAX:
        assert "→" not in page and "maximum atteint" in page and "toutes vos statistiques sont au maximum" in page


# --- Documentation ---


def test_la_section_6_6_dit_la_meme_chose_que_reglages_json():
    """Tableau de la section 6.6 : une ligne par statistique, avec ses paliers « niveau : valeur »."""
    section = DOC.split("### 6.6", 1)[1].split("\n### ", 1)[0].split("\n## ", 1)[0]
    lignes = {m.group(1): m.group(2) for m in re.finditer(r"^\| `([a-z_.]+)` \|[^|]*\| ([^|]+) \|", section, re.M)}
    assert set(lignes) == set(cles(REGLAGES))
    for cle, texte in lignes.items():
        doc = [(int(n), float(v.replace(",", "."))) for n, v in re.findall(r"(\d+)\s*:\s*([\d,]+)", texte)]
        assert doc == [(n, float(v)) for n, v in paliers(cle, REGLAGES)], cle


# --- Migration des valeurs modifiées par l'administrateur ---

MIGRATION = (Path(__file__).resolve().parent.parent / "supabase" / "migrations"
             / "20261224090000_statistiques_du_joueur.sql").read_text(encoding="utf-8")


def test_migration_en_une_transaction_sans_toucher_aux_donnees_de_jeu():
    code = "\n".join(l for l in MIGRATION.splitlines() if not l.strip().startswith("--"))
    assert code.strip().startswith("begin;") and code.strip().endswith("commit;")
    for table in ("joueurs", "collection", "boosters ", "gains_xp", "mouvements_vinyles", "ecoutes"):
        assert f"from {table}" not in code and f"update {table}" not in code and f"delete from {table}" not in code
    assert "insert into historique_reglages" in code  # chaque changement reste visible dans l'historique


def test_migration_retire_seulement_des_reglages_disparus_et_recopie_les_garanties():
    from musytaste.reglages import lire

    retires = re.findall(r"'((?:boosters|echanges)\.[a-z_.]+)'", MIGRATION)
    assert retires
    for chemin in retires:
        with pytest.raises(KeyError):
            lire(REGLAGES, chemin)
        assert chemin not in {c.chemin for c in admin.champs(REGLAGES)}
    assert "'boosters.%.emplacements'" in MIGRATION and ".garanties" in MIGRATION
    assert all("garanties" in booster for booster in REGLAGES["boosters"].values())
