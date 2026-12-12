"""Connexion d'un compte Spotify (OAuth avec PKCE, sans secret client).

Python pur : aucune dépendance à Streamlit. Le transport HTTP est injectable
pour les tests.
"""

import base64
import hashlib
import secrets
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from urllib.parse import urlencode

import requests

from musytaste.ecoutes import AlbumSource, ArtisteSource, Ecoute, MorceauSource, confiance_de

SOURCE = "spotify_api"

URL_AUTORISATION = "https://accounts.spotify.com/authorize"
URL_JETON = "https://accounts.spotify.com/api/token"
URL_API = "https://api.spotify.com/v1"

# Accès demandés : écoutes récentes, morceau en cours, état du lecteur (volume, pour l'anti-triche).
SCOPES = ["user-read-recently-played", "user-read-currently-playing", "user-read-playback-state"]

DUREE_VIE_DEMANDE_S = 600  # une demande de connexion expire après 10 minutes


class ErreurSpotify(Exception):
    pass


class CompteNonAutorise(ErreurSpotify):
    """Spotify refuse ce compte (403) : en mode développement, il n'est pas dans la liste des utilisateurs
    ajoutés par l'administrateur (User Management). C'est le seul filtre d'accès de la phase de test."""


def creer_verificateur() -> str:
    """Chaîne aléatoire de 64 caractères autorisés par PKCE."""
    return secrets.token_urlsafe(48)[:64]


def defi_pkce(verificateur: str) -> str:
    empreinte = hashlib.sha256(verificateur.encode("ascii")).digest()
    return base64.urlsafe_b64encode(empreinte).rstrip(b"=").decode("ascii")


def url_autorisation(client_id: str, redirect_uri: str, state: str, verificateur: str,
                     changer_de_compte: bool = False) -> str:
    """`changer_de_compte` : Spotify affiche sa page d'accord au lieu de reprendre le compte déjà ouvert
    dans le navigateur, avec un lien pour en changer (après un refus, pour relier le bon compte)."""
    parametres = {
        "client_id": client_id,
        "response_type": "code",
        "redirect_uri": redirect_uri,
        "state": state,
        "scope": " ".join(SCOPES),
        "code_challenge_method": "S256",
        "code_challenge": defi_pkce(verificateur),
    }
    if changer_de_compte:
        parametres["show_dialog"] = "true"
    return f"{URL_AUTORISATION}?{urlencode(parametres)}"


@dataclass
class DemandesEnAttente:
    """Garde côté serveur le vérificateur PKCE de chaque demande, le temps de l'aller-retour chez Spotify.

    Nécessaire car le retour depuis Spotify ouvre une nouvelle session de l'app.
    """

    _demandes: dict = field(default_factory=dict)

    def creer(self, maintenant: float | None = None, retour: str | None = None) -> tuple[str, str]:
        """`retour` : écran où ramener le joueur après Spotify (la connexion se fait dans le même onglet)."""
        maintenant = time.time() if maintenant is None else maintenant
        self._purger(maintenant)
        state, verificateur = secrets.token_urlsafe(24), creer_verificateur()
        self._demandes[state] = (verificateur, maintenant, retour)
        return state, verificateur

    def consommer(self, state: str, maintenant: float | None = None) -> str | None:
        """Rend le vérificateur une seule fois, ou None si la demande est inconnue ou expirée."""
        demande = self.consommer_avec_retour(state, maintenant)
        return demande[0] if demande else None

    def consommer_avec_retour(self, state: str, maintenant: float | None = None) -> tuple[str, str | None] | None:
        """(vérificateur, écran de retour), une seule fois, ou None si la demande est inconnue ou expirée."""
        maintenant = time.time() if maintenant is None else maintenant
        self._purger(maintenant)
        demande = self._demandes.pop(state, None)
        return (demande[0], demande[2]) if demande else None

    def _purger(self, maintenant: float) -> None:
        for state, (_, cree, _) in list(self._demandes.items()):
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


class JetonRefuse(ErreurSpotify):
    """Le jeton de renouvellement n'est plus accepté (accès retiré par le joueur, ou jeton expiré)."""


class AccesExpire(ErreurSpotify):
    """Le jeton d'accès (1 h) n'est plus accepté par l'API (401) : il faut le renouveler."""


class LimiteSpotify(ErreurSpotify):
    """Spotify demande d'attendre (429). `quota` : quota de l'app dépassé, à ne pas réessayer tout de suite."""

    def __init__(self, message: str, retry_after_s: int | None = None, quota: bool = False):
        super().__init__(message)
        self.retry_after_s, self.quota = retry_after_s, quota


def _donnees(reponse) -> dict:
    """Corps JSON de la réponse, ou {} : il n'est jamais recopié dans un message (il peut citer un jeton)."""
    try:
        donnees = reponse.json()
    except ValueError:
        return {}
    return donnees if isinstance(donnees, dict) else {}


def _limite(reponse) -> LimiteSpotify:
    entetes = getattr(reponse, "headers", None) or {}
    try:
        attente = int(entetes.get("Retry-After"))
    except (TypeError, ValueError):
        attente = None
    erreur = _donnees(reponse).get("error")
    quota = (erreur.get("reason") if isinstance(erreur, dict) else None) == "QUOTA_EXCEEDED"
    message = ("Quota de l'app dépassé chez Spotify : import suspendu pour l'instant." if quota
               else "Spotify demande de patienter avant le prochain import.")
    return LimiteSpotify(message, attente, quota)


def renouveler_jeton(client_id: str, jeton_renouvellement: str, http=requests) -> dict:
    """Nouveau jeton d'accès à partir du jeton de renouvellement gardé en base (PKCE : sans secret client).

    Spotify peut rendre un nouveau jeton de renouvellement (`refresh_token`) : il remplace alors l'ancien,
    qui ne marche plus. Sans `refresh_token` dans la réponse, l'ancien reste valable.
    Seul `invalid_grant` (jeton expiré, retiré par le joueur ou déjà remplacé) lève JetonRefuse ;
    une panne, une limite ou une erreur de configuration laissent le jeton en place.
    """
    reponse = http.post(
        URL_JETON,
        data={"grant_type": "refresh_token", "refresh_token": jeton_renouvellement, "client_id": client_id},
        timeout=10,
    )
    if reponse.status_code == 200:
        return reponse.json()
    if reponse.status_code == 429:
        raise _limite(reponse)
    if _donnees(reponse).get("error") == "invalid_grant":
        raise JetonRefuse("Spotify n'accepte plus l'accès à vos écoutes : reliez à nouveau votre compte.")
    raise ErreurSpotify(f"Renouvellement de l'accès Spotify refusé ({reponse.status_code}).")


def appeler_api(jeton: str, chemin: str, http=requests, **parametres) -> dict | None:
    reponse = http.get(
        f"{URL_API}{chemin}",
        headers={"Authorization": f"Bearer {jeton}"},
        params=parametres or None,
        timeout=10,
    )
    if reponse.status_code == 204:  # rien en cours de lecture
        return None
    if reponse.status_code == 401:
        raise AccesExpire("Accès Spotify expiré.")
    if reponse.status_code == 429:
        raise _limite(reponse)
    if reponse.status_code == 403:
        raise CompteNonAutorise(
            "Ce compte Spotify n'a pas accès à Musytaste : pendant la phase de test, seuls les comptes "
            "invités par l'administrateur peuvent jouer. Si vous êtes invité, reliez le compte Spotify "
            "qu'il a ajouté."
        )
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


def ecoutes_au_format_commun(jeton: str, reglages: dict, http=requests) -> list[Ecoute]:
    """Écoutes récentes du joueur au format commun, durées estimées (voir ecoutes_depuis_historique)."""
    limite = reglages["catalogue"]["ecoutes_importees_max"]
    donnees = appeler_api(jeton, "/me/player/recently-played", http=http, limit=limite) or {}
    return ecoutes_depuis_historique(donnees.get("items", []), reglages)


def _artistes(liste: list[dict]) -> tuple[ArtisteSource, ...]:
    return tuple(ArtisteSource(f"spotify:artist:{a['id']}", a["name"]) for a in liste if a.get("id"))


def ecoutes_depuis_historique(elements: list[dict], reglages: dict) -> list[Ecoute]:
    """Convertit la réponse de /me/player/recently-played au format commun.

    L'API ne donne pas la durée écoutée, seulement `played_at` et la longueur du morceau.
    Hypothèse (constatée par des développeurs, non écrite dans la documentation) : `played_at`
    marque la fin de l'écoute. La durée écoutée est donc au plus l'écart avec l'écoute
    précédente, et au plus la longueur du morceau. L'écoute la plus ancienne n'a pas
    d'écoute précédente : sa durée reste inconnue et elle n'est pas valide.
    """
    confiance = confiance_de(SOURCE, reglages)
    utiles = [
        e for e in elements
        if e.get("track") and e["track"].get("id") and e["track"].get("album", {}).get("id")
    ]  # les fichiers locaux n'ont pas d'identifiant Spotify
    utiles.sort(key=lambda e: e["played_at"])
    ecoutes, fin_precedente = [], None
    for element in utiles:
        piste = element["track"]
        fin = datetime.fromisoformat(element["played_at"])
        longueur_s = piste["duration_ms"] / 1000
        duree = None if fin_precedente is None else min(longueur_s, (fin - fin_precedente).total_seconds())
        album = piste["album"]
        ecoutes.append(Ecoute(
            morceau=MorceauSource(
                f"spotify:track:{piste['id']}", piste["name"], piste["duration_ms"],
                _artistes(piste["artists"]), (piste.get("external_ids") or {}).get("isrc"),
            ),
            album=AlbumSource(f"spotify:album:{album['id']}", album["name"], _artistes(album.get("artists", []))),
            debut=fin - timedelta(seconds=duree if duree is not None else longueur_s),
            duree_ecoutee_s=duree,
            source=SOURCE,
            confiance=confiance,
            duree_estimee=True,
        ))
        fin_precedente = fin
    return ecoutes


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
