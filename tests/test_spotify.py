import base64
import hashlib
from urllib.parse import parse_qs, urlparse

import pytest

from musytaste import spotify
from musytaste.reglages import charger

DELAI = charger()["anti_triche"]["delai_reliaison_compte_jours"]
JOUR = 86400


def test_verificateur_valide():
    v = spotify.creer_verificateur()
    assert 43 <= len(v) <= 128
    attendu = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()
    assert spotify.defi_pkce(v) == attendu


def test_url_autorisation_sans_secret():
    url = spotify.url_autorisation("abc", "http://127.0.0.1:8501", "etat", "v" * 64)
    params = parse_qs(urlparse(url).query)
    assert params["client_id"] == ["abc"]
    assert params["code_challenge_method"] == ["S256"]
    assert params["state"] == ["etat"]
    assert set(params["scope"][0].split()) == set(spotify.SCOPES)
    assert "client_secret" not in params


def test_demande_consommee_une_seule_fois():
    demandes = spotify.DemandesEnAttente()
    state, verif = demandes.creer(maintenant=0)
    assert demandes.consommer(state, maintenant=10) == verif
    assert demandes.consommer(state, maintenant=11) is None


def test_demande_expiree_et_inconnue():
    demandes = spotify.DemandesEnAttente()
    state, _ = demandes.creer(maintenant=0)
    assert demandes.consommer(state, maintenant=spotify.DUREE_VIE_DEMANDE_S + 1) is None
    assert demandes.consommer("inconnu") is None


class FausseReponse:
    def __init__(self, status_code, donnees=None):
        self.status_code, self._donnees = status_code, donnees

    def json(self):
        return self._donnees


class FauxHttp:
    def __init__(self, reponse):
        self.reponse, self.appels = reponse, []

    def post(self, url, **kw):
        self.appels.append((url, kw))
        return self.reponse

    def get(self, url, **kw):
        self.appels.append((url, kw))
        return self.reponse


def test_echange_du_code_envoie_le_verificateur():
    http = FauxHttp(FausseReponse(200, {"access_token": "t"}))
    assert spotify.echanger_code("abc", "http://x", "code", "verif", http=http)["access_token"] == "t"
    _, kw = http.appels[0]
    assert kw["data"]["code_verifier"] == "verif"
    assert "client_secret" not in kw["data"]


def test_echange_refuse():
    with pytest.raises(spotify.ErreurSpotify):
        spotify.echanger_code("abc", "http://x", "code", "verif", http=FauxHttp(FausseReponse(400)))


def test_compte_hors_liste_des_testeurs():
    with pytest.raises(spotify.ErreurSpotify, match="User Management"):
        spotify.profil("t", http=FauxHttp(FausseReponse(403)))


def test_ecoutes_recentes():
    donnees = {"items": [{"played_at": "2026-12-07T20:00:00Z",
                          "track": {"name": "Titre", "artists": [{"name": "A"}, {"name": "B"}]}}]}
    assert spotify.ecoutes_recentes("t", http=FauxHttp(FausseReponse(200, donnees))) == [
        {"titre": "Titre", "artistes": "A, B", "ecoute_le": "2026-12-07T20:00:00Z"}
    ]


def test_un_compte_spotify_pour_un_seul_joueur():
    liaisons = spotify.Liaisons(DELAI)
    liaisons.lier("joueur1", "sp1", maintenant=0)
    liaisons.lier("joueur1", "sp1", maintenant=0)  # relier le même couple ne pose pas de problème
    with pytest.raises(spotify.LiaisonRefusee):
        liaisons.lier("joueur2", "sp1", maintenant=0)
    with pytest.raises(spotify.LiaisonRefusee):
        liaisons.lier("joueur1", "sp2", maintenant=0)


def test_delai_apres_deliaison():
    liaisons = spotify.Liaisons(DELAI)
    liaisons.lier("joueur1", "sp1", maintenant=0)
    liaisons.delier("sp1", maintenant=0)
    with pytest.raises(spotify.LiaisonRefusee):
        liaisons.lier("joueur2", "sp1", maintenant=(DELAI - 1) * JOUR)
    liaisons.lier("joueur2", "sp1", maintenant=DELAI * JOUR)
    assert liaisons.joueur_de("sp1") == "joueur2"
