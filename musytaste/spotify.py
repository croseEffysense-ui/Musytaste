"""Connexion d'un compte Spotify (OAuth avec PKCE, sans secret client).

Python pur : aucune dépendance à Streamlit. Le transport HTTP est injectable
pour les tests.
"""

import base64
import hashlib
import secrets
import time
from dataclasses import dataclass, field
from urllib.parse import urlencode

import requests

URL_AUTORISATION = "https://accounts.spotify.com/authorize"
URL_JETON = "https://accounts.spotify.com/api/token"
URL_API = "https://api.spotify.com/v1"

# Accès demandés : écoutes récentes, morceau en cours, état du lecteur (volume, pour l'anti-triche).
SCOPES = ["user-read-recently-played", "user-read-currently-playing", "user-read-playback-state"]

DUREE_VIE_DEMANDE_S = 600  # une demande de connexion expire après 10 minutes


class ErreurSpotify(Exception):
    pass


def creer_verificateur() -> str:
    """Chaîne aléatoire de 64 caractères autorisés par PKCE."""
    return secrets.token_urlsafe(48)[:64]


def defi_pkce(verificateur: str) -> str:
    empreinte = hashlib.sha256(verificateur.encode("ascii")).digest()
    return base64.urlsafe_b64encode(empreinte).rstrip(b"=").decode("ascii")


def url_autorisation(client_id: str, redirect_uri: str, state: str, verificateur: str) -> str:
    parametres = {
        "client_id": client_id,
        "response_type": "code",
        "redirect_uri": redirect_uri,
        "state": state,
        "scope": " ".join(SCOPES),
        "code_challenge_method": "S256",
        "code_challenge": defi_pkce(verificateur),
    }
    return f"{URL_AUTORISATION}?{urlencode(parametres)}"


@dataclass
class DemandesEnAttente:
    """Garde côté serveur le vérificateur PKCE de chaque demande, le temps de l'aller-retour chez Spotify.

    Nécessaire car le retour depuis Spotify ouvre une nouvelle session de l'app.
    """

    _demandes: dict = field(default_factory=dict)

    def creer(self, maintenant: float | None = None) -> tuple[str, str]:
        maintenant = time.time() if maintenant is None else maintenant
        self._purger(maintenant)
        state, verificateur = secrets.token_urlsafe(24), creer_verificateur()
        self._demandes[state] = (verificateur, maintenant)
        return state, verificateur

    def consommer(self, state: str, maintenant: float | None = None) -> str | None:
        """Rend le vérificateur une seule fois, ou None si la demande est inconnue ou expirée."""
        maintenant = time.time() if maintenant is None else maintenant
        self._purger(maintenant)
        demande = self._demandes.pop(state, None)
        return demande[0] if demande else None

    def _purger(self, maintenant: float) -> None:
        for state, (_, cree) in list(self._demandes.items()):
            if maintenant - cree > DUREE_VIE_DEMANDE_S:
                del self._demandes[state]


def echanger_code(client_id: str, redirect_uri: str, code: str, verificateur: str, http=requests) -> dict:
    """Échange le code reçu au retour de Spotify contre les jetons d'accès."""
    reponse = http.post(
        URL_JETON,
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": client_id,
            "code_verifier": verificateur,
        },
        timeout=10,
    )
    if reponse.status_code != 200:
        raise ErreurSpotify(f"Échange du code refusé par Spotify ({reponse.status_code}).")
    return reponse.json()


def appeler_api(jeton: str, chemin: str, http=requests, **parametres) -> dict | None:
    reponse = http.get(
        f"{URL_API}{chemin}",
        headers={"Authorization": f"Bearer {jeton}"},
        params=parametres or None,
        timeout=10,
    )
    if reponse.status_code == 204:  # rien en cours de lecture
        return None
    if reponse.status_code == 403:
        raise ErreurSpotify("Compte non autorisé : il doit figurer dans User Management de l'app Spotify.")
    if reponse.status_code != 200:
        raise ErreurSpotify(f"Appel Spotify {chemin} refusé ({reponse.status_code}).")
    return reponse.json()


def profil(jeton: str, http=requests) -> dict:
    return appeler_api(jeton, "/me", http=http)


def ecoutes_recentes(jeton: str, limite: int = 5, http=requests) -> list[dict]:
    """Derniers morceaux écoutés, sous la forme {titre, artistes, ecoute_le}."""
    donnees = appeler_api(jeton, "/me/player/recently-played", http=http, limit=limite) or {}
    return [
        {
            "titre": element["track"]["name"],
            "artistes": ", ".join(a["name"] for a in element["track"]["artists"]),
            "ecoute_le": element["played_at"],
        }
        for element in donnees.get("items", [])
    ]


class LiaisonRefusee(Exception):
    pass


@dataclass
class Liaisons:
    """Un compte Spotify ne peut être lié qu'à un seul compte joueur.

    Délier bloque toute nouvelle liaison de ce compte Spotify pendant `delai_jours`.
    Stockage en mémoire pour l'instant : à brancher sur la base de données (phase 1).
    """

    delai_jours: float
    _par_spotify: dict = field(default_factory=dict)
    _delies_le: dict = field(default_factory=dict)

    def lier(self, joueur: str, spotify_id: str, maintenant: float | None = None) -> None:
        maintenant = time.time() if maintenant is None else maintenant
        actuel = self._par_spotify.get(spotify_id)
        if actuel == joueur:
            return
        if actuel is not None:
            raise LiaisonRefusee("Ce compte Spotify est déjà lié à un autre joueur.")
        if joueur in self._par_spotify.values():
            raise LiaisonRefusee("Ce joueur a déjà un compte Spotify lié.")
        delie = self._delies_le.get(spotify_id)
        if delie is not None and maintenant - delie < self.delai_jours * 86400:
            raise LiaisonRefusee("Ce compte Spotify a été délié récemment : nouvelle liaison impossible pour l'instant.")
        self._par_spotify[spotify_id] = joueur

    def delier(self, spotify_id: str, maintenant: float | None = None) -> None:
        if self._par_spotify.pop(spotify_id, None) is not None:
            self._delies_le[spotify_id] = time.time() if maintenant is None else maintenant

    def joueur_de(self, spotify_id: str) -> str | None:
        return self._par_spotify.get(spotify_id)
