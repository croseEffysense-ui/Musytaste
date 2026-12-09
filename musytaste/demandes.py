"""Demandes de compte (section 6.5 du document de conception).

Tant que l'app Spotify est en mode développement, seuls les comptes Spotify ajoutés à la main par
l'administrateur (Dashboard Spotify → User Management) peuvent se connecter. Le visiteur laisse donc
l'adresse e-mail de son compte Spotify ; l'administrateur l'ajoute chez Spotify puis valide la demande.

Données personnelles : l'adresse ne sert qu'à cette validation. Elle n'est montrée qu'à l'administrateur
et elle est effacée dès que la demande est refusée ou que le compte joueur est créé ; la demande est
supprimée avec le compte. Le visiteur est reconnu par un jeton gardé dans un cookie (la base n'en garde
que l'empreinte), pas par son adresse.
"""

import re
import secrets
from dataclasses import dataclass
from datetime import datetime

from musytaste import parcours
from musytaste.admin import AccesRefuse, est_admin
from musytaste.sessions import empreinte

NOM_COOKIE = "musytaste_demande"
DUREE_COOKIE_JOURS = 365  # réglage technique : le visiteur retrouve sa demande à son retour
LONGUEUR_MAX = 254        # longueur maximale d'une adresse e-mail (norme), pas une règle de jeu
FORME = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


class AdresseInvalide(ValueError):
    pass


@dataclass(frozen=True)
class Demande:
    id: int
    statut: str                 # parcours.EN_ATTENTE, VALIDEE ou REFUSEE
    cree_le: datetime
    email: str | None = None    # None une fois la demande traitée et le compte créé (ou refusée)
    joueur_id: str | None = None  # compte créé à partir de cette demande


def nettoyer(texte: str) -> str:
    return (texte or "").strip().lower()


def erreur_adresse(adresse: str) -> str | None:
    """Raison du refus d'une adresse, ou None si elle a la forme d'une adresse e-mail."""
    if not adresse:
        return "Saisissez l'adresse e-mail de votre compte Spotify."
    if len(adresse) > LONGUEUR_MAX or not FORME.fullmatch(adresse):
        return "Cette adresse e-mail n'est pas valide."
    return None


def envoyer(depot, texte: str, maintenant: datetime) -> tuple[str, Demande]:
    """Enregistre une demande « en attente » et rend (jeton à garder dans le cookie, demande).

    Une adresse déjà en attente ou validée (autre appareil, cookie effacé) retrouve sa demande : elle
    passe sur ce nouvel appareil. Lève AdresseInvalide."""
    adresse = nettoyer(texte)
    if raison := erreur_adresse(adresse):
        raise AdresseInvalide(raison)
    jeton = secrets.token_urlsafe(32)
    return jeton, depot.creer_demande(empreinte(jeton), adresse, maintenant)


def du_visiteur(depot, jeton: str | None) -> Demande | None:
    """Demande du visiteur reconnu par son cookie, ou None."""
    return depot.demande_par_empreinte(empreinte(jeton)) if jeton else None


def peut_creer_un_compte(demande: Demande | None) -> bool:
    """Un nouveau joueur n'est créé qu'avec une demande validée, pas encore utilisée."""
    return demande is not None and demande.statut == parcours.VALIDEE and demande.joueur_id is None


def traiter(depot, joueur_id: str | None, admin_id: str | None, demande_id: int, statut: str,
            maintenant: datetime) -> None:
    """Valide ou refuse une demande. Lève AccesRefuse pour tout autre joueur que l'administrateur
    (la base vérifie aussi, avec sa table `administrateur`)."""
    if not est_admin(joueur_id, admin_id):
        raise AccesRefuse("Seul l'administrateur peut valider ou refuser une demande de compte.")
    if statut not in (parcours.VALIDEE, parcours.REFUSEE):
        raise ValueError(f"Statut de demande inconnu : {statut!r}.")
    depot.traiter_demande(joueur_id, demande_id, statut, maintenant)
