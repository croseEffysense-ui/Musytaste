"""Import automatique des écoutes Spotify, sans action du joueur (sections 2.6 et 7.2 du document de conception).

Python pur : aucune dépendance à Streamlit. Utilisé par l'app à chaque ouverture, sur toutes les pages,
et utilisable par un import planifié (serveur, tâche programmée) : les mêmes règles s'appliquent partout.

- Le joueur relie Spotify une fois. Le jeton de renouvellement est gardé en base, chiffré (`chiffrement`).
  Il n'est jamais envoyé au navigateur ni écrit dans un message.
- Le jeton d'accès (1 h) est gardé en mémoire du serveur (`CacheAcces`), renouvelé seulement quand il expire.
- Un import a lieu au plus toutes les `catalogue.import_intervalle_minutes`, et jamais si le joueur l'a
  suspendu (`depot.import_auto`). La liaison reste en place pendant la suspension.
- Spotify refuse le jeton (`invalid_grant` : accès retiré, jeton expiré après 180 jours, ou déjà remplacé) :
  le jeton est effacé et le joueur relie son compte à nouveau. Exception : si un autre onglet (ou une autre
  instance) vient de le remplacer en base, on réessaie avec le nouveau au lieu de l'effacer.
- Panne, limite (429) ou quota dépassé : le jeton est gardé ; l'état le dit, sans rien faire planter.
"""

import threading
import time
from dataclasses import dataclass
from datetime import datetime

from musytaste import spotify
from musytaste.chiffrement import Coffre, JetonIllisible
from musytaste.jeu import ResultatImport, import_spotify_du, importer_ecoutes

# États rendus par `importer_si_du`, affichés dans la section « Plateforme ».
IMPORTE = "importe"          # import fait
A_JOUR = "a_jour"            # dernier import trop récent : rien à faire
SUSPENDU = "suspendu"        # le joueur a suspendu l'import
A_RELIER = "a_relier"        # pas d'accès gardé, ou Spotify l'a refusé : relier le compte
INDISPONIBLE = "indisponible"  # Spotify ou la base injoignable, compte refusé : on réessaiera
LIMITE = "limite"            # Spotify demande de patienter (429) ou quota de l'app dépassé
SANS_CLE = "sans_cle"        # clé de chiffrement absente des secrets : rien n'est gardé

# Réglage technique, pas une règle de jeu : le jeton d'accès est renouvelé un peu avant son expiration.
MARGE_EXPIRATION_S = 60
_MESSAGE_RELIER = "Spotify n'accepte plus l'accès à vos écoutes : reliez à nouveau votre compte."


class PasDeLiaison(spotify.ErreurSpotify):
    """Aucun accès Spotify gardé pour ce joueur."""


class CacheAcces:
    """Jetons d'accès Spotify en mémoire du serveur : joueur -> (jeton, expiration). Partagé par les onglets
    d'une même instance de l'app, pour ne pas renouveler le jeton à chaque visite."""

    def __init__(self):
        self._acces: dict[str, tuple[str, float]] = {}
        self._verrou = threading.Lock()

    def __repr__(self) -> str:
        return f"CacheAcces({len(self._acces)} joueur(s))"  # jamais les jetons

    def lire(self, joueur_id: str, maintenant_s: float) -> str | None:
        with self._verrou:
            garde = self._acces.get(joueur_id)
        if garde and garde[1] - MARGE_EXPIRATION_S > maintenant_s:
            return garde[0]
        return None

    def garder(self, joueur_id: str, jeton: str, expire_dans_s: float, maintenant_s: float) -> None:
        with self._verrou:
            self._acces[joueur_id] = (jeton, maintenant_s + expire_dans_s)

    def oublier(self, joueur_id: str) -> None:
        with self._verrou:
            self._acces.pop(joueur_id, None)


@dataclass(frozen=True)
class Contexte:
    """Ce qu'il faut pour parler à Spotify : identifiant de l'app (PKCE, sans secret), coffre, cache et
    transport HTTP (remplaçable dans les tests : aucun appel réel)."""

    client_id: str
    coffre: Coffre | None
    cache: CacheAcces
    http: object = spotify.requests


@dataclass(frozen=True)
class EtatImport:
    etat: str
    resultat: ResultatImport | None = None
    message: str | None = None
    retry_after_s: int | None = None


def garder_liaison(depot, joueur_id: str, jetons: dict, ctx: Contexte, maintenant_s: float | None = None) -> bool:
    """À la connexion Spotify : garde le jeton de renouvellement chiffré et le jeton d'accès en mémoire.
    Rend False si rien n'a pu être gardé (pas de clé de chiffrement, ou Spotify n'a pas donné de jeton)."""
    maintenant_s = time.time() if maintenant_s is None else maintenant_s
    if jetons.get("access_token"):
        ctx.cache.garder(joueur_id, jetons["access_token"], jetons.get("expires_in", 3600), maintenant_s)
    if ctx.coffre is None or not jetons.get("refresh_token"):
        return False
    depot.enregistrer_jeton_spotify(joueur_id, ctx.coffre.chiffrer(jetons["refresh_token"]))
    return True


def _renouveler(depot, joueur_id: str, valeur_gardee: str, ctx: Contexte) -> dict:
    """Renouvelle l'accès avec la valeur gardée en base ; garde le nouveau jeton de renouvellement s'il y en a un."""
    jeton, a_rechiffrer = ctx.coffre.dechiffrer(valeur_gardee)
    reponse = spotify.renouveler_jeton(ctx.client_id, jeton, http=ctx.http)
    if reponse.get("refresh_token"):
        depot.enregistrer_jeton_spotify(joueur_id, ctx.coffre.chiffrer(reponse["refresh_token"]))
    elif a_rechiffrer:  # ancien jeton gardé en clair : réécrit chiffré
        depot.enregistrer_jeton_spotify(joueur_id, ctx.coffre.chiffrer(jeton))
    return reponse


def jeton_acces(depot, joueur_id: str, ctx: Contexte, maintenant_s: float | None = None) -> str:
    """Jeton d'accès valable, renouvelé sans action du joueur si besoin.

    Lève PasDeLiaison (rien de gardé), JetonRefuse (accès à relier ; le jeton gardé est effacé),
    ou ErreurSpotify / LimiteSpotify (panne, limite : le jeton gardé reste)."""
    maintenant_s = time.time() if maintenant_s is None else maintenant_s
    if acces := ctx.cache.lire(joueur_id, maintenant_s):
        return acces
    garde = depot.jeton_spotify(joueur_id)
    if garde is None:
        raise PasDeLiaison("Aucun compte Spotify relié.")
    try:
        reponse = _renouveler(depot, joueur_id, garde[0], ctx)
    except (spotify.JetonRefuse, JetonIllisible) as refus:
        relu = depot.jeton_spotify(joueur_id)
        if isinstance(refus, spotify.JetonRefuse) and relu is not None and relu[0] != garde[0]:
            # Un autre onglet vient de remplacer le jeton : on réessaie avec le nouveau, sans rien effacer.
            try:
                reponse = _renouveler(depot, joueur_id, relu[0], ctx)
            except (spotify.JetonRefuse, JetonIllisible) as second:
                depot.supprimer_jeton_spotify(joueur_id)
                raise spotify.JetonRefuse(_MESSAGE_RELIER) from second
        else:
            depot.supprimer_jeton_spotify(joueur_id)
            raise spotify.JetonRefuse(_MESSAGE_RELIER) from refus
    ctx.cache.garder(joueur_id, reponse["access_token"], reponse.get("expires_in", 3600), maintenant_s)
    return reponse["access_token"]



def _ecoutes(depot, joueur_id: str, reglages: dict, ctx: Contexte, maintenant_s: float):
    """Écoutes récentes ; un jeton d'accès refusé (401) est renouvelé une fois, puis l'appel refait."""
    acces = jeton_acces(depot, joueur_id, ctx, maintenant_s)
    try:
        return spotify.ecoutes_au_format_commun(acces, reglages, http=ctx.http)
    except spotify.AccesExpire:
        ctx.cache.oublier(joueur_id)
        acces = jeton_acces(depot, joueur_id, ctx, maintenant_s)
        try:
            return spotify.ecoutes_au_format_commun(acces, reglages, http=ctx.http)
        except spotify.AccesExpire as refus:
            ctx.cache.oublier(joueur_id)
            depot.supprimer_jeton_spotify(joueur_id)
            raise spotify.JetonRefuse(_MESSAGE_RELIER) from refus


def importer_si_du(depot, joueur_id: str, reglages: dict, maintenant: datetime, ctx: Contexte,
                   maintenant_s: float | None = None) -> EtatImport:
    """Importe les écoutes récentes du joueur si c'est le moment. Ne lève jamais : rend un état.

    Ordre : import suspendu par le joueur → rien ; pas d'accès gardé → à relier ; intervalle minimum pas
    écoulé → à jour ; sinon renouvellement de l'accès si besoin, lecture des écoutes, import (qui respecte
    la suspension de la création de cartes par l'administrateur) et date du dernier import notée.
    Une limite de Spotify (429, quota) note aussi la date, pour ne pas réessayer avant l'intervalle."""
    maintenant_s = maintenant.timestamp() if maintenant_s is None else maintenant_s
    try:
        if not depot.import_auto(joueur_id):
            return EtatImport(SUSPENDU)
        garde = depot.jeton_spotify(joueur_id)
    except Exception:  # noqa: BLE001 — base injoignable ou migration pas encore appliquée
        return EtatImport(INDISPONIBLE, message="Import de vos écoutes impossible pour l'instant : la base ne répond pas.")
    if garde is None:
        return EtatImport(A_RELIER)
    if not import_spotify_du(garde[1], maintenant, reglages):
        return EtatImport(A_JOUR)
    if ctx.coffre is None:
        return EtatImport(SANS_CLE, message="Import automatique indisponible : configuration de l'app incomplète.")
    try:
        ecoutes = _ecoutes(depot, joueur_id, reglages, ctx, maintenant_s)
        resultat = importer_ecoutes(depot, joueur_id, ecoutes, reglages, maintenant)
        depot.noter_import_spotify(joueur_id, maintenant)
    except (spotify.JetonRefuse, PasDeLiaison) as refus:
        return EtatImport(A_RELIER, message=str(refus) if isinstance(refus, spotify.JetonRefuse) else None)
    except spotify.LimiteSpotify as limite:
        try:
            depot.noter_import_spotify(joueur_id, maintenant)
        except Exception:  # noqa: BLE001 — base injoignable : on réessaiera à la prochaine visite
            pass
        return EtatImport(LIMITE, message=str(limite), retry_after_s=limite.retry_after_s)
    except spotify.CompteNonAutorise as refus:
        return EtatImport(INDISPONIBLE, message=str(refus))
    except spotify.ErreurSpotify as erreur:
        return EtatImport(INDISPONIBLE, message=f"Spotify ne répond pas pour l'instant ({erreur}) : "
                                                "vos écoutes seront importées à la prochaine visite.")
    except Exception as erreur:  # noqa: BLE001 — réseau, base : l'import ne doit pas empêcher de jouer
        return EtatImport(INDISPONIBLE, message=f"Import de vos écoutes impossible pour l'instant "
                                                f"({type(erreur).__name__}).")
    return EtatImport(IMPORTE, resultat=resultat)


def importer_tous(depot, reglages: dict, maintenant: datetime, ctx: Contexte) -> dict[str, int]:
    """Import planifié, sans visite : chaque joueur relié passe par `importer_si_du` (suspension du joueur,
    intervalle minimum et suspension de la création de cartes respectés). Rend le nombre de joueurs par état,
    sans identifiant : le résultat peut être affiché dans un journal public."""
    comptes: dict[str, int] = {}
    for joueur_id in depot.joueurs_lies():
        etat = importer_si_du(depot, joueur_id, reglages, maintenant, ctx).etat
        comptes[etat] = comptes.get(etat, 0) + 1
    return comptes
