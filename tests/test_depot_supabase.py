"""DepotSupabase avec un faux client : on vérifie les requêtes envoyées, sans vraie base."""

from datetime import datetime, timezone

from musytaste.catalogue import lot_depuis_ecoutes
from musytaste.depot import DepotSupabase
from musytaste.ecoutes import AlbumSource, ArtisteSource, Ecoute, MorceauSource
from musytaste.reglages import charger

REGLAGES = charger()
MAINTENANT = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)


class Requete:
    def __init__(self, client, table):
        self.client, self.table = client, table

    def upsert(self, lignes, **options):
        self.client.appels.append((self.table, lignes, options))
        self.reponse = [l for l in lignes if (self.table, str(l)) not in self.client.existants]
        self.client.existants |= {(self.table, str(l)) for l in lignes}
        return self

    def execute(self):
        return type("Reponse", (), {"data": self.reponse})()


class FauxClient:
    def __init__(self):
        self.appels, self.existants, self.rpcs = [], set(), []

    def table(self, nom):
        return Requete(self, nom)

    def rpc(self, nom, parametres):
        self.rpcs.append((nom, parametres))
        requete = Requete(self, None)
        requete.reponse = [{"carte_id": c} for c in parametres["p_cartes"]]
        return requete


def lot():
    a, b = ArtisteSource("sim:artist:a", "A"), ArtisteSource("sim:artist:b", "B")
    album = AlbumSource("sim:album:1", "Album", (a,))
    ecoute = Ecoute(MorceauSource("sim:track:1", "Titre", 1000, (a, b)), album, MAINTENANT, 60, "simulation", "haute")
    return lot_depuis_ecoutes([ecoute], REGLAGES)


def test_import_sans_ecraser_les_elements_existants():
    client = FauxClient()
    depot = DepotSupabase(client)
    assert depot.enregistrer_lot(lot(), "joueur-1", MAINTENANT) == 4
    tables = [table for table, _, _ in client.appels]
    assert tables == ["artistes", "albums", "album_artistes", "morceaux", "morceau_artistes"]
    assert all(options["ignore_duplicates"] for _, _, options in client.appels)
    morceau = next(lignes for table, lignes, _ in client.appels if table == "morceaux")[0]
    assert morceau["album_id"] == "sim:album:1" and morceau["cree_par"] == "joueur-1"
    liens = next(lignes for table, lignes, _ in client.appels if table == "morceau_artistes")
    assert [(l["artiste_id"], l["position"]) for l in liens] == [("sim:artist:a", 0), ("sim:artist:b", 1)]


def test_premier_tirage_par_fonction_sql():
    client = FauxClient()
    marquees = DepotSupabase(client).marquer_premier_tirage(
        ["morceau:sim:track:1", "morceau:sim:track:1"], "joueur-1", MAINTENANT
    )
    assert marquees == ["morceau:sim:track:1"]
    nom, parametres = client.rpcs[0]
    assert nom == "marquer_premier_tirage" and parametres["p_joueur"] == "joueur-1"
