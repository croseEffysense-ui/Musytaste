import base64
import hashlib
from urllib.parse import parse_qs, urlparse

import pytest

from musytaste import spotify
from musytaste.ecoutes import ecoutes_valides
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


def test_renouvellement_avec_le_jeton_garde_sans_secret():
    http = FauxHttp(FausseReponse(200, {"access_token": "t2", "refresh_token": "r2"}))
    assert spotify.renouveler_jeton("abc", "r1", http=http) == {"access_token": "t2", "refresh_token": "r2"}
    _, kw = http.appels[0]
    assert kw["data"] == {"grant_type": "refresh_token", "refresh_token": "r1", "client_id": "abc"}


def test_renouvellement_refuse_demande_de_relier_le_compte():
    with pytest.raises(spotify.JetonRefuse):
        spotify.renouveler_jeton("abc", "r1", http=FauxHttp(FausseReponse(400, {"error": "invalid_grant"})))
    with pytest.raises(spotify.ErreurSpotify) as erreur:
        spotify.renouveler_jeton("abc", "r1", http=FauxHttp(FausseReponse(503)))
    assert not isinstance(erreur.value, spotify.JetonRefuse)  # Spotify indisponible : on garde le jeton


def test_compte_hors_liste_des_testeurs():
    """Seul filtre d'accès de la phase de test : Spotify refuse les comptes que l'administrateur n'a pas ajoutés."""
    with pytest.raises(spotify.CompteNonAutorise, match="invités par l'administrateur"):
        spotify.profil("t", http=FauxHttp(FausseReponse(403)))


def test_url_pour_changer_de_compte_spotify():
    url = spotify.url_autorisation("abc", "http://127.0.0.1:8501", "s", "v" * 64, changer_de_compte=True)
    assert parse_qs(urlparse(url).query)["show_dialog"] == ["true"]
    assert "show_dialog" not in spotify.url_autorisation("abc", "http://127.0.0.1:8501", "s", "v" * 64)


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


# --- Écoutes au format commun ---

REGLAGES = charger()
SEUIL = REGLAGES["anti_triche"]["ecoute_valide_secondes"]


def element(id_, fin, duree_ms=200_000, artistes=("A", "B")):
    return {
        "played_at": fin,
        "track": {
            "id": id_, "name": f"Titre {id_}", "duration_ms": duree_ms,
            "artists": [{"id": a.lower(), "name": a} for a in artistes],
            "external_ids": {"isrc": f"FR{id_}"},
            "album": {"id": f"alb-{id_}", "name": "Album", "artists": [{"id": "a", "name": "A"}]},
        },
    }


def test_format_commun_depuis_spotify():
    elements = [element("t2", "2026-12-07T20:05:00Z"), element("t1", "2026-12-07T20:00:00Z")]
    ecoutes = spotify.ecoutes_depuis_historique(elements, REGLAGES)
    assert [e.morceau.id for e in ecoutes] == ["spotify:track:t1", "spotify:track:t2"]  # du plus ancien au plus récent
    e = ecoutes[1]
    assert [a.id for a in e.morceau.artistes] == ["spotify:artist:a", "spotify:artist:b"]
    assert e.album.id == "spotify:album:alb-t2" and [a.id for a in e.album.artistes] == ["spotify:artist:a"]
    assert e.morceau.isrc == "FRt2"
    assert e.source == "spotify_api" and e.confiance == "haute" and e.duree_estimee


def test_duree_estimee_par_ecart_et_bornee_par_la_longueur():
    elements = [
        element("t1", "2026-12-07T20:00:00Z"),
        element("t2", "2026-12-07T20:00:10Z"),             # 10 s après la précédente : passé
        element("t3", "2026-12-07T20:30:00Z", 180_000),    # long écart : borné à 180 s
    ]
    ecoutes = spotify.ecoutes_depuis_historique(elements, REGLAGES)
    assert ecoutes[0].duree_ecoutee_s is None  # la plus ancienne : durée inconnue
    assert ecoutes[1].duree_ecoutee_s == 10
    assert ecoutes[2].duree_ecoutee_s == 180
    assert [e.morceau.id for e in ecoutes_valides(ecoutes, REGLAGES)] == ["spotify:track:t3"]


def test_fichier_local_ignore():
    local = element("x", "2026-12-07T20:00:00Z")
    local["track"]["id"] = None
    assert spotify.ecoutes_depuis_historique([local], REGLAGES) == []


def test_import_demande_le_nombre_d_ecoutes_des_reglages():
    http = FauxHttp(FausseReponse(200, {"items": [element("t1", "2026-12-07T20:00:00Z")]}))
    assert len(spotify.ecoutes_au_format_commun("t", REGLAGES, http=http)) == 1
    _, kw = http.appels[0]
    assert kw["params"]["limit"] == REGLAGES["catalogue"]["ecoutes_importees_max"]


# --- Connexion dans le même onglet, erreurs du point de jeton et de l'API ---


def test_demande_garde_l_ecran_de_retour():
    demandes = spotify.DemandesEnAttente()
    state, verif = demandes.creer(maintenant=0, retour="collection")
    assert demandes.consommer_avec_retour(state, maintenant=1) == (verif, "collection")
    assert demandes.consommer_avec_retour(state, maintenant=2) is None


class ReponseAvecEntetes(FausseReponse):
    def __init__(self, status_code, donnees=None, headers=None):
        super().__init__(status_code, donnees)
        self.headers = headers or {}


def test_limite_et_quota_de_spotify():
    with pytest.raises(spotify.LimiteSpotify) as limite:
        spotify.appeler_api("t", "/me", http=FauxHttp(ReponseAvecEntetes(429, {}, {"Retry-After": "12"})))
    assert (limite.value.retry_after_s, limite.value.quota) == (12, False)
    quota = ReponseAvecEntetes(429, {"error": {"status": 429, "reason": "QUOTA_EXCEEDED"}}, {"Retry-After": "600"})
    with pytest.raises(spotify.LimiteSpotify) as limite:
        spotify.renouveler_jeton("abc", "r1", http=FauxHttp(quota))
    assert limite.value.quota and "Quota" in str(limite.value)


def test_acces_expire_et_configuration_invalide():
    with pytest.raises(spotify.AccesExpire):
        spotify.appeler_api("t", "/me", http=FauxHttp(FausseReponse(401)))
    with pytest.raises(spotify.ErreurSpotify) as erreur:  # mauvais client_id : le jeton du joueur n'y est pour rien
        spotify.renouveler_jeton("abc", "r1", http=FauxHttp(FausseReponse(400, {"error": "invalid_client"})))
    assert not isinstance(erreur.value, spotify.JetonRefuse)
