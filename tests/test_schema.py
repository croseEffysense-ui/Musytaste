"""Cohérence entre le code, le schéma SQL et la migration de réinitialisation."""

import re
from pathlib import Path

from musytaste.depot import TABLES
from musytaste.progression import SOURCES
from musytaste.reglages import charger

RACINE = Path(__file__).resolve().parent.parent
SCHEMA = (RACINE / "supabase" / "schema.sql").read_text(encoding="utf-8")
MIGRATION = (RACINE / "supabase" / "migrations" / "20261208120000_catalogue_dynamique.sql").read_text(encoding="utf-8")
TABLES_CATALOGUE = ("artistes", "albums", "morceaux", "album_artistes", "morceau_artistes")
MIGRATION_MAITRISE = (
    RACINE / "supabase" / "migrations" / "20261208180000_historique_maitrise.sql"
).read_text(encoding="utf-8")
TABLES_MAITRISE = ("ecoutes", "jetons_spotify")
MIGRATION_RARETE = (RACINE / "supabase" / "migrations" / "20261209100000_rarete_tirages.sql").read_text(encoding="utf-8")
TABLES_CARTES = ("artistes", "albums", "morceaux")


def test_chaque_table_du_code_est_dans_le_schema():
    for table in TABLES + TABLES_CATALOGUE:
        assert f"create table if not exists {table} (" in SCHEMA, table


def test_la_migration_cree_le_catalogue():
    for table in TABLES_CATALOGUE:
        assert f"create table if not exists {table} (" in MIGRATION, table
    assert "function marquer_premier_tirage" in MIGRATION


def test_la_migration_vide_les_donnees_des_joueurs_en_une_transaction():
    code = re.sub(r"--.*", "", MIGRATION)  # sans les commentaires
    assert code.strip().startswith("begin;") and code.strip().endswith("commit;")
    vidage = re.search(r"truncate table ([^;]+);", code).group(1)
    for table in ("joueurs", "collection", "boosters", "sessions"):
        assert table in vidage
    assert "cascade" in vidage


def test_la_migration_a_un_garde_fou():
    assert "raise exception" in MIGRATION


def test_tables_du_catalogue_protegees():
    for table in TABLES_CATALOGUE:
        assert f"alter table {table} enable row level security" in SCHEMA
        assert f"alter table {table} enable row level security" in MIGRATION


def test_migration_maitrise_sans_perte_de_donnees():
    code = re.sub(r"--.*", "", MIGRATION_MAITRISE)
    assert code.strip().startswith("begin;") and code.strip().endswith("commit;")
    assert "raise exception" in code
    for interdit in ("truncate", "drop ", "delete from"):
        assert interdit not in code.lower(), interdit


def test_historique_et_jetons_dans_le_schema_et_la_migration():
    for texte in (SCHEMA, MIGRATION_MAITRISE):
        for table in TABLES_MAITRISE:
            assert f"create table if not exists {table} (" in texte, table
            assert f"alter table {table} enable row level security" in texte, table
        assert "primary key (joueur_id, morceau_id, fin)" in texte
        assert "function ajouter_carte(p_joueur uuid, p_carte text, p_max int, p_moment timestamptz)" in texte
        assert "grant execute on function ajouter_carte(uuid, text, int, timestamptz) to service_role" in texte


def test_migration_rarete_en_une_transaction_avec_garde_fou():
    code = re.sub(r"--.*", "", MIGRATION_RARETE)
    assert code.strip().startswith("begin;") and code.strip().endswith("commit;")
    assert "raise exception" in code


def test_migration_rarete_vide_seulement_collections_et_boosters():
    code = re.sub(r"--.*", "", MIGRATION_RARETE)
    vidages = re.findall(r"truncate table ([^;]+);", code)
    assert len(vidages) == 1
    assert {t.strip() for t in vidages[0].replace("restart identity", "").split(",")} == {"collection", "boosters"}
    assert "cascade" not in vidages[0]
    for garde in ("joueurs", "sessions", "ecoutes", "jetons_spotify"):
        assert f"delete from {garde}" not in code and f"drop table {garde}" not in code


def test_compteur_de_tirages_et_toutes_les_raretes():
    ordre = charger()["raretes"]["ordre"]
    raretes_sql = "check (rarete in (" + ", ".join(f"'{r}'" for r in ordre) + "))"
    for texte in (SCHEMA, MIGRATION_RARETE):
        assert "function compter_tirages(p_cartes text[])" in texte
        assert "revoke execute on function compter_tirages(text[]) from public, anon, authenticated" in texte
        assert "tirages = t.tirages + n.fois" in texte  # incrément fait par la base : atomique
        assert texte.count(raretes_sql) == 3
    assert SCHEMA.count("tirages bigint not null default 0 check (tirages >= 0)") == 3
    for table in TABLES_CARTES:
        assert f"alter table {table} add column if not exists tirages bigint not null default 0" in MIGRATION_RARETE


def test_poids_de_la_migration_identiques_aux_reglages():
    # Bornes cumulées du « case » de la migration = poids de catalogue.rarete_creation.
    poids = charger()["catalogue"]["rarete_creation"]
    for categorie in ("artiste", "album", "morceau"):
        assert poids[categorie] == poids["morceau"]
    cumul, bornes = 0, []
    for p in list(poids["morceau"].values())[:-1]:
        cumul += p
        bornes.append(f"t.r < {cumul / 100:.2f}")
    for borne in bornes:
        assert MIGRATION_RARETE.count(borne) == 3, borne


MIGRATION_NIVEAUX = (RACINE / "supabase" / "migrations" / "20261210090000_niveaux_joueurs.sql").read_text(encoding="utf-8")


def test_migration_niveaux_sans_perte_de_donnees():
    code = re.sub(r"--.*", "", MIGRATION_NIVEAUX)
    assert code.strip().startswith("begin;") and code.strip().endswith("commit;")
    assert "raise exception" in code
    for interdit in ("truncate", "drop ", "delete from"):
        assert interdit not in code.lower(), interdit


def test_niveaux_et_pseudo_dans_le_schema_et_la_migration():
    sources = "', '".join(SOURCES)
    # La source « tutoriel » est arrivée ensuite (migration du parcours d'arrivée, tests/test_parcours.py).
    sources_d_alors = "', '".join(s for s in SOURCES if s != "tutoriel")
    for texte, attendues in ((SCHEMA, sources), (MIGRATION_NIVEAUX, sources_d_alors)):
        assert "create table if not exists gains_xp (" in texte
        assert "alter table gains_xp enable row level security" in texte
        assert "unique (joueur_id, cle)" in texte  # la même XP n'est jamais donnée deux fois
        assert f"check (source in ('{attendues}'))" in texte
        assert "add column if not exists xp bigint not null default 0 check (xp >= 0)" in texte
        assert "pseudo_cle text generated always as (lower(pseudo)) stored" in texte
        assert "create unique index if not exists joueurs_pseudo_unique on joueurs (pseudo_cle)" in texte
        assert "function gagner_xp(p_joueur uuid, p_gains jsonb, p_moment timestamptz)" in texte
        assert "on conflict (joueur_id, cle) do nothing" in texte
        assert "revoke execute on function gagner_xp(uuid, jsonb, timestamptz) from public, anon, authenticated" in texte
        assert "grant execute on function gagner_xp(uuid, jsonb, timestamptz) to service_role" in texte


MIGRATION_VINYLES = (RACINE / "supabase" / "migrations" / "20261211090000_vinyles.sql").read_text(encoding="utf-8")


def test_migration_vinyles_sans_perte_de_donnees():
    code = re.sub(r"--.*", "", MIGRATION_VINYLES)
    assert code.strip().startswith("begin;") and code.strip().endswith("commit;")
    assert "raise exception" in code
    for interdit in ("truncate", "drop ", "delete from"):
        assert interdit not in code.lower(), interdit


def test_vinyles_dans_le_schema_et_la_migration():
    from musytaste.vinyles import SOURCES as SOURCES_VINYLES

    sources = "', '".join(SOURCES_VINYLES)
    for texte in (SCHEMA, MIGRATION_VINYLES):
        assert "create table if not exists mouvements_vinyles (" in texte
        assert "alter table mouvements_vinyles enable row level security" in texte
        assert f"check (source in ('{sources}'))" in texte
        assert "constraint joueurs_vinyles_positif check (vinyles >= 0)" in texte  # jamais négatif
        assert "create unique index if not exists boosters_joueur_cle on boosters (joueur_id, cle)" in texte
        # Un seul booster à la fois : verrou sans attente ; un booster relancé n'est pas enregistré deux fois.
        assert "for update nowait" in texte
        assert "on conflict (joueur_id, cle) do nothing" in texte
        fonction = "mouvementer_vinyles(uuid, jsonb, timestamptz)"
        assert f"revoke execute on function {fonction}" in texte
        assert f"grant execute on function {fonction} to service_role" in texte
    # Version de la migration des Vinyles ; le schéma a la version à 9 paramètres (migration 20261213090000).
    ancienne = "ouvrir_booster(uuid, text, text, text[], int, jsonb, int, timestamptz)"
    assert f"grant execute on function {ancienne} to service_role" in MIGRATION_VINYLES
    # Le bloc des Vinyles est le même dans le schéma et la migration, sauf la fonction ouvrir_booster.
    for debut, fin in (
        ("-- Vinyles, la monnaie du jeu", "-- Ouvre un booster en une seule transaction"),
        ("-- Enregistre des mouvements", "grant execute on function mouvementer_vinyles(uuid, jsonb, timestamptz) to service_role;"),
    ):
        extrait = lambda t: t[t.index(debut):t.index(fin)]  # noqa: E731
        assert extrait(SCHEMA) == extrait(MIGRATION_VINYLES)


MIGRATION_REGLAGES = (RACINE / "supabase" / "migrations" / "20261212090000_reglages_admin.sql").read_text(encoding="utf-8")
TABLES_REGLAGES = ("administrateur", "reglages_modifies", "historique_reglages")
FONCTION_REGLAGES = "modifier_reglages(uuid, jsonb, timestamptz)"


def test_migration_reglages_sans_perte_de_donnees():
    code = re.sub(r"--.*", "", MIGRATION_REGLAGES)
    assert code.strip().startswith("begin;") and code.strip().endswith("commit;")
    assert "raise exception 'Migration des Vinyles" in code  # garde-fou
    for interdit in ("truncate", "drop "):
        assert interdit not in code.lower(), interdit
    # Seule suppression : une valeur modifiée remise par défaut, dans la fonction.
    assert re.findall(r"delete from (\w+)", code) == ["reglages_modifies"]


def test_reglages_dans_le_schema_et_la_migration():
    for texte in (SCHEMA, MIGRATION_REGLAGES):
        for table in TABLES_REGLAGES:
            assert f"create table if not exists {table} (" in texte, table
            assert f"alter table {table} enable row level security" in texte, table
        assert "seul boolean primary key default true check (seul)" in texte  # un seul administrateur


def test_seule_la_fonction_ecrit_les_reglages_et_elle_verifie_l_administrateur():
    tables = ", ".join(TABLES_REGLAGES)
    for texte in (SCHEMA, MIGRATION_REGLAGES):
        assert f"revoke all on {tables} from public, anon, authenticated, service_role;" in texte
        assert f"grant select on {tables} to service_role;" in texte  # l'app lit, n'écrit pas directement
        assert "security definer" in texte
        assert "if not exists (select 1 from administrateur where joueur_id = p_auteur) then" in texte
        assert f"revoke execute on function {FONCTION_REGLAGES} from public, anon, authenticated" in texte
        assert f"grant execute on function {FONCTION_REGLAGES} to service_role" in texte
        assert "insert into historique_reglages" in texte  # chaque modification laisse une trace
    # Le message d'erreur est celui que DepotSupabase traduit en AccesRefuse.
    assert "administrateur des réglages" in MIGRATION_REGLAGES


def test_bloc_des_reglages_identique_dans_le_schema_et_la_migration():
    debut = "-- Réglages modifiés par l'administrateur"
    fin = f"grant execute on function {FONCTION_REGLAGES} to service_role;"
    extrait = lambda t: t[t.index(debut):t.index(fin)]  # noqa: E731
    # Seule différence : l'index historique_reglages_date, supprimé par la migration 20261213090000.
    index = "create index if not exists historique_reglages_date on historique_reglages (id desc);\n"
    assert index in MIGRATION_REGLAGES
    assert extrait(SCHEMA) == extrait(MIGRATION_REGLAGES).replace(index, "")
