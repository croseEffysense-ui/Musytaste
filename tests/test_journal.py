"""Journal des cartes créées de l'administrateur : filtres, tri, pagination, totaux, export, accès."""

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from musytaste import journal
from musytaste.admin import AccesRefuse
from musytaste.catalogue import Entite
from musytaste.depot import DepotMemoire, DepotSupabase
from musytaste.reglages import charger

REGLAGES = charger()
PAR_PAGE = REGLAGES["administration"]["journal_cartes_par_page"]
T0 = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
RACINE = Path(__file__).resolve().parent.parent
SCHEMA = (RACINE / "supabase" / "schema.sql").read_text(encoding="utf-8")
MIGRATION = (RACINE / "supabase" / "migrations" / "20261223090000_import_auto_admin.sql").read_text(encoding="utf-8")


def base_avec_creations():
    depot = DepotMemoire()
    alice = depot.joueur_par_spotify("sp-a", "Alice")
    bob = depot.joueur_par_spotify("sp-b", "Bob")
    depot.definir_pseudo(alice, "Zaza")
    depot.administrateur = alice
    for i in range(PAR_PAGE + 5):  # Alice : plus d'une page de morceaux communs, un par heure
        depot.enregistrer_lot([Entite("artiste", f"a{i}", f"Artiste {i}", "commune")], alice, T0 + timedelta(hours=i))
    depot.enregistrer_lot([Entite("album", "al1", "Album rare", "rare")], bob, T0 + timedelta(days=10))
    depot.enregistrer_lot([Entite("artiste", "b1", "Artiste de Bob", "epique")], bob, T0 + timedelta(days=11))
    return depot, alice, bob


def test_tri_par_date_decroissante_et_pagination():
    depot, alice, bob = base_avec_creations()
    page, totaux = journal.page(depot, alice, alice, journal.Filtres(), 1, REGLAGES)
    assert page.total == PAR_PAGE + 7 and page.pages == 2
    assert len(page.creations) == PAR_PAGE
    dates = [c.cree_le for c in page.creations]
    assert dates == sorted(dates, reverse=True)
    assert page.creations[0].nom == "Artiste de Bob" and page.creations[0].createur == "Bob"
    derniere, _ = journal.page(depot, alice, alice, journal.Filtres(), 2, REGLAGES)
    assert len(derniere.creations) == 7
    assert {c.id for c in page.creations}.isdisjoint({c.id for c in derniere.creations})
    # Page au-delà de la dernière : ramenée à la dernière.
    assert journal.page(depot, alice, alice, journal.Filtres(), 99, REGLAGES)[0].numero == 2


def test_totaux_par_joueur():
    depot, alice, bob = base_avec_creations()
    _, totaux = journal.page(depot, alice, alice, journal.Filtres(), 1, REGLAGES)
    assert [(t.createur, t.cartes) for t in totaux] == [("Zaza", PAR_PAGE + 5), ("Bob", 2)]


@pytest.mark.parametrize("filtres, attendus", [
    (lambda a, b: journal.Filtres(joueur=b), {"al1", "b1"}),
    (lambda a, b: journal.Filtres(categorie="album"), {"al1"}),
    (lambda a, b: journal.Filtres(rarete="epique"), {"b1"}),
    (lambda a, b: journal.Filtres(du=T0 + timedelta(days=10), au=T0 + timedelta(days=11)), {"al1"}),
    (lambda a, b: journal.Filtres(joueur=b, categorie="artiste", rarete="epique"), {"b1"}),
])
def test_filtres(filtres, attendus):
    depot, alice, bob = base_avec_creations()
    page, totaux = journal.page(depot, alice, alice, filtres(alice, bob), 1, REGLAGES)
    assert {c.id for c in page.creations} == attendus
    assert sum(t.cartes for t in totaux) == len(attendus)


def test_createur_supprime():
    depot, alice, bob = base_avec_creations()
    depot.enregistrer_lot([Entite("morceau", "m1", "Orphelin", "commune", album_id="al1")], None, T0)
    page, totaux = journal.page(depot, alice, alice, journal.Filtres(categorie="morceau"), 1, REGLAGES)
    assert page.creations[0].createur_id is None and page.creations[0].createur is None
    assert totaux[0].createur_id is None


def test_acces_refuse_aux_non_administrateurs():
    depot, alice, bob = base_avec_creations()
    with pytest.raises(AccesRefuse):  # refusé par la logique de jeu
        journal.page(depot, bob, alice, journal.Filtres(), 1, REGLAGES)
    with pytest.raises(AccesRefuse):
        journal.export_csv(depot, bob, alice, journal.Filtres(), REGLAGES, ZoneInfo("Europe/Paris"), {}, {})
    with pytest.raises(AccesRefuse):  # et par le dépôt (la base), même si la logique se trompait
        depot.journal_cartes_creees(bob, journal.Filtres(), 10, 0)
    with pytest.raises(AccesRefuse):
        depot.totaux_creations(bob, journal.Filtres())
    with pytest.raises(AccesRefuse):  # sans administrateur désigné, personne
        journal.page(depot, alice, "", journal.Filtres(), 1, REGLAGES)


def test_export_csv():
    depot, alice, bob = base_avec_creations()
    texte, lignes = journal.export_csv(depot, alice, alice, journal.Filtres(joueur=bob), REGLAGES,
                                       ZoneInfo("Europe/Paris"), {"album": "Album", "artiste": "Artiste"},
                                       {"rare": "Rare", "epique": "Épique"})
    assert lignes == 2
    assert texte.splitlines() == [
        "Date;Créateur;Type;Nom;Rareté;Identifiant",
        "12/12/2026 11:00;Bob;Artiste;Artiste de Bob;Épique;b1",
        "11/12/2026 11:00;Bob;Album;Album rare;Rare;al1",
    ]


def test_depot_supabase_passe_les_filtres_a_ses_fonctions():
    class Client:
        def __init__(self):
            self.rpcs = []

        def rpc(self, nom, parametres):
            self.rpcs.append((nom, parametres))
            donnees = {
                "journal_cartes_creees": [{"categorie_carte": "album", "id_carte": "al1", "nom_carte": "A",
                                           "rarete_carte": "rare", "createur_id": "j1", "createur": "Bob",
                                           "creee_le": "2026-12-11T10:00:00+00:00"}],
                "totaux_creations": [{"createur_id": "j1", "createur": "Bob", "cartes": 1}],
            }[nom]
            return type("Requete", (), {"execute": lambda self: type("R", (), {"data": donnees})()})()

    client = Client()
    base = DepotSupabase(client)
    filtres = journal.Filtres(joueur="j1", rarete="rare", du=T0)
    [ligne] = base.journal_cartes_creees("admin", filtres, 50, 100)
    assert (ligne.categorie, ligne.createur, ligne.cree_le.day) == ("album", "Bob", 11)
    assert base.totaux_creations("admin", filtres) == [journal.Total("j1", "Bob", 1)]
    nom, parametres = client.rpcs[0]
    assert nom == "journal_cartes_creees"
    assert parametres == {"p_admin": "admin", "p_joueur": "j1", "p_categorie": None, "p_rarete": "rare",
                          "p_du": T0.isoformat(), "p_au": None, "p_limite": 50, "p_decalage": 100}


def test_depot_supabase_traduit_le_refus_de_la_base():
    class Client:
        def rpc(self, nom, parametres):
            def refuser(_):
                raise Exception("Musytaste : ce joueur n'est pas l'administrateur des réglages.")
            return type("Requete", (), {"execute": refuser})()

    with pytest.raises(AccesRefuse):
        DepotSupabase(Client()).journal_cartes_creees("intrus", journal.Filtres(), 10, 0)


def test_fonctions_sql_reservees_a_l_administrateur():
    for texte in (SCHEMA, MIGRATION):
        for fonction in ("journal_cartes_creees", "totaux_creations"):
            corps = re.search(rf"create or replace function {fonction}\(.*?\$\$;", texte, re.S).group(0)
            assert "from administrateur a where a.joueur_id = p_admin" in corps, fonction
            assert "raise exception" in corps
            assert f"revoke execute on function {fonction}(" in texte
        assert "revoke execute on function cartes_creees_filtrees(" in texte
        assert "order by f.creee_le desc nulls last, f.categorie_carte, f.id_carte" in texte


def test_migration_sans_perte_de_donnees():
    code = re.sub(r"--.*", "", MIGRATION)
    assert code.strip().startswith("begin;") and code.strip().endswith("commit;")
    for interdit in ("truncate", "drop ", "delete from"):
        assert interdit not in code.lower(), interdit
    assert "alter table joueurs add column if not exists import_auto boolean not null default true" in SCHEMA
