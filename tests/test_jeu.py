import random
from datetime import datetime, timedelta, timezone

import pytest

from musytaste.booster import bonus_pitie
from musytaste.catalogue import Carte, Entite, cartes
from musytaste.depot import DepotMemoire
from musytaste.ecoutes import ecoutes_simulees
from musytaste.jeu import (
    BoosterDejaOuvert,
    booster_quotidien_disponible,
    boosters_sans_rarete_visee,
    exemplaires_max,
    importer_ecoutes,
    jour_de_jeu,
    ouvrir_booster_quotidien,
    prochain_booster_quotidien,
)
from musytaste.reglages import charger
from joueurs_de_test import debloquer_boosters

REGLAGES = charger()
UTC = timezone.utc


def catalogue_fictif():
    """Catalogue construit par un joueur fictif à partir d'écoutes simulées."""
    depot = DepotMemoire()
    joueur = depot.joueur_par_spotify("fictif", "Fictif")
    importer_ecoutes(depot, joueur, ecoutes_simulees(REGLAGES, random.Random(0), datetime.now(UTC)), REGLAGES,
                     datetime.now(UTC))
    return cartes(depot.entites_catalogue(), REGLAGES)


CATALOGUE = catalogue_fictif()


def nouveau_joueur():
    depot = DepotMemoire()
    return depot, debloquer_boosters(depot, depot.joueur_par_spotify("sp1", "Testeur"), REGLAGES)


def test_le_meme_compte_spotify_donne_le_meme_joueur():
    depot = DepotMemoire()
    assert depot.joueur_par_spotify("sp1", "A") == depot.joueur_par_spotify("sp1", "A bis")
    assert depot.joueur_par_spotify("sp2", "B") != depot.joueur_par_spotify("sp1", "A")


def test_un_seul_booster_quotidien_par_jour():
    depot, joueur = nouveau_joueur()
    matin = datetime(2026, 12, 8, 8, 0, tzinfo=UTC)
    ouvrir_booster_quotidien(depot, joueur, CATALOGUE, REGLAGES, random.Random(1), matin)
    with pytest.raises(BoosterDejaOuvert):
        ouvrir_booster_quotidien(depot, joueur, CATALOGUE, REGLAGES, random.Random(2), matin + timedelta(hours=10))
    ouvrir_booster_quotidien(depot, joueur, CATALOGUE, REGLAGES, random.Random(3), matin + timedelta(days=1))


def test_le_jour_change_a_minuit_heure_de_paris():
    # 23 h 30 UTC le 7 décembre = 0 h 30 le 8 décembre à Paris (UTC+1 en hiver)
    assert jour_de_jeu(datetime(2026, 12, 7, 23, 30, tzinfo=UTC), REGLAGES).day == 8
    depot, joueur = nouveau_joueur()
    ouvrir_booster_quotidien(depot, joueur, CATALOGUE, REGLAGES, random.Random(1), datetime(2026, 12, 7, 22, 0, tzinfo=UTC))
    ouvrir_booster_quotidien(depot, joueur, CATALOGUE, REGLAGES, random.Random(2), datetime(2026, 12, 7, 23, 30, tzinfo=UTC))


def test_prochain_booster_au_prochain_minuit_heure_de_paris():
    # 21 h 00 UTC le 7 décembre = 22 h 00 à Paris : prochain booster à minuit, soit 23 h 00 UTC.
    prochain = prochain_booster_quotidien(datetime(2026, 12, 7, 21, 0, tzinfo=UTC), 1, REGLAGES)
    assert prochain.astimezone(UTC) == datetime(2026, 12, 7, 23, 0, tzinfo=UTC)
    # Juste après minuit à Paris : le suivant est le minuit d'après.
    prochain = prochain_booster_quotidien(datetime(2026, 12, 7, 23, 30, tzinfo=UTC), 1, REGLAGES)
    assert prochain.astimezone(UTC) == datetime(2026, 12, 8, 23, 0, tzinfo=UTC)


def test_booster_disponible_au_moment_annonce():
    depot, joueur = nouveau_joueur()
    ouverture = datetime(2026, 12, 7, 15, 0, tzinfo=UTC)
    ouvrir_booster_quotidien(depot, joueur, CATALOGUE, REGLAGES, random.Random(1), ouverture)
    prochain = prochain_booster_quotidien(ouverture, 1, REGLAGES)
    assert not booster_quotidien_disponible(depot, joueur, prochain - timedelta(seconds=1), REGLAGES)
    assert booster_quotidien_disponible(depot, joueur, prochain, REGLAGES)


def test_les_cartes_entrent_dans_la_collection():
    depot, joueur = nouveau_joueur()
    cartes = ouvrir_booster_quotidien(depot, joueur, CATALOGUE, REGLAGES, random.Random(1), datetime.now(UTC))
    collection = depot.collection(joueur)
    assert set(collection) == {c.id for c in cartes}
    assert sum(collection.values()) == len(cartes)


def test_exemplaires_plafonnes_au_stock_maximum():
    depot, joueur = nouveau_joueur()
    for _ in range(20):
        depot.ajouter_carte(joueur, "carte-x", exemplaires_max(REGLAGES), datetime.now(UTC))
    assert depot.collection(joueur)["carte-x"] == 1 + REGLAGES["doublons"]["stock_max_par_carte"]


def test_outil_de_test_ignore_la_limite():
    depot, joueur = nouveau_joueur()
    maintenant = datetime.now(UTC)
    for graine in range(3):
        ouvrir_booster_quotidien(depot, joueur, CATALOGUE, REGLAGES, random.Random(graine), maintenant, ignorer_limite=True)


# --- État de la connexion à la base ---

from musytaste.depot import DepotIndisponible, DepotSupabase, expliquer_erreur  # noqa: E402


@pytest.mark.parametrize("message,attendu", [
    ("{'code': 'PGRST205', 'message': \"Could not find the table 'public.joueurs'\"}", "schema.sql"),
    ("Invalid URL", "Adresse invalide"),
    ("{'message': 'Invalid API key'}", "Clé refusée"),
    ("permission denied for table joueurs", "clé publique"),
    ("[Errno 11001] getaddrinfo failed", "injoignable"),
])
def test_erreurs_expliquees(message, attendu):
    assert attendu in expliquer_erreur(Exception(message))


def test_etat_memoire():
    depot, joueur = nouveau_joueur()
    ouvrir_booster_quotidien(depot, joueur, CATALOGUE, REGLAGES, random.Random(1), datetime.now(UTC))
    etat = depot.verifier()
    assert etat.niveau == "memoire"
    assert etat.lignes["joueurs"] == 1 and etat.lignes["boosters"] == 1
    assert etat.lignes["artistes"] == etat.lignes["albums"] == etat.lignes["morceaux"] == 0


def test_etat_indisponible():
    assert DepotIndisponible(erreur=Exception("Invalid URL")).verifier().niveau == "erreur"


class FausseRequete:
    def __init__(self, compte=None, erreur=None):
        self.compte, self.erreur = compte, erreur

    def select(self, *a, **kw):
        return self

    def execute(self):
        if self.erreur:
            raise self.erreur
        return type("Reponse", (), {"count": self.compte})()


class FauxClient:
    def __init__(self, comptes, erreur=None):
        self.comptes, self.erreur = comptes, erreur

    def table(self, nom):
        return FausseRequete(self.comptes.get(nom), self.erreur if nom == "collection" else None)


def test_etat_supabase_ok():
    comptes = {
        "joueurs": 2, "collection": 9, "boosters": 3, "sessions": 4, "artistes": 5, "albums": 6, "morceaux": 7,
        "ecoutes": 8, "jetons_spotify": 1, "gains_xp": 10, "xp_reservee": 14, "mouvements_vinyles": 11, "reglages_modifies": 12,
        "historique_reglages": 13, "boosters_offerts": 16, "boosters_ecoute": 17,
    }
    etat = DepotSupabase(FauxClient(comptes)).verifier()
    assert etat.niveau == "ok"
    assert etat.lignes == comptes
    assert etat.latence_ms is not None


def test_etat_supabase_table_manquante():
    erreur = Exception("{'code': 'PGRST205'}")
    etat = DepotSupabase(FauxClient({"joueurs": 1}, erreur)).verifier()
    assert etat.niveau == "erreur"
    assert "schema.sql" in etat.detail


# --- Compteur de tirages ---


def test_le_booster_augmente_le_compteur_de_chaque_carte_tiree():
    depot, joueur = nouveau_joueur()
    maintenant = datetime.now(UTC)
    importer_ecoutes(depot, joueur, ecoutes_simulees(REGLAGES, random.Random(0), maintenant), REGLAGES, maintenant)
    catalogue = cartes(depot.entites_catalogue(), REGLAGES)
    tirees = ouvrir_booster_quotidien(depot, joueur, catalogue, REGLAGES, random.Random(2), maintenant)
    compteurs = {e.carte_id: e.tirages for e in depot.entites_catalogue()}
    for carte in catalogue:
        assert compteurs[carte.id] == sum(c.id == carte.id for c in tirees)


def test_carte_tiree_deux_fois_dans_un_booster_compte_deux_fois():
    depot, joueur = nouveau_joueur()
    depot.enregistrer_lot([Entite("artiste", "sim:a", "A", "commune")], joueur, datetime.now(UTC))
    depot.compter_tirages(["artiste:sim:a", "artiste:sim:a", "artiste:inconnu"])
    assert depot.entites_catalogue()[0].tirages == 2


# --- Pitié ---

PITIE = REGLAGES["tirage"]["pitie"]
COMMUNE = Carte("t:c", "C", "morceau", "Morceau", "commune")
VISEE = Carte("t:v", "V", "morceau", "Morceau", PITIE["rarete_visee"])


def test_derniers_boosters_du_plus_recent_au_plus_ancien():
    depot, joueur = nouveau_joueur()
    debut = datetime(2026, 12, 1, tzinfo=UTC)
    for i in range(4):
        depot.enregistrer_booster(joueur, "quotidien", [f"c{i}"], debut + timedelta(days=i))
    assert depot.derniers_boosters(joueur, 2) == [["c3"], ["c2"]]
    assert depot.derniers_boosters("autre", 2) == []


def test_pitie_compte_les_boosters_sans_rarete_visee_puis_repart_a_zero():
    depot, joueur = nouveau_joueur()
    debut = datetime(2026, 12, 1, tzinfo=UTC)
    catalogue = [COMMUNE, VISEE]
    assert boosters_sans_rarete_visee(depot, joueur, catalogue, REGLAGES) == 0
    for i in range(2):
        depot.enregistrer_booster(joueur, "quotidien", [COMMUNE.id], debut + timedelta(days=i))
    assert boosters_sans_rarete_visee(depot, joueur, catalogue, REGLAGES) == 2
    depot.enregistrer_booster(joueur, "quotidien", [COMMUNE.id, VISEE.id], debut + timedelta(days=2))
    assert boosters_sans_rarete_visee(depot, joueur, catalogue, REGLAGES) == 0  # retour à la normale
    depot.enregistrer_booster(joueur, "ecoute", [COMMUNE.id], debut + timedelta(days=3))
    assert boosters_sans_rarete_visee(depot, joueur, catalogue, REGLAGES) == 1  # tous types de boosters


def test_pitie_ne_lit_que_les_boosters_utiles():
    depot, joueur = nouveau_joueur()
    debut = datetime(2026, 12, 1, tzinfo=UTC)
    for i in range(100):
        depot.enregistrer_booster(joueur, "quotidien", [COMMUNE.id], debut + timedelta(days=i))
    n = boosters_sans_rarete_visee(depot, joueur, [COMMUNE, VISEE], REGLAGES)
    assert n < 100 and bonus_pitie(n, REGLAGES) == PITIE["max_pct"]


# --- Gommette « 1er » : premier tirage du jeu, dans le booster où il a lieu ---


MAINTENANT_PREMIER = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)


def test_gommette_premier_seulement_au_premier_tirage_du_jeu():
    depot = DepotMemoire()
    createur = depot.joueur_par_spotify("createur", "Créateur")
    importer_ecoutes(depot, createur, ecoutes_simulees(REGLAGES, random.Random(0), MAINTENANT_PREMIER), REGLAGES,
                     MAINTENANT_PREMIER)
    une_carte = cartes(depot.entites_catalogue(), REGLAGES)[:1]  # chaque booster ne tire que cette carte
    a = debloquer_boosters(depot, depot.joueur_par_spotify("a", "A"), REGLAGES)
    b = debloquer_boosters(depot, depot.joueur_par_spotify("b", "B"), REGLAGES)

    premier = ouvrir_booster_quotidien(depot, a, une_carte, REGLAGES, random.Random(1), MAINTENANT_PREMIER)
    # Sortie plusieurs fois dans le même booster : « 1er » seulement à sa première position.
    assert premier.positions_premier_tirage == {0}
    # Retirée ensuite, par le même joueur ou par un autre : plus de gommette dans le booster.
    for joueur, jours in ((a, 1), (b, 1)):
        suivant = ouvrir_booster_quotidien(depot, joueur, une_carte, REGLAGES, random.Random(2),
                                           MAINTENANT_PREMIER + timedelta(days=jours))
        assert suivant.positions_premier_tirage == set()
    # La collection, elle, garde le premier joueur de tous (gommette sur sa carte).
    assert {e.carte_id: e.premier_tirage_par for e in depot.entites_catalogue()}[une_carte[0].id] == a
