"""Import automatique des écoutes Spotify (sections 2.6 et 7.2 du document de conception).

Toutes les réponses de Spotify sont simulées : aucun appel réel.
"""

import copy
from datetime import datetime, timedelta, timezone

import pytest

from musytaste import import_auto, spotify
from musytaste.chiffrement import PREFIXE, Coffre, generer_cle
from musytaste.depot import DepotMemoire
from musytaste.jeu import importer_ecoutes
from musytaste.maitrise import calculer
from musytaste.reglages import charger

REGLAGES = charger()
INTERVALLE = REGLAGES["catalogue"]["import_intervalle_minutes"]
SEUIL = REGLAGES["anti_triche"]["ecoute_valide_secondes"]
MAINTENANT = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
T0 = MAINTENANT.timestamp()


class Reponse:
    def __init__(self, status_code, donnees=None, headers=None):
        self.status_code, self._donnees, self.headers = status_code, donnees, headers or {}

    def json(self):
        if self._donnees is None:
            raise ValueError("pas de JSON")
        return self._donnees


def element(i: int, fin: datetime, duree_s: float = 200) -> dict:
    """Une écoute au format de /me/player/recently-played (morceau, album, artiste inventés)."""
    return {
        "played_at": fin.isoformat(),
        "track": {
            "id": f"t{i}", "name": f"Morceau {i}", "duration_ms": int(duree_s * 1000),
            "artists": [{"id": f"a{i}", "name": f"Artiste {i}"}],
            "album": {"id": f"al{i}", "name": f"Album {i}", "artists": [{"id": f"a{i}", "name": f"Artiste {i}"}]},
        },
    }


def historique_spotify(morceaux: list[int], fin: datetime = MAINTENANT) -> dict:
    """Écoutes successives des morceaux donnés, chacune assez longue pour être valide (la première, sans
    écoute précédente, a une durée inconnue : Spotify ne la donne pas)."""
    pas = timedelta(seconds=SEUIL * 4)
    elements = [element(i, fin - pas * (len(morceaux) - k), duree_s=SEUIL * 4) for k, i in enumerate(morceaux)]
    return {"items": list(reversed(elements))}


class FauxSpotify:
    """Transport HTTP simulé : réponses du point de jeton et de l'API, appels notés."""

    def __init__(self, jetons=None, ecoutes=None):
        self.jetons = list(jetons or [])    # réponses successives du point de jeton
        self.ecoutes = list(ecoutes or [])  # réponses successives de /me/player/recently-played
        self.posts, self.gets = [], []

    def post(self, url, **kw):
        self.posts.append(kw["data"])
        return self.jetons.pop(0)

    def get(self, url, **kw):
        self.gets.append(kw["headers"]["Authorization"])
        return self.ecoutes.pop(0)


def jeton(acces="acces-1", renouvellement=None, expire=3600):
    donnees = {"access_token": acces, "token_type": "Bearer", "expires_in": expire}
    if renouvellement:
        donnees["refresh_token"] = renouvellement
    return Reponse(200, donnees)


@pytest.fixture
def coffre():
    return Coffre(generer_cle())


def contexte(coffre, http) -> import_auto.Contexte:
    return import_auto.Contexte("client", coffre, import_auto.CacheAcces(), http)


def joueur_relie(depot, coffre, renouvellement="r1", dernier_import=None) -> str:
    joueur = depot.joueur_par_spotify("sp-1", "Alice")
    depot.enregistrer_jeton_spotify(joueur, coffre.chiffrer(renouvellement))
    if dernier_import:
        depot.noter_import_spotify(joueur, dernier_import)
    return joueur


# --- Rafraîchissement sans action du joueur ---


def test_jeton_d_acces_renouvele_sans_action_du_joueur(coffre):
    depot = DepotMemoire()
    joueur = joueur_relie(depot, coffre)
    http = FauxSpotify([jeton("acces-1")], [Reponse(200, historique_spotify([1, 2, 3]))])
    etat = import_auto.importer_si_du(depot, joueur, REGLAGES, MAINTENANT, contexte(coffre, http))
    assert etat.etat == import_auto.IMPORTE
    assert http.posts == [{"grant_type": "refresh_token", "refresh_token": "r1", "client_id": "client"}]
    assert http.gets == ["Bearer acces-1"]
    assert etat.resultat.ecoutes_ajoutees == 2  # la plus ancienne n'a pas de durée connue
    assert depot.jeton_spotify(joueur)[1] == MAINTENANT


def test_jeton_d_acces_garde_une_heure_puis_renouvele(coffre):
    depot = DepotMemoire()
    joueur = joueur_relie(depot, coffre)
    http = FauxSpotify([jeton("acces-1"), jeton("acces-2")])
    ctx = contexte(coffre, http)
    assert import_auto.jeton_acces(depot, joueur, ctx, T0) == "acces-1"
    assert import_auto.jeton_acces(depot, joueur, ctx, T0 + 1800) == "acces-1"  # gardé en mémoire
    assert len(http.posts) == 1
    assert import_auto.jeton_acces(depot, joueur, ctx, T0 + 3600) == "acces-2"  # expiré : renouvelé
    assert len(http.posts) == 2


def test_nouveau_jeton_de_renouvellement_garde_chiffre(coffre):
    depot = DepotMemoire()
    joueur = joueur_relie(depot, coffre)
    http = FauxSpotify([jeton("acces-1", renouvellement="r2")])
    import_auto.jeton_acces(depot, joueur, contexte(coffre, http), T0)
    garde = depot.jeton_spotify(joueur)[0]
    assert garde.startswith(PREFIXE) and "r2" not in garde
    assert coffre.dechiffrer(garde) == ("r2", False)


def test_ancien_jeton_en_clair_reecrit_chiffre(coffre):
    depot = DepotMemoire()
    joueur = depot.joueur_par_spotify("sp-1", "Alice")
    depot.enregistrer_jeton_spotify(joueur, "r-en-clair")  # gardé avant le chiffrement
    http = FauxSpotify([jeton("acces-1")])
    import_auto.jeton_acces(depot, joueur, contexte(coffre, http), T0)
    assert http.posts[0]["refresh_token"] == "r-en-clair"
    garde = depot.jeton_spotify(joueur)[0]
    assert garde.startswith(PREFIXE) and coffre.dechiffrer(garde)[0] == "r-en-clair"


def test_liaison_gardee_chiffree_a_la_connexion(coffre):
    depot = DepotMemoire()
    joueur = depot.joueur_par_spotify("sp-1", "Alice")
    ctx = contexte(coffre, FauxSpotify())
    assert import_auto.garder_liaison(depot, joueur, {"access_token": "a", "refresh_token": "r1",
                                                      "expires_in": 3600}, ctx, T0)
    assert coffre.dechiffrer(depot.jeton_spotify(joueur)[0]) == ("r1", False)
    assert import_auto.jeton_acces(depot, joueur, ctx, T0 + 10) == "a"  # aucun appel : gardé en mémoire


def test_sans_cle_de_chiffrement_rien_n_est_garde():
    depot = DepotMemoire()
    joueur = depot.joueur_par_spotify("sp-1", "Alice")
    ctx = import_auto.Contexte("client", None, import_auto.CacheAcces(), FauxSpotify())
    assert not import_auto.garder_liaison(depot, joueur, {"access_token": "a", "refresh_token": "r1"}, ctx, T0)
    assert depot.jeton_spotify(joueur) is None


# --- Accès révoqué ---


def test_acces_revoque_efface_le_jeton_et_demande_de_relier(coffre):
    depot = DepotMemoire()
    joueur = joueur_relie(depot, coffre)
    http = FauxSpotify([Reponse(400, {"error": "invalid_grant", "error_description": "Refresh token revoked"})])
    etat = import_auto.importer_si_du(depot, joueur, REGLAGES, MAINTENANT, contexte(coffre, http))
    assert etat.etat == import_auto.A_RELIER
    assert "reliez à nouveau" in etat.message
    assert depot.jeton_spotify(joueur) is None
    # Visite suivante : plus rien de gardé, toujours « à relier », sans appel à Spotify.
    assert import_auto.importer_si_du(depot, joueur, REGLAGES, MAINTENANT, contexte(coffre, http)).etat == \
        import_auto.A_RELIER


def test_jeton_remplace_par_un_autre_onglet_n_est_pas_efface(coffre):
    """Deux onglets renouvellent en même temps : le second voit l'ancien jeton refusé, relit la base et
    réessaie avec le nouveau au lieu de délier le joueur."""
    depot = DepotMemoire()
    joueur = joueur_relie(depot, coffre, "r1")

    class AutreOnglet(FauxSpotify):
        def post(self, url, **kw):
            if kw["data"]["refresh_token"] == "r1":
                depot.enregistrer_jeton_spotify(joueur, coffre.chiffrer("r2"))  # l'autre onglet est passé avant
                return Reponse(400, {"error": "invalid_grant"})
            return jeton("acces-2")

    acces = import_auto.jeton_acces(depot, joueur, contexte(coffre, AutreOnglet()), T0)
    assert acces == "acces-2"
    assert coffre.dechiffrer(depot.jeton_spotify(joueur)[0])[0] == "r2"


def test_acces_refuse_par_l_api_apres_renouvellement(coffre):
    depot = DepotMemoire()
    joueur = joueur_relie(depot, coffre)
    http = FauxSpotify([jeton("a1"), jeton("a2")], [Reponse(401), Reponse(401)])
    etat = import_auto.importer_si_du(depot, joueur, REGLAGES, MAINTENANT, contexte(coffre, http))
    assert etat.etat == import_auto.A_RELIER and depot.jeton_spotify(joueur) is None


def test_acces_expire_renouvele_une_fois_puis_import(coffre):
    depot = DepotMemoire()
    joueur = joueur_relie(depot, coffre)
    http = FauxSpotify([jeton("a1"), jeton("a2")], [Reponse(401), Reponse(200, historique_spotify([1, 2]))])
    etat = import_auto.importer_si_du(depot, joueur, REGLAGES, MAINTENANT, contexte(coffre, http))
    assert etat.etat == import_auto.IMPORTE
    assert http.gets == ["Bearer a1", "Bearer a2"]


@pytest.mark.parametrize("reponse, etat_attendu", [
    (Reponse(503), import_auto.INDISPONIBLE),
    (Reponse(429, {"error": {"status": 429}}, {"Retry-After": "30"}), import_auto.LIMITE),
    (Reponse(429, {"error": {"status": 429, "reason": "QUOTA_EXCEEDED"}}, {"Retry-After": "3600"}), import_auto.LIMITE),
    (Reponse(400, {"error": "invalid_client"}), import_auto.INDISPONIBLE),
])
def test_panne_ou_limite_garde_le_jeton(coffre, reponse, etat_attendu):
    depot = DepotMemoire()
    joueur = joueur_relie(depot, coffre)
    etat = import_auto.importer_si_du(depot, joueur, REGLAGES, MAINTENANT, contexte(coffre, FauxSpotify([reponse])))
    assert etat.etat == etat_attendu and etat.message
    assert depot.jeton_spotify(joueur) is not None


def test_limite_de_spotify_attend_l_intervalle(coffre):
    depot = DepotMemoire()
    joueur = joueur_relie(depot, coffre)
    http = FauxSpotify([jeton()], [Reponse(429, None, {"Retry-After": "30"})])
    etat = import_auto.importer_si_du(depot, joueur, REGLAGES, MAINTENANT, contexte(coffre, http))
    assert etat.etat == import_auto.LIMITE and etat.retry_after_s == 30
    suivant = import_auto.importer_si_du(depot, joueur, REGLAGES, MAINTENANT + timedelta(minutes=1),
                                         contexte(coffre, http))
    assert suivant.etat == import_auto.A_JOUR  # pas de nouvel essai avant l'intervalle


def test_base_injoignable_rien_ne_plante(coffre):
    class BaseEnPanne(DepotMemoire):
        def import_auto(self, joueur_id):
            raise ConnectionError("base injoignable")

    etat = import_auto.importer_si_du(BaseEnPanne(), "j", REGLAGES, MAINTENANT, contexte(coffre, FauxSpotify()))
    assert etat.etat == import_auto.INDISPONIBLE


def test_les_messages_ne_citent_jamais_le_jeton(coffre):
    depot = DepotMemoire()
    joueur = joueur_relie(depot, coffre, "secret-renouvellement")
    reponses = [Reponse(400, {"error": "invalid_grant", "error_description": "secret-renouvellement"})]
    etat = import_auto.importer_si_du(depot, joueur, REGLAGES, MAINTENANT, contexte(coffre, FauxSpotify(reponses)))
    assert "secret-renouvellement" not in (etat.message or "")
    assert "secret" not in repr(coffre) and "acces" not in repr(import_auto.CacheAcces())


# --- Intervalle minimum ---


def test_intervalle_minimum_respecte(coffre):
    depot = DepotMemoire()
    joueur = joueur_relie(depot, coffre, dernier_import=MAINTENANT - timedelta(minutes=INTERVALLE - 1))
    http = FauxSpotify()
    etat = import_auto.importer_si_du(depot, joueur, REGLAGES, MAINTENANT, contexte(coffre, http))
    assert etat.etat == import_auto.A_JOUR and http.posts == [] and http.gets == []


def test_import_des_que_l_intervalle_est_ecoule(coffre):
    depot = DepotMemoire()
    joueur = joueur_relie(depot, coffre, dernier_import=MAINTENANT - timedelta(minutes=INTERVALLE))
    http = FauxSpotify([jeton()], [Reponse(200, historique_spotify([1, 2]))])
    assert import_auto.importer_si_du(depot, joueur, REGLAGES, MAINTENANT, contexte(coffre, http)).etat == \
        import_auto.IMPORTE


def test_intervalle_modifie_par_l_administrateur(coffre):
    reglages = copy.deepcopy(REGLAGES)
    reglages["catalogue"]["import_intervalle_minutes"] = 160
    depot = DepotMemoire()
    joueur = joueur_relie(depot, coffre, dernier_import=MAINTENANT - timedelta(minutes=159))
    assert import_auto.importer_si_du(depot, joueur, reglages, MAINTENANT, contexte(coffre, FauxSpotify())).etat == \
        import_auto.A_JOUR


def test_sans_liaison_a_relier_sans_appel(coffre):
    depot = DepotMemoire()
    joueur = depot.joueur_par_spotify("sp-1", "Alice")
    http = FauxSpotify()
    assert import_auto.importer_si_du(depot, joueur, REGLAGES, MAINTENANT, contexte(coffre, http)).etat == \
        import_auto.A_RELIER
    assert http.posts == []


# --- Import suspendu par le joueur ---


def test_import_suspendu_par_le_joueur(coffre):
    depot = DepotMemoire()
    joueur = joueur_relie(depot, coffre)
    assert depot.import_auto(joueur) is True  # activé par défaut
    depot.fixer_import_auto(joueur, False)
    http = FauxSpotify()
    etat = import_auto.importer_si_du(depot, joueur, REGLAGES, MAINTENANT, contexte(coffre, http))
    assert etat.etat == import_auto.SUSPENDU
    assert http.posts == [] and http.gets == []  # aucun appel à Spotify
    assert depot.jeton_spotify(joueur) is not None  # la liaison reste en place
    assert depot.historique(joueur) == []


def test_import_reprend_apres_reactivation(coffre):
    depot = DepotMemoire()
    joueur = joueur_relie(depot, coffre)
    depot.fixer_import_auto(joueur, False)
    depot.fixer_import_auto(joueur, True)
    http = FauxSpotify([jeton()], [Reponse(200, historique_spotify([1, 2]))])
    assert import_auto.importer_si_du(depot, joueur, REGLAGES, MAINTENANT, contexte(coffre, http)).etat == \
        import_auto.IMPORTE
    assert len(depot.historique(joueur)) == 1


def test_import_planifie_respecte_les_choix_des_joueurs(coffre):
    depot = DepotMemoire()
    alice = depot.joueur_par_spotify("sp-a", "Alice")
    bob = depot.joueur_par_spotify("sp-b", "Bob")
    for joueur in (alice, bob):
        depot.enregistrer_jeton_spotify(joueur, coffre.chiffrer("r"))
    depot.fixer_import_auto(bob, False)
    http = FauxSpotify([jeton()], [Reponse(200, historique_spotify([1, 2]))])
    comptes = import_auto.importer_tous(depot, REGLAGES, MAINTENANT, contexte(coffre, http))
    assert comptes == {import_auto.IMPORTE: 1, import_auto.SUSPENDU: 1}
    assert depot.historique(bob) == [] and len(depot.historique(alice)) == 1


def test_choix_du_joueur_efface_avec_son_compte():
    depot = DepotMemoire()
    joueur = depot.joueur_par_spotify("sp-1", "Alice")
    depot.fixer_import_auto(joueur, False)
    depot._effacer_donnees_personnelles(joueur, "sp-1")
    assert joueur not in depot._import_auto


# --- Création de cartes suspendue par l'administrateur ---


def reglages_creation(active: bool) -> dict:
    reglages = copy.deepcopy(REGLAGES)
    reglages["catalogue"]["creation_cartes_active"] = active
    return reglages


def test_creation_suspendue_aucune_carte_creee_et_maitrise_continue(coffre):
    depot = DepotMemoire()
    joueur = joueur_relie(depot, coffre)
    ecoutes = spotify.ecoutes_depuis_historique(historique_spotify([1, 2])["items"], REGLAGES)
    importer_ecoutes(depot, joueur, ecoutes, REGLAGES, MAINTENANT)  # le morceau 2 entre dans le catalogue
    catalogue_avant = {e.carte_id for e in depot.entites_catalogue()}
    points_avant = calculer(depot.historique(joueur), depot.entites_catalogue(), {}, REGLAGES)
    # Plus tard, création suspendue : le morceau 2 (connu) et le morceau 3 (nouveau) sont écoutés.
    plus_tard = MAINTENANT + timedelta(hours=3)
    nouvelles = spotify.ecoutes_depuis_historique(historique_spotify([9, 2, 3], plus_tard)["items"], REGLAGES)
    resultat = importer_ecoutes(depot, joueur, nouvelles, reglages_creation(False), plus_tard)
    assert resultat.elements_crees == 0
    assert resultat.ecoutes_ajoutees == 1  # l'écoute du morceau 2, déjà dans le catalogue
    assert resultat.ecoutes_ignorees == 1  # le morceau 3, nouveau
    assert {e.carte_id for e in depot.entites_catalogue()} == catalogue_avant
    points_apres = calculer(depot.historique(joueur), depot.entites_catalogue(), {}, REGLAGES)
    assert points_apres["morceau:spotify:track:t2"].points > points_avant["morceau:spotify:track:t2"].points


def test_creation_reprend_apres_la_suspension(coffre):
    depot = DepotMemoire()
    joueur = joueur_relie(depot, coffre)
    ecoutes = spotify.ecoutes_depuis_historique(historique_spotify([1, 2])["items"], REGLAGES)
    assert importer_ecoutes(depot, joueur, ecoutes, reglages_creation(False), MAINTENANT).elements_crees == 0
    assert importer_ecoutes(depot, joueur, ecoutes, reglages_creation(True), MAINTENANT).elements_crees == 3


def test_import_automatique_respecte_la_suspension_de_la_creation(coffre):
    depot = DepotMemoire()
    joueur = joueur_relie(depot, coffre)
    http = FauxSpotify([jeton()], [Reponse(200, historique_spotify([1, 2]))])
    etat = import_auto.importer_si_du(depot, joueur, reglages_creation(False), MAINTENANT, contexte(coffre, http))
    assert etat.etat == import_auto.IMPORTE
    assert etat.resultat.elements_crees == 0 and etat.resultat.ecoutes_ignorees == 1
    assert depot.entites_catalogue() == []


# --- Interrupteur de l'administrateur ---


def test_interrupteur_reserve_a_l_administrateur_et_historise():
    from musytaste import admin
    from musytaste.admin import AccesRefuse
    from musytaste.reglages import effectifs

    depot = DepotMemoire()
    chef = depot.joueur_par_spotify("sp-chef", "Chef")
    intrus = depot.joueur_par_spotify("sp-intrus", "Intrus")
    depot.administrateur = chef
    with pytest.raises(AccesRefuse):
        admin.enregistrer(depot, intrus, chef, {"catalogue.creation_cartes_active": False}, REGLAGES, MAINTENANT)
    with pytest.raises(AccesRefuse):  # refusé aussi par le dépôt (la base), même si la logique se trompait
        depot.modifier_reglages(intrus, [admin.Modification("catalogue.creation_cartes_active", True, False)],
                                MAINTENANT)
    admin.enregistrer(depot, chef, chef, {"catalogue.creation_cartes_active": False}, REGLAGES, MAINTENANT)
    reglages, alerte = effectifs(depot, REGLAGES)
    assert alerte is None and reglages["catalogue"]["creation_cartes_active"] is False
    [modification] = depot.historique_reglages(10)
    assert (modification.chemin, modification.auteur, modification.moment) == \
        ("catalogue.creation_cartes_active", chef, MAINTENANT)
    assert (modification.ancienne, modification.nouvelle) == (True, False)
