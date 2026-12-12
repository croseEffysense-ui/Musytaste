"""Sessions de connexion : rester connecté d'une visite à l'autre.

Le navigateur garde un jeton aléatoire dans un cookie. La base ne garde que son empreinte :
une fuite de la base ne permet donc pas de se faire passer pour un joueur.
"""

import hashlib
import secrets
from datetime import datetime, timedelta

NOM_COOKIE = "musytaste_session"
DUREE_SESSION_JOURS = 30  # réglage technique, pas une règle de jeu


def empreinte(jeton: str) -> str:
    return hashlib.sha256(jeton.encode("utf-8")).hexdigest()


def ouvrir_session(depot, joueur_id: str, maintenant: datetime) -> str:
    """Crée une session et rend le jeton à confier au navigateur. Les sessions expirées du joueur sont effacées."""
    jeton = secrets.token_urlsafe(32)
    depot.creer_session(empreinte(jeton), joueur_id, maintenant + timedelta(days=DUREE_SESSION_JOURS), maintenant)
    return jeton


def joueur_de_session(depot, jeton: str | None, maintenant: datetime) -> str | None:
    """Joueur lié au jeton, ou None si le jeton est absent, inconnu ou expiré."""
    if not jeton:
        return None
    return depot.joueur_de_session(empreinte(jeton), maintenant)


def fermer_session(depot, jeton: str | None) -> None:
    if jeton:
        depot.supprimer_session(empreinte(jeton))
