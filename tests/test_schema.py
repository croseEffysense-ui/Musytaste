"""Cohérence entre le code, le schéma SQL et la migration de réinitialisation."""

import re
from pathlib import Path

from musytaste.depot import TABLES

RACINE = Path(__file__).resolve().parent.parent
SCHEMA = (RACINE / "supabase" / "schema.sql").read_text(encoding="utf-8")
MIGRATION = (RACINE / "supabase" / "migrations" / "20261208120000_catalogue_dynamique.sql").read_text(encoding="utf-8")
TABLES_CATALOGUE = ("artistes", "albums", "morceaux", "album_artistes", "morceau_artistes")
MIGRATION_MAITRISE = (
    RACINE / "supabase" / "migrations" / "20261208180000_historique_maitrise.sql"
).read_text(encoding="utf-8")
TABLES_MAITRISE = ("ecoutes", "jetons_spotify")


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
