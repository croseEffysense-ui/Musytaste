"""Remise en ordre de la base (analyse de décembre 2026) : un test par correction.

P1 ouverture de booster atomique · P7 ancienne fonction ajouter_carte · P8 index en double ·
P9 index des clés étrangères · P12 purge des sessions expirées · P13 format des identifiants de carte ·
P14 lectures regroupées · P15 date de mise à jour du jeton Spotify.
"""

import random
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from musytaste import jeu
from musytaste.catalogue import cartes
from musytaste.depot import DepotMemoire, DepotSupabase
from musytaste.ecoutes import ecoutes_simulees
from musytaste.jeu import importer_ecoutes, ouvrir_booster_quotidien
from musytaste.progression import GainXP
from musytaste.reglages import charger
from joueurs_de_test import boosters_des_le_niveau_1

# Ces tests comptent l'XP au point près, avec des joueurs neufs (niveau 1).
REGLAGES = boosters_des_le_niveau_1(charger())
UTC = timezone.utc
MAINTENANT = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
RACINE = Path(__file__).resolve().parent.parent
SCHEMA = (RACINE / "supabase" / "schema.sql").read_text(encoding="utf-8")
MIGRATIONS = RACINE / "supabase" / "migrations"
MIGRATION = (MIGRATIONS / "20261213090000_base_de_donnees.sql").read_text(encoding="utf-8")
NETTOYAGE = (MIGRATIONS / "20261213100000_nettoyage_apres_deploiement.sql").read_text(encoding="utf-8")
SANS_COMMENTAIRES = lambda t: re.sub(r"--.*", "", t)  # noqa: E731
OUVRIR_9 = "ouvrir_booster(uuid, text, text, text[], int, jsonb, int, timestamptz, jsonb)"
OUVRIR_8 = "ouvrir_booster(uuid, text, text, text[], int, jsonb, int, timestamptz)"
OUVRIR_10 = "ouvrir_booster(uuid, text, text, text[], int, jsonb, int, timestamptz, jsonb, jsonb)"
MIGRATION_XP = (MIGRATIONS / "20261214090000_xp_carte_par_carte.sql").read_text(encoding="utf-8")
OUVRIR_11 = "ouvrir_booster(uuid, text, text, text[], int, jsonb, int, timestamptz, jsonb, jsonb, smallint[])"
MIGRATION_SUPPRESSION = (MIGRATIONS / "20261220090000_suppression_compte.sql").read_text(encoding="utf-8")


def bloc(texte: str, debut: str, fin: str) -> str:
    i = texte.index(debut)
    return texte[i:texte.index(fin, i) + len(fin)]


def joueur_avec_catalogue():
    depot = DepotMemoire()
    joueur = depot.joueur_par_spotify("sp1", "Testeur")
    importer_ecoutes(depot, joueur, ecoutes_simulees(REGLAGES, random.Random(0), MAINTENANT), REGLAGES, MAINTENANT)
    return depot, joueur, cartes(depot.entites_catalogue(), REGLAGES)


class Enregistreur:
    """Faux client Supabase qui note chaque requête : (table, [(méthode, arguments), …])."""

    def __init__(self, donnees=None):
        self.requetes, self.rpcs, self.donnees = [], [], donnees or []

    def table(self, nom):
        appels = []
        self.requetes.append((nom, appels))
        client = self

        class Requete:
            def __getattr__(self, methode):
                def appel(*args, **options):
                    appels.append((methode, args, options))
                    return self
                return appel

            def execute(self):
                return type("Reponse", (), {"data": client.donnees})()

        return Requete()

    def rpc(self, nom, parametres):
        self.rpcs.append((nom, parametres))
        return self.table(None)


# --- P1 : ouverture de booster en une seule opération ---


class DepotEspion(DepotMemoire):
    """Note les écritures faites en dehors de `ouvrir_booster` (elles ne seraient pas dans la même transaction)."""

    def __init__(self):
        super().__init__()
        self.dans_ouverture, self.hors_ouverture, self.gains_recus = False, [], None

    def ouvrir_booster(self, *args, **options):
        self.gains_recus = list(args[8]) if len(args) > 8 else options.get("gains_xp")
        self.dans_ouverture = True
        try:
            return super().ouvrir_booster(*args, **options)
        finally:
            self.dans_ouverture = False

    def _noter(self, nom):
        if not self.dans_ouverture:
            self.hors_ouverture.append(nom)

    def compter_tirages(self, carte_ids):
        self._noter("compter_tirages")
        return super().compter_tirages(carte_ids)

    def marquer_premier_tirage(self, carte_ids, joueur_id, moment):
        self._noter("marquer_premier_tirage")
        return super().marquer_premier_tirage(carte_ids, joueur_id, moment)

    def gagner_xp(self, joueur_id, gains, moment):
        self._noter("gagner_xp")
        return super().gagner_xp(joueur_id, gains, moment)


def test_booster_quotidien_ecrit_tout_dans_l_ouverture():
    _, _, catalogue = joueur_avec_catalogue()
    depot = DepotEspion()
    joueur = depot.joueur_par_spotify("sp2", "Espion")
    tirees = ouvrir_booster_quotidien(depot, joueur, catalogue, REGLAGES, random.Random(1), MAINTENANT)
    assert depot.hors_ouverture == []
    cles = {g.cle for g in depot.gains_recus}
    assert any(c.startswith("booster_quotidien:") for c in cles)  # XP du booster horaire dans la même opération
    assert depot.xp_joueur(joueur) == sum(g.montant for g in depot.gains_recus)
    assert len(tirees) > 0


def test_ouverture_memoire_compte_marque_et_donne_l_xp():
    depot, joueur, catalogue = joueur_avec_catalogue()
    carte = catalogue[0].id
    ouverture = depot.ouvrir_booster(
        joueur, "quotidien", "quotidien:2026-12-13", [carte, carte], 6, {}, 0, MAINTENANT,
        [GainXP("nouvelle_carte", f"carte:{carte}", 5)],
    )
    entite = next(e for e in depot.entites_catalogue() if e.carte_id == carte)
    assert ouverture is not None
    assert entite.tirages == 2 and entite.premier_tirage_par == joueur
    assert depot.xp_joueur(joueur) == 5


def test_booster_deja_enregistre_ne_compte_rien_de_plus():
    depot, joueur, catalogue = joueur_avec_catalogue()
    carte = catalogue[0].id
    gains = [GainXP("nouvelle_carte", f"carte:{carte}", 5)]
    depot.ouvrir_booster(joueur, "quotidien", "quotidien:2026-12-13", [carte], 6, {}, 0, MAINTENANT, gains)
    assert depot.ouvrir_booster(joueur, "quotidien", "quotidien:2026-12-13", [carte], 6, {}, 0, MAINTENANT, gains) is None
    assert next(e for e in depot.entites_catalogue() if e.carte_id == carte).tirages == 1
    assert depot.xp_joueur(joueur) == 5


def test_supabase_envoie_les_gains_d_xp_a_la_fonction_d_ouverture():
    client = Enregistreur({"booster_id": 7, "mouvements": []})
    DepotSupabase(client).ouvrir_booster(
        "j", "quotidien", "c", ["artiste:x"], 6, {}, 0, MAINTENANT,
        [GainXP("nouvelle_carte", "carte:artiste:x", 5), GainXP("apercu", "apercu:0", 0)],
    )
    assert len(client.rpcs) == 1  # un seul appel : tirages, premier tirage et XP sont faits par la base
    nom, parametres = client.rpcs[0]
    assert nom == "ouvrir_booster"
    assert parametres["p_gains_xp"] == [{"source": "nouvelle_carte", "cle": "carte:artiste:x", "montant": 5}]


def test_supabase_rend_les_premiers_tirages_du_booster():
    """La fonction SQL rend déjà les cartes dont c'est le premier tirage du jeu : gommette « 1er » du booster."""
    client = Enregistreur({"booster_id": 7, "mouvements": [], "premiers_tirages": ["artiste:x"]})
    ouverture = DepotSupabase(client).ouvrir_booster("j", "quotidien", "c", ["artiste:x", "artiste:y"], 6, {}, 1, MAINTENANT)
    assert ouverture.premiers_tirages == ["artiste:x"]
    assert "'premiers_tirages', v_premiers" in SCHEMA


def test_fonction_sql_d_ouverture_fait_tout_dans_la_transaction():
    # Version de la migration 20261220090000 (suppression de compte), qui reprend celle des cartes qui résistent.
    fonction = bloc(MIGRATION_SUPPRESSION, "-- Ouvre un booster en une seule transaction", f"{OUVRIR_11} to service_role;")
    assert fonction in SCHEMA  # même version dans le schéma et la migration
    corps = fonction[fonction.index("begin"):]
    for appel in ("perform compter_tirages(p_cartes)", "from marquer_premier_tirage(p_cartes, p_joueur, p_moment)",
                  "gagner_xp(p_joueur,", "for update nowait"):
        assert appel in corps, appel
    # Rien n'est compté si le booster est déjà enregistré : le « return null » vient avant.
    assert corps.index("return null") < corps.index("compter_tirages")
    assert f"revoke execute on function {OUVRIR_11}" in fonction
    assert OUVRIR_8 not in SCHEMA and OUVRIR_9 not in SCHEMA and OUVRIR_10 not in SCHEMA


def test_ancienne_ouverture_gardee_puis_supprimee_apres_deploiement():
    code = SANS_COMMENTAIRES(MIGRATION)
    assert "drop function if exists ouvrir_booster" not in code  # l'app en ligne l'utilise encore
    nettoyage = SANS_COMMENTAIRES(NETTOYAGE)
    assert nettoyage.strip().startswith("begin;") and nettoyage.strip().endswith("commit;")
    assert f"to_regprocedure('public.{OUVRIR_9}') is null" in nettoyage  # garde-fou
    assert f"drop function if exists {OUVRIR_8};" in nettoyage


def test_migration_sans_perte_de_donnees():
    code = SANS_COMMENTAIRES(MIGRATION).lower()
    assert code.strip().startswith("begin;") and code.strip().endswith("commit;")
    assert "raise exception" in code
    for interdit in ("truncate", "delete from", "drop table", "drop column"):
        assert interdit not in code, interdit
    # Seules suppressions : l'ancienne fonction, l'index en double et les contraintes recréées juste après.
    assert set(re.findall(r"drop (\w+) if exists", code)) <= {"function", "index", "constraint"}
    noms = sorted(Path(f).name for f in MIGRATIONS.glob("*.sql"))
    assert noms.index("20261213090000_base_de_donnees.sql") + 1 == noms.index(
        "20261213100000_nettoyage_apres_deploiement.sql"
    )


def test_bloc_d_integrite_identique_dans_le_schema_et_la_migration():
    integrite = bloc(MIGRATION, "-- Intégrité et index", "-- Fin du bloc d'intégrité.")
    assert integrite in SCHEMA


# --- P7 : ancienne fonction ajouter_carte ---


def test_ancienne_fonction_ajouter_carte_supprimee():
    for texte in (SCHEMA, MIGRATION):
        assert "drop function if exists ajouter_carte(uuid, text, int);" in texte
    assert "function ajouter_carte(p_joueur uuid, p_carte text, p_max int)" not in SCHEMA


# --- P8 : index en double ---


def test_pas_d_index_en_double_sur_l_historique_des_reglages():
    assert "historique_reglages_date on" not in SCHEMA
    assert "drop index if exists historique_reglages_date;" in MIGRATION


# --- P9 : index des clés étrangères ---

# Petites tables de l'administrateur (une ligne, ou quelques modifications) : pas d'index utile.
SANS_INDEX = {("administrateur", "joueur_id"), ("reglages_modifies", "modifie_par"), ("historique_reglages", "auteur")}


def test_chaque_cle_etrangere_est_en_tete_d_un_index():
    code = SANS_COMMENTAIRES(SCHEMA)
    etrangeres, en_tete = set(), set()  # (table, colonne)
    for table, corps in re.findall(r"create table if not exists (\w+) \((.*?)\n\);", code, re.S):
        etrangeres |= {(table, c) for c in re.findall(r"^\s*(\w+) [^\n]*references", corps, re.M)}
        en_tete |= {(table, c) for c in re.findall(r"^\s*(\w+) [^\n]*primary key", corps, re.M)}
        en_tete |= {(table, c) for c in re.findall(r"(?:primary key|unique) \((\w+)", corps)}
    etrangeres |= set(re.findall(r"alter table (\w+) add column if not exists (\w+) [^;]*references", code))
    en_tete |= set(re.findall(r"create (?:unique )?index if not exists \w+ on (\w+) \((\w+)", code))
    manquantes = etrangeres - en_tete - SANS_INDEX
    assert manquantes == set(), manquantes
    assert ("sessions", "joueur_id") in en_tete and ("ecoutes", "morceau_id") in en_tete


# --- P12 : purge des sessions expirées ---


def test_nouvelle_session_efface_les_sessions_expirees_du_joueur():
    depot = DepotMemoire()
    depot.creer_session("a-expiree", "a", MAINTENANT - timedelta(days=1), MAINTENANT - timedelta(days=31))
    depot.creer_session("a-valide", "a", MAINTENANT + timedelta(days=5), MAINTENANT - timedelta(days=25))
    depot.creer_session("b-expiree", "b", MAINTENANT - timedelta(days=1), MAINTENANT - timedelta(days=31))
    depot.creer_session("a-nouvelle", "a", MAINTENANT + timedelta(days=30), MAINTENANT)
    assert set(depot._sessions) == {"a-valide", "b-expiree", "a-nouvelle"}  # seul le joueur concerné est purgé


def test_supabase_purge_les_sessions_expirees_du_joueur():
    client = Enregistreur([{}])
    DepotSupabase(client).creer_session("e", "joueur-1", MAINTENANT + timedelta(days=30), MAINTENANT)
    (table, purge), (table2, creation) = client.requetes
    assert table == table2 == "sessions"
    assert purge == [("delete", (), {}), ("eq", ("joueur_id", "joueur-1"), {}), ("lt", ("expire_le", MAINTENANT.isoformat()), {})]
    assert creation[0][0] == "insert"


# --- P13 : format des identifiants de carte ---

FORMAT = r"^(artiste|album|morceau):.+"


def test_format_des_identifiants_de_carte_controle_par_la_base():
    for texte in (SCHEMA, MIGRATION):
        assert f"add constraint collection_carte_id_format\n    check (carte_id ~ '{FORMAT}') not valid;" in texte
        assert f"check (carte_id is null or carte_id ~ '{FORMAT}') not valid;" in texte
        assert "validate constraint collection_carte_id_format" in texte


def test_les_cartes_du_catalogue_respectent_le_format():
    _, _, catalogue = joueur_avec_catalogue()
    assert catalogue and all(re.match(FORMAT, c.id) for c in catalogue)


# --- P14 : lectures regroupées ---


def test_fiche_joueur_en_une_lecture():
    depot = DepotMemoire()
    joueur = depot.joueur_par_spotify("sp1", "Testeur")
    depot.definir_pseudo(joueur, "Camille")
    depot.gagner_xp(joueur, [GainXP("nouvelle_carte", "carte:a", 5)], MAINTENANT)
    assert depot.fiche_joueur(joueur) == ("Camille", 5, 0)

    client = Enregistreur([{"pseudo": "Camille", "xp": 5, "vinyles": 40}])
    assert DepotSupabase(client).fiche_joueur("j") == ("Camille", 5, 40)
    assert len(client.requetes) == 1 and client.requetes[0][1][0] == ("select", ("pseudo, xp, vinyles",), {})
    assert DepotSupabase(Enregistreur([])).fiche_joueur("inconnu") == (None, 0, 0)


def test_collection_et_obtentions_en_une_lecture():
    depot = DepotMemoire()
    depot.ajouter_carte("j", "artiste:a", 6, MAINTENANT)
    depot.ajouter_carte("j", "artiste:a", 6, MAINTENANT + timedelta(hours=1))
    assert depot.collection_et_obtentions("j") == ({"artiste:a": 2}, {"artiste:a": MAINTENANT})

    client = Enregistreur([{"carte_id": "artiste:a", "exemplaires": 2, "premiere_obtention": MAINTENANT.isoformat()}])
    assert DepotSupabase(client).collection_et_obtentions("j") == ({"artiste:a": 2}, {"artiste:a": MAINTENANT})
    assert len(client.requetes) == 1


def test_maitrise_sans_relire_les_obtentions():
    depot, joueur, catalogue = joueur_avec_catalogue()
    depot.ajouter_carte(joueur, catalogue[0].id, 6, MAINTENANT)
    attendu = jeu.maitrises(depot, joueur, depot.entites_catalogue(), REGLAGES)
    obtentions = depot.collection_et_obtentions(joueur)[1]
    depot.obtentions = lambda _: (_ for _ in ()).throw(AssertionError("obtentions relues"))
    assert jeu.maitrises(depot, joueur, depot.entites_catalogue(), REGLAGES, obtentions) == attendu


# --- P15 : date de mise à jour du jeton Spotify ---


def test_jeton_spotify_date_de_mise_a_jour():
    client = Enregistreur()
    avant = datetime.now(UTC)
    DepotSupabase(client).enregistrer_jeton_spotify("j", "jeton")
    (methode, (ligne,), options), = [a for a in client.requetes[0][1] if a[0] == "upsert"]
    assert options == {"on_conflict": "joueur_id"}
    assert datetime.fromisoformat(ligne["maj_le"]) >= avant

    depot = DepotMemoire()
    depot.enregistrer_jeton_spotify("j", "jeton")
    assert depot._jetons_spotify["j"]["maj_le"] >= avant


# --- P2 et P3 : catalogue et historique d'écoute gardés en mémoire ---


class Horloge:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def depot_avec_horloge(donnees=None):
    from musytaste.depot import DUREE_CACHE_S

    client, horloge = Enregistreur(donnees or []), Horloge()
    return DepotSupabase(client, horloge), client, horloge, DUREE_CACHE_S


def test_catalogue_lu_une_fois_puis_garde_en_memoire():
    depot, client, horloge, duree = depot_avec_horloge()
    depot.entites_catalogue()
    lectures = len(client.requetes)
    depot.entites_catalogue()
    assert len(client.requetes) == lectures  # deuxième clic : rien n'est relu
    horloge.t += duree
    depot.entites_catalogue()
    assert len(client.requetes) == 2 * lectures  # passé la durée du cache : relu


def test_ecritures_de_l_app_vident_le_cache_du_catalogue():
    from musytaste.catalogue import Entite

    ecritures = (  # (réponse de la base, écriture)
        ([], lambda d: d.enregistrer_lot([Entite("artiste", "sim:a", "A", "commune")], "j", MAINTENANT)),
        ({"booster_id": 1, "mouvements": []},
         lambda d: d.ouvrir_booster("j", "quotidien", "c", ["artiste:sim:a"], 6, {}, 0, MAINTENANT)),
        (None, lambda d: d.compter_tirages(["artiste:sim:a"])),
        ([{"carte_id": "artiste:sim:a"}], lambda d: d.marquer_premier_tirage(["artiste:sim:a"], "j", MAINTENANT)),
    )
    for reponse, ecrire in ecritures:
        depot, client, _, _ = depot_avec_horloge()
        depot.entites_catalogue()
        assert depot._cache_catalogue is not None
        client.donnees = reponse
        ecrire(depot)
        assert depot._cache_catalogue is None


def test_historique_garde_en_memoire_et_vide_a_l_import_du_joueur():
    from musytaste.ecoutes import EcouteHistorique

    depot, client, horloge, duree = depot_avec_horloge()
    depot.historique("a")
    depot.historique("b")
    lectures = len(client.requetes)
    depot.historique("a")
    assert len(client.requetes) == lectures
    depot.enregistrer_ecoutes("a", [EcouteHistorique("spotify:track:x", MAINTENANT, 60, "spotify", "haute")])
    lectures = len(client.requetes)
    depot.historique("b")
    assert len(client.requetes) == lectures  # l'import de « a » ne touche pas le cache de « b »
    depot.historique("a")
    assert len(client.requetes) == lectures + 1  # « a » est relu
    horloge.t += duree
    depot.historique("a")
    assert set(depot._cache_historique) == {"a"}  # l'entrée périmée de « b » est oubliée


# --- P10 : comptage estimé pour l'indicateur de la base ---


def test_indicateur_de_la_base_compte_par_estimation():
    client = Enregistreur()
    DepotSupabase(client).verifier()
    _, appels = client.requetes[0]
    assert appels[0] == ("select", ("*",), {"count": "estimated", "head": True})
