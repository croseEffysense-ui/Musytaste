"""DepotSupabase avec un faux client : on vérifie les requêtes envoyées, sans vraie base."""

from datetime import datetime, timezone

from musytaste.catalogue import lot_depuis_ecoutes
from musytaste.depot import DepotSupabase
from musytaste.ecoutes import AlbumSource, ArtisteSource, Ecoute, EcouteHistorique, MorceauSource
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
        requete.reponse = [{"carte_id": c} for c in parametres.get("p_cartes", [])]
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


def test_historique_sans_doublon_par_joueur_morceau_et_fin():
    client = FauxClient()
    ecoute = EcouteHistorique("sim:track:1", MAINTENANT, 60.0, "spotify_api", "haute", duree_estimee=True)
    depot = DepotSupabase(client)
    assert depot.enregistrer_ecoutes("joueur-1", [ecoute]) == 1
    assert depot.enregistrer_ecoutes("joueur-1", [ecoute]) == 0  # déjà dans l'historique
    table, lignes, options = client.appels[0]
    assert table == "ecoutes"
    assert options == {"on_conflict": "joueur_id,morceau_id,fin", "ignore_duplicates": True}
    assert lignes[0]["fin"] == "2026-12-08T12:01:00+00:00" and lignes[0]["duree_estimee"] is True


def test_ajouter_carte_envoie_la_date_d_obtention():
    client = FauxClient()
    DepotSupabase(client).ajouter_carte("joueur-1", "morceau:sim:track:1", 6, MAINTENANT)
    nom, parametres = client.rpcs[0]
    assert nom == "ajouter_carte" and parametres["p_moment"] == MAINTENANT.isoformat()


def test_compteur_de_tirages_par_fonction_sql():
    client = FauxClient()
    DepotSupabase(client).compter_tirages(["morceau:sim:track:1", "morceau:sim:track:1", "genre:x"])
    nom, parametres = client.rpcs[0]
    # La carte tirée deux fois est envoyée deux fois : la base compte +2.
    assert nom == "compter_tirages" and parametres == {"p_cartes": ["morceau:sim:track:1", "morceau:sim:track:1"]}


def test_compteur_sans_carte_du_catalogue_dynamique_n_appelle_pas_la_base():
    client = FauxClient()
    DepotSupabase(client).compter_tirages([])
    assert client.rpcs == []


def test_les_deux_depots_ont_la_meme_interface():
    from musytaste.depot import DepotMemoire

    publiques = lambda cls: {n for n in vars(cls) if not n.startswith("_") and callable(getattr(cls, n))}  # noqa: E731
    assert publiques(DepotMemoire) == publiques(DepotSupabase) - {"depuis_config"}


def test_gagner_xp_passe_par_la_fonction_sql():
    from musytaste.progression import GainXP

    client = FauxClient()
    DepotSupabase(client).gagner_xp("joueur-1", [GainXP("nouvelle_carte", "carte:a", 5), GainXP("apercu", "apercu:x", 0)], MAINTENANT)
    nom, parametres = client.rpcs[0]
    assert nom == "gagner_xp"
    assert parametres["p_gains"] == [{"source": "nouvelle_carte", "cle": "carte:a", "montant": 5}]  # gain nul ignoré


def test_pseudo_deja_pris_traduit():
    import pytest

    from musytaste.pseudo import PseudoPris

    class Refus(Requete):
        def update(self, valeurs):
            return self

        def eq(self, *args):
            return self

        def execute(self):
            raise Exception("{'code': '23505', 'message': 'duplicate key value violates unique constraint'}")

    client = FauxClient()
    client.table = lambda nom: Refus(client, nom)
    with pytest.raises(PseudoPris):
        DepotSupabase(client).definir_pseudo("joueur-1", "Camille")


# --- Vinyles ---


def client_rpc(reponse=None, erreur=None):
    """Faux client dont la fonction SQL rend `reponse`, ou lève `erreur`."""
    client = FauxClient()

    class Appel(Requete):
        def execute(self):
            if erreur:
                raise erreur
            return type("Reponse", (), {"data": reponse})()

    def rpc(nom, parametres):
        client.rpcs.append((nom, parametres))
        return Appel(client, None)

    client.rpc = rpc
    return client


def test_ouvrir_booster_passe_par_la_fonction_sql():
    client = client_rpc({"booster_id": 42, "mouvements": [
        {"source": "doublon", "cle": "booster:42:doublon:1", "montant": 50, "carte_id": "artiste:x"},
        {"source": "bonus_booster", "cle": "booster:42:bonus", "montant": 10},
    ]})
    ouverture = DepotSupabase(client).ouvrir_booster(
        "joueur-1", "quotidien", "quotidien:2026-12-11", ["artiste:y", "artiste:x"], 6, {"artiste:x": 50}, 10, MAINTENANT
    )
    nom, parametres = client.rpcs[0]
    assert nom == "ouvrir_booster"
    assert parametres == {
        "p_joueur": "joueur-1", "p_type": "quotidien", "p_cle": "quotidien:2026-12-11",
        "p_cartes": ["artiste:y", "artiste:x"], "p_max": 6, "p_valeurs": {"artiste:x": 50}, "p_bonus": 10,
        "p_moment": MAINTENANT.isoformat(), "p_gains_xp": [], "p_xp_reservee": [], "p_taps": [],
    }
    assert ouverture.booster_id == 42 and ouverture.total == 60
    assert ouverture.mouvements[0].carte_id == "artiste:x" and ouverture.mouvements[1].carte_id is None


def test_xp_des_cartes_reservee_par_la_fonction_sql():
    """L'XP de chaque carte part avec sa position ; la base rend celle qu'elle a vraiment mise de côté."""
    from musytaste.progression import GainXP, XPReservee

    client = client_rpc({"booster_id": 42, "mouvements": [], "xp_reservee": [
        {"position": 1, "source": "nouvelle_carte", "cle": "carte:artiste:x", "montant": 25},
    ]})
    reservees = [
        XPReservee(0, GainXP("nouvelle_carte", "carte:artiste:y", 5)),
        XPReservee(1, GainXP("nouvelle_carte", "carte:artiste:x", 25)),
    ]
    ouverture = DepotSupabase(client).ouvrir_booster(
        "joueur-1", "quotidien", "c", ["artiste:y", "artiste:x"], 6, {}, 0, MAINTENANT, [], reservees
    )
    assert client.rpcs[0][1]["p_xp_reservee"] == [
        {"position": 0, "source": "nouvelle_carte", "cle": "carte:artiste:y", "montant": 5},
        {"position": 1, "source": "nouvelle_carte", "cle": "carte:artiste:x", "montant": 25},
    ]
    assert ouverture.xp_reservee == [XPReservee(1, GainXP("nouvelle_carte", "carte:artiste:x", 25), 42)]


def test_cartes_retournees_creditees_par_la_fonction_sql():
    client = client_rpc(130)
    assert DepotSupabase(client).crediter_xp_reservee("joueur-1", 42, [0, 2], MAINTENANT) == 130
    assert client.rpcs == [("crediter_xp_reservee", {
        "p_joueur": "joueur-1", "p_booster": 42, "p_positions": [0, 2], "p_moment": MAINTENANT.isoformat(),
    })]


def test_booster_deja_enregistre_rend_none():
    assert DepotSupabase(client_rpc(None)).ouvrir_booster("j", "quotidien", "c", [], 6, {}, 0, MAINTENANT) is None


def test_verrou_deja_pris_traduit_en_booster_en_cours():
    import pytest

    from musytaste.depot import BoosterEnCours

    erreur = Exception("{'code': '55P03', 'message': 'could not obtain lock on row in relation \"joueurs\"'}")
    with pytest.raises(BoosterEnCours):
        DepotSupabase(client_rpc(erreur=erreur)).ouvrir_booster("j", "quotidien", "c", [], 6, {}, 0, MAINTENANT)


def test_solde_negatif_traduit_en_solde_insuffisant():
    import pytest

    from musytaste.vinyles import MouvementVinyles, SoldeInsuffisant

    erreur = Exception("{'code': '23514', 'message': 'new row violates check constraint \"joueurs_vinyles_positif\"'}")
    client = client_rpc(erreur=erreur)
    with pytest.raises(SoldeInsuffisant):
        DepotSupabase(client).mouvementer_vinyles("j", [MouvementVinyles("fabrication", "f1", -40)], MAINTENANT)
    assert client.rpcs[0][1]["p_mouvements"] == [
        {"source": "fabrication", "cle": "f1", "montant": -40, "booster_id": None, "carte_id": None}
    ]
