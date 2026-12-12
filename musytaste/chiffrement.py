"""Chiffrement du jeton de renouvellement Spotify gardé en base (section 7.2 du document de conception).

Python pur : aucune dépendance à Streamlit. La clé vient des secrets de l'app (`SPOTIFY_CLE_CHIFFREMENT`),
jamais de la base : une fuite de la base seule ne donne pas accès aux comptes Spotify des joueurs.
Chiffrement authentifié Fernet (AES + HMAC), de la bibliothèque `cryptography`.

Les valeurs chiffrées commencent par `PREFIXE`. Une valeur sans ce préfixe est un ancien jeton gardé en
clair (avant le chiffrement) : elle reste lisible une dernière fois, et l'appelant la réécrit chiffrée.
"""

from dataclasses import dataclass

from cryptography.fernet import Fernet, InvalidToken

PREFIXE = "v1:"


class CleInvalide(ValueError):
    """La clé de chiffrement des secrets n'est pas une clé Fernet (32 octets en base64 URL)."""


class JetonIllisible(Exception):
    """La valeur gardée ne se déchiffre pas avec la clé actuelle (clé changée, ou valeur abîmée)."""


def generer_cle() -> str:
    """Nouvelle clé, à coller dans les secrets (docs/SETUP.md). Jamais écrite dans le dépôt."""
    return Fernet.generate_key().decode("ascii")


@dataclass(frozen=True)
class Coffre:
    """Chiffre et déchiffre les jetons avec la clé des secrets. Sa représentation ne montre pas la clé."""

    cle: str

    def __post_init__(self):
        try:
            object.__setattr__(self, "_fernet", Fernet(self.cle.encode("ascii")))
        except (ValueError, TypeError, UnicodeEncodeError) as erreur:
            raise CleInvalide("Clé de chiffrement invalide : générez-la comme indiqué dans docs/SETUP.md.") from erreur

    def __repr__(self) -> str:
        return "Coffre(cle=…)"

    def chiffrer(self, jeton: str) -> str:
        return PREFIXE + self._fernet.encrypt(jeton.encode("utf-8")).decode("ascii")

    def dechiffrer(self, valeur: str) -> tuple[str, bool]:
        """(jeton en clair, à réécrire chiffré). Lève JetonIllisible si la clé ne correspond pas."""
        if not valeur.startswith(PREFIXE):
            return valeur, True  # ancien jeton gardé en clair
        try:
            return self._fernet.decrypt(valeur[len(PREFIXE):].encode("ascii")).decode("utf-8"), False
        except (InvalidToken, UnicodeError) as erreur:
            raise JetonIllisible("L'accès Spotify gardé ne se déchiffre plus : reliez à nouveau votre compte.") from erreur
