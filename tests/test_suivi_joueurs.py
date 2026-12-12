"""Tableau des joueurs de l'administrateur : cartes créées, boosters ouverts et dernière connexion."""

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from musytaste import sessions
from musytaste.catalogue import Entite
from musytaste.depot import DepotMemoire, DepotSupabase

MAINTENANT = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
RACINE = Path(__file__).resolve().parent.parent
SCHEMA = (RACINE / "supabase" / "schema.sql").read_text(encoding="utf-8")
MIGRATION = (RACINE / "supabase" / "migrations" / "20261222090000_suivi_des_joueurs.sql").read_text(encoding="utf-8")


def test_compteurs_et_derniere_connexion_dans_la_liste():
    depot = DepotMemoire()
    alice = depot.joueur_par_spotify("sp-a", "Alice")
    bob = depot.joueur_par_spotify("sp-b", "Bob")
    depot.enregistrer_lot([Entite("artiste", "a1", "A1", "commune"), Entite("artiste", "a2", "A2", "commune")],
                          alice, MAINTENANT)
    depot.enregistrer_lot([Entite("artiste", "a1", "A1", "commune")], bob, MAINTENANT)  # déjà créée par Alice
    for i in range(3):
        depot.ouvrir_booster(alice, "catalogue_commun", f"cle:{i}", ["artiste:a1"], 6, {}, 0, MAINTENANT)
    depot.noter_connexion(alice, MAINTENANT - timedelta(hours=2))
    depot.noter_connexion(alice, MAINTENANT)
    fiches = {f.id: f for f in depot.liste_joueurs()}
    assert (fiches[alice].cartes_creees, fiches[alice].boosters_ouverts) == (2, 3)
    assert fiches[alice].derniere_connexion == MAINTENANT
    assert (fiches[bob].cartes_creees, fiches[bob].boosters_ouverts, fiches[bob].derniere_connexion) == (0, 0, None)


def test_la_connexion_part_avec_le_compte_supprime():
    depot = DepotMemoire()
    alice = depot.joueur_par_spotify("sp-a", "Alice")
    jeton = sessions.ouvrir_session(depot, alice, MAINTENANT)
    depot.noter_connexion(alice, MAINTENANT)
    depot.supprimer_compte(alice, sessions.empreinte(jeton), "SUPPRIMER", MAINTENANT)
    assert depot.liste_joueurs() == []
    assert depot._joueurs == {}  # la date de connexion était sur la ligne du joueur


class Client:
    def __init__(self, lignes=None):
        self.rpcs, self.mises_a_jour, self.lignes = [], [], lignes or []

    def rpc(self, nom, parametres):
        self.rpcs.append((nom, parametres))
        lignes = self.lignes
        return type("Requete", (), {"execute": lambda self: type("R", (), {"data": lignes})()})()

    def table(self, nom):
        client = self

        class Requete:
            def update(self, valeurs):
                client.mises_a_jour.append((nom, valeurs))
                return self

            def eq(self, colonne, valeur):
                client.mises_a_jour.append((colonne, valeur))
                return self

            def execute(self):
                return type("R", (), {"data": []})()

        return Requete()


def test_depot_supabase_lit_la_liste_par_sa_fonction_et_note_la_connexion():
    client = Client([{
        "id": "j1", "pseudo": "Zaza", "nom": "Julie", "xp": 120, "cartes": 14, "cartes_creees": 9,
        "boosters_ouverts": 5, "inscrit_le": "2026-12-01T10:00:00+00:00", "derniere_connexion": None,
    }])
    [fiche] = DepotSupabase(client).liste_joueurs()
    assert client.rpcs == [("liste_joueurs", {})]
    assert (fiche.pseudo, fiche.cartes, fiche.cartes_creees, fiche.boosters_ouverts) == ("Zaza", 14, 9, 5)
    assert fiche.derniere_connexion is None and fiche.inscrit_le.day == 1
    DepotSupabase(client).noter_connexion("j1", MAINTENANT)
    assert client.mises_a_jour == [("joueurs", {"derniere_connexion": MAINTENANT.isoformat()}), ("id", "j1")]


def test_schema_et_migration():
    debut, fin = "-- Suivi des joueurs pour l'administrateur", "-- Fin du bloc du suivi des joueurs."
    extrait = lambda t: t[t.index(debut):t.index(fin) + len(fin)]  # noqa: E731
    assert extrait(SCHEMA) == extrait(MIGRATION)
    bloc = extrait(SCHEMA)
    assert "alter table joueurs add column if not exists derniere_connexion timestamptz;" in bloc
    assert "revoke execute on function liste_joueurs() from public, anon, authenticated;" in bloc
    assert "grant execute on function liste_joueurs() to service_role;" in bloc
    code = re.sub(r"--.*", "", MIGRATION).lower()
    assert code.strip().startswith("begin;") and code.strip().endswith("commit;")
    for interdit in ("truncate", "delete from", "drop "):
        assert interdit not in code, interdit
    assert "and j.derniere_connexion is null" in code  # relancée, elle n'écrase pas une vraie date
