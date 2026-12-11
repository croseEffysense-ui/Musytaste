"""Cartes qui résistent (section 4.5 du document de conception) : selon sa rareté, une carte demande un ou
plusieurs taps avant de se retourner. Le nombre est tiré à l'ouverture et enregistré avec le booster ;
il ne change ni les cartes, ni l'XP, ni les Vinyles."""

import copy
import random
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest

from musytaste import admin, resistance
from musytaste.catalogue import Carte, cartes
from musytaste.coherence import incoherences
from musytaste.depot import DepotMemoire, DepotSupabase
from musytaste.ecoutes import ecoutes_simulees
from musytaste.jeu import (
    BoosterDejaOuvert,
    BoosterOuvert,
    crediter_cartes_retournees,
    importer_ecoutes,
    ouvrir_booster_demo,
    ouvrir_booster_quotidien,
)
from musytaste.demo import jeu_de_demo
from musytaste.reglages import charger
from joueurs_de_test import boosters_des_le_niveau_1

REGLAGES = boosters_des_le_niveau_1(charger())
CHEMIN = "ouverture.taps_pour_retourner"
ORDRE = REGLAGES["raretes"]["ordre"]
MAINTENANT = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)
RACINE = Path(__file__).resolve().parent.parent
SCHEMA = (RACINE / "supabase" / "schema.sql").read_text(encoding="utf-8")
MIGRATION = (RACINE / "supabase" / "migrations" / "20261219090000_cartes_resistantes.sql").read_text(encoding="utf-8")
SANS_COMMENTAIRES = lambda t: re.sub(r"--.*", "", t)  # noqa: E731
SIMULATION = 100_000  # cartes tirées par rareté


def avec_table(table: dict) -> dict:
    reglages = copy.deepcopy(REGLAGES)
    reglages["ouverture"]["taps_pour_retourner"] = table
    return reglages


def table_valide(**lignes) -> dict:
    """Table du fichier, avec quelques lignes remplacées."""
    return {**copy.deepcopy(REGLAGES["ouverture"]["taps_pour_retourner"]), **lignes}


def carte(rarete: str) -> Carte:
    return Carte(f"artiste:test:{rarete}", "Test", "artiste", "Artiste", rarete)


def joueur_avec_catalogue(depot=None):
    depot = depot or DepotMemoire()
    joueur = depot.joueur_par_spotify("sp", "Testeur")
    importer_ecoutes(depot, joueur, ecoutes_simulees(REGLAGES, random.Random(0), MAINTENANT), REGLAGES, MAINTENANT,
                     random.Random(1))  # raretés du catalogue : les mêmes à chaque appel
    return depot, joueur, cartes(depot.entites_catalogue(), REGLAGES)


# --- Validation de la table ---


def test_la_table_du_fichier_est_valide():
    assert resistance.erreurs_table(REGLAGES["ouverture"]["taps_pour_retourner"], ORDRE) == []
    assert not [p for p in incoherences(REGLAGES) if "Taps" in p]


def test_la_table_du_fichier_est_modifiable_comme_un_tableau():
    champ = {c.chemin: c for c in admin.champs(REGLAGES)}[CHEMIN]
    assert champ.genre == "taps" and champ.section == "Ouverture des boosters"
    # Pas un champ par rareté : la table se modifie d'un bloc.
    assert not any(c.chemin.startswith(CHEMIN + ".") for c in admin.champs(REGLAGES))


def test_table_valide_acceptee_avec_une_colonne_de_plus():
    table = {r: ligne + [100] for r, ligne in table_valide().items()}
    assert admin.valider(REGLAGES, {CHEMIN: table}) == []


@pytest.mark.parametrize("table, attendu", [
    (table_valide(rare=[40, 70, 100, 90]), "Rare : la dernière colonne doit valoir 100 %"),
    (table_valide(commune=[90, 100, 100, 99.5]), "Commune : la dernière colonne doit valoir 100 %"),
    (table_valide(epique=[-5, 50, 80, 100]), "Épique, tap 1 : la chance est entre 0 et 100 %"),
    (table_valide(epique=[0, 150, 80, 100]), "Épique, tap 2 : la chance est entre 0 et 100 %"),
    (table_valide(epique=[0, "50", 80, 100]), "Épique, tap 2 : la chance est entre 0 et 100 %"),
    ({r: l for r, l in table_valide().items() if r != "legendaire"}, "il manque la rareté Légendaire"),
    (table_valide(mythique=[100, 100, 100, 100]), "rareté inconnue « mythique »"),
    (table_valide(rare=[40, 100]), "même nombre de colonnes"),
    (table_valide(rare=[]), "au moins une colonne"),
    ({r: [0] * 8 + [100] for r in ORDRE}, "au plus 8 colonnes"),
    ([], "une ligne par rareté"),
])
def test_table_refusee_avant_enregistrement(table, attendu):
    raisons = admin.valider(REGLAGES, {CHEMIN: table})
    assert any(attendu in r for r in raisons), raisons


def test_table_refusee_n_est_pas_enregistree():
    depot = DepotMemoire()
    with pytest.raises(admin.ReglagesRefuses):
        admin.enregistrer(depot, "admin", "admin", {CHEMIN: table_valide(rare=[40, 70, 100, 90])}, REGLAGES, MAINTENANT)
    assert depot.reglages_modifies() == {}


def test_regle_de_coherence_sur_le_fichier():
    """Une table abîmée dans reglages.json est signalée par la règle de cohérence (tests et écran)."""
    reglages = avec_table(table_valide(legendaire=[0, 0, 50, 90]))
    assert any("Taps" in p and "dernière colonne" in p for p in incoherences(reglages))


# --- Tirage ---


def test_une_colonne_a_zero_impose_un_minimum_de_taps():
    reglages = avec_table({r: [0, 0, 100] for r in ORDRE})
    rng = random.Random(1)
    assert {resistance.tirer_taps(r, reglages, rng) for r in ORDRE for _ in range(1000)} == {3}


def test_la_carte_se_retourne_au_plus_tard_a_la_derniere_colonne():
    # Chances très faibles : sans la dernière colonne à 100 %, la carte résisterait presque toujours.
    reglages = avec_table({r: [0.1, 0.1, 0.1, 100] for r in ORDRE})
    for graine in range(20):
        rng = random.Random(graine)
        taps = [resistance.tirer_taps(r, reglages, rng) for r in ORDRE for _ in range(500)]
        assert max(taps) == 4 and min(taps) >= 1


def test_loi_et_resume_de_la_table_du_fichier():
    """Nombre de taps minimum, moyen et maximum de chaque rareté, repris dans la section 4.5."""
    attendus = {
        "commune": (1, 1.1, 2), "peu_commune": (1, 1.3, 2), "rare": (1, 1.78, 3),
        "epique": (2, 2.6, 4), "legendaire": (3, 3.5, 4),
    }
    for rarete, (mini, moyenne, maxi) in attendus.items():
        ligne = REGLAGES["ouverture"]["taps_pour_retourner"][rarete]
        assert sum(resistance.loi_taps(ligne)) == pytest.approx(1)
        resume = resistance.resume(ligne)
        assert resume[0] == mini and resume[1] == pytest.approx(moyenne) and resume[2] == maxi


@pytest.mark.parametrize("rarete", ORDRE)
def test_simulation_de_100000_cartes_par_rarete(rarete):
    """La répartition du nombre de taps suit la table, à un point près."""
    ligne = REGLAGES["ouverture"]["taps_pour_retourner"][rarete]
    rng = random.Random(f"taps:{rarete}")
    comptes = [0] * len(ligne)
    for _ in range(SIMULATION):
        comptes[resistance.tirer_taps(rarete, REGLAGES, rng) - 1] += 1
    for tap, (n, attendue) in enumerate(zip(comptes, resistance.loi_taps(ligne)), start=1):
        assert abs(n / SIMULATION - attendue) < 0.01, (rarete, tap, n / SIMULATION, attendue)
        if attendue == 0:
            assert n == 0, (rarete, tap)  # un 0 % n'arrive jamais


def test_tirage_reproductible_avec_une_graine():
    tirees = [carte(r) for r in ORDRE] * 4
    assert (resistance.taps_du_booster(tirees, REGLAGES, random.Random(7))
            == resistance.taps_du_booster(tirees, REGLAGES, random.Random(7)))


# --- Ouverture : enregistré avec le booster ---


def test_taps_tires_a_l_ouverture_et_enregistres():
    depot, joueur, catalogue = joueur_avec_catalogue()
    booster = ouvrir_booster_quotidien(depot, joueur, catalogue, REGLAGES, random.Random(3), MAINTENANT)
    assert len(booster.taps) == len(booster)
    maximum = len(REGLAGES["ouverture"]["taps_pour_retourner"]["commune"])
    assert all(1 <= t <= maximum for t in booster.taps)
    # Chaque carte respecte le minimum de sa rareté (les 0 en tête de sa ligne).
    for c, t in zip(booster, booster.taps):
        assert t >= resistance.resume(REGLAGES["ouverture"]["taps_pour_retourner"][c.rarete])[0]


def test_resultat_identique_apres_rechargement():
    """Les taps sont relus en base : recharger ou changer d'appareil ne les change pas, et rouvrir le même
    booster ne relance pas le tirage."""
    depot, joueur, catalogue = joueur_avec_catalogue()
    booster = ouvrir_booster_quotidien(depot, joueur, catalogue, REGLAGES, random.Random(3), MAINTENANT)
    assert depot.taps_du_booster(joueur, booster.booster_id) == booster.taps
    for graine in range(5):  # une autre graine ne rouvre pas le booster du jour
        with pytest.raises(BoosterDejaOuvert):
            ouvrir_booster_quotidien(depot, joueur, catalogue, REGLAGES, random.Random(graine), MAINTENANT)
    assert depot.taps_du_booster(joueur, booster.booster_id) == booster.taps


def test_booster_ouvert_avant_la_regle_se_retourne_en_un_tap():
    """Booster déjà ouvert ou en cours au déploiement : aucun tap enregistré, 1 tap par carte."""
    depot, joueur, catalogue = joueur_avec_catalogue()
    ancien = depot.enregistrer_booster(joueur, "quotidien", [c.id for c in catalogue[:3]], MAINTENANT, "ancien")
    assert depot.taps_du_booster(joueur, ancien) == []
    assert BoosterOuvert(catalogue[:3], ancien, taps=depot.taps_du_booster(joueur, ancien)).taps == [1, 1, 1]
    assert BoosterOuvert(catalogue[:3], ancien, taps=[2]).taps == [2, 1, 1]  # valeurs manquantes : 1


def test_xp_et_vinyles_inchanges():
    """Mêmes cartes, même XP mise de côté et mêmes Vinyles avec ou sans cartes qui résistent : les taps sont
    tirés en dernier. Témoin : une table à 100 % au premier tap, qui ne consomme aucun tirage."""
    resultats, taps = [], []
    for table in (REGLAGES["ouverture"]["taps_pour_retourner"], {r: [100] for r in ORDRE}):
        depot, joueur, catalogue = joueur_avec_catalogue()
        reglages = avec_table(table)
        boosters = [ouvrir_booster_quotidien(depot, joueur, catalogue, reglages, random.Random(graine), MAINTENANT,
                                             ignorer_limite=True) for graine in range(30)]
        resultats.append((
            [[c.id for c in b] for b in boosters],
            [[(r.position, r.gain) for r in b.xp_reservee] for b in boosters],
            [[(m.source, m.montant) for m in b.vinyles] for b in boosters],
            depot.xp_joueur(joueur), depot.vinyles_joueur(joueur),
        ))
        taps.append({t for b in boosters for t in b.taps})
    assert resultats[0] == resultats[1]
    assert taps[0] != {1} and taps[1] == {1}  # des cartes résistent ; le témoin n'en fait résister aucune


def test_l_avance_rapide_ignore_les_taps():
    """« Tout révéler » envoie toutes les positions d'un coup, quels que soient les taps restants :
    toute l'XP mise de côté est donnée. La base ne vérifie jamais les taps."""
    depot, joueur, catalogue = joueur_avec_catalogue()
    reglages = avec_table({r: [0, 0, 0, 100] for r in ORDRE})  # 4 taps pour chaque carte
    booster = ouvrir_booster_quotidien(depot, joueur, catalogue, reglages, random.Random(3), MAINTENANT)
    assert set(booster.taps) == {4}
    avant = depot.xp_joueur(joueur)
    apres = crediter_cartes_retournees(depot, joueur, booster.booster_id, list(range(len(booster))), MAINTENANT)
    assert apres - avant == sum(booster.xp_par_carte) > 0
    assert depot.xp_reservee(joueur) == []


def test_booster_de_demo_avec_taps_sans_base():
    jeu = jeu_de_demo(REGLAGES)
    booster = ouvrir_booster_demo(jeu, REGLAGES, random.Random(5))
    assert len(booster) == len(REGLAGES["boosters"]["demo"]["emplacements"]) == len(booster.taps)
    assert not hasattr(booster, "vinyles") and not hasattr(booster, "booster_id")  # rien en base
    reglages = avec_table({r: [0, 100] for r in ORDRE})
    assert set(ouvrir_booster_demo(jeu, reglages, random.Random(5)).taps) == {2}


# --- Supabase ---


class Client:
    """Faux client Supabase : rend `reponse` à la fonction SQL, `lignes` à une lecture de table."""

    def __init__(self, reponse=None, lignes=None):
        self.reponse, self.lignes, self.rpcs, self.lectures = reponse, lignes or [], [], []

    def rpc(self, nom, parametres):
        self.rpcs.append((nom, parametres))
        return self

    def table(self, nom):
        self.lectures.append([nom])
        return self

    def __getattr__(self, methode):  # select, eq, limit… : chaînables
        def appel(*args, **_):
            self.lectures[-1].append((methode, args))
            return self
        return appel

    def execute(self):
        donnees = self.reponse if self.rpcs and len(self.lectures) == 0 else self.lignes
        return type("Reponse", (), {"data": donnees})()


def test_supabase_envoie_et_relit_les_taps():
    client = Client({"booster_id": 9, "mouvements": [], "taps": [1, 3]})
    ouverture = DepotSupabase(client).ouvrir_booster(
        "j", "catalogue_commun", "c", ["artiste:x", "artiste:y"], 6, {}, 0, MAINTENANT, [], [], [1, 3]
    )
    assert client.rpcs[0][1]["p_taps"] == [1, 3]
    assert ouverture.taps == [1, 3]
    relu = DepotSupabase(Client(lignes=[{"taps": [1, 3]}])).taps_du_booster("j", 9)
    assert relu == [1, 3]
    assert DepotSupabase(Client(lignes=[{"taps": []}])).taps_du_booster("j", 9) == []
    assert DepotSupabase(Client(lignes=[])).taps_du_booster("j", 9) == []


def test_supabase_ancienne_reponse_sans_taps():
    """Base pas encore migrée ou ancienne réponse : pas de taps, 1 tap par carte."""
    ouverture = DepotSupabase(Client({"booster_id": 9, "mouvements": []})).ouvrir_booster(
        "j", "catalogue_commun", "c", ["artiste:x"], 6, {}, 0, MAINTENANT
    )
    assert ouverture.taps == []


# --- Schéma et migration ---


def test_colonne_et_parametre_dans_le_schema_et_la_migration():
    colonne = "alter table boosters add column if not exists taps smallint[] not null default '{}' check (1 <= all (taps));"
    for texte in (SCHEMA, MIGRATION):
        assert colonne in texte
        assert "p_taps smallint[] default '{}'" in texte
        assert "insert into boosters (joueur_id, type, cle, cartes, taps, ouvert_le)" in texte
        assert "'taps', to_jsonb(coalesce(p_taps, '{}'))" in texte


def test_migration_sans_perte_de_donnees_et_sans_appel_ambigu():
    code = SANS_COMMENTAIRES(MIGRATION).lower()
    assert code.strip().startswith("begin;") and code.strip().endswith("commit;")
    assert "raise exception" in code
    hors_fonction = code[:code.index("create or replace function ouvrir_booster")]  # la fonction reprend l'ancienne
    for interdit in ("truncate", "delete from", "drop table", "drop column"):
        assert interdit not in hors_fonction, interdit
    # L'ancienne version (10 paramètres) est supprimée avant de créer la nouvelle : l'app encore en ligne,
    # qui n'envoie pas p_taps, tombe sur la nouvelle grâce à la valeur par défaut.
    ancienne = "drop function if exists ouvrir_booster(uuid, text, text, text[], int, jsonb, int, timestamptz, jsonb, jsonb);"
    assert ancienne in code and code.index(ancienne) < code.index("create or replace function ouvrir_booster")
