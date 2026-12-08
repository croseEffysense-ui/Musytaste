"""Stockage des données des joueurs.

Deux implémentations de la même interface :
- DepotMemoire : pour les tests, et en secours quand Supabase n'est pas configuré (données perdues au redémarrage) ;
- DepotSupabase : la vraie base (schéma dans supabase/schema.sql).
"""

import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime

TABLES = ("joueurs", "collection", "boosters", "sessions")


@dataclass
class EtatBase:
    """Résultat d'une vérification de la connexion à la base."""

    niveau: str  # "ok", "memoire" ou "erreur"
    titre: str
    detail: str = ""
    latence_ms: int | None = None
    lignes: dict = field(default_factory=dict)  # nombre de lignes par table


def expliquer_erreur(erreur: Exception) -> str:
    """Traduit une erreur technique de Supabase en cause probable et action à faire."""
    texte = f"{type(erreur).__name__} {erreur}"
    if "PGRST205" in texte or "42P01" in texte or "Could not find the table" in texte or "does not exist" in texte:
        return "Tables absentes : exécutez supabase/schema.sql dans le SQL Editor de Supabase."
    if "Invalid URL" in texte:
        return "Adresse invalide : vérifiez supabase.url (du type https://xxxx.supabase.co)."
    if "401" in texte or "Invalid API key" in texte or "JWT" in texte or "Unauthorized" in texte:
        return "Clé refusée : vérifiez supabase.cle_secrete (clé secret ou service_role, pas la clé publique)."
    if "permission denied" in texte or "42501" in texte:
        return (
            "Accès refusé. Soit la clé est la clé publique (anon / publishable) au lieu de la clé secrète, "
            "soit les droits manquent : relancez supabase/schema.sql en entier dans le SQL Editor."
        )
    if "getaddrinfo" in texte or "ConnectError" in texte or "Name or service not known" in texte or "timed out" in texte.lower():
        return "Serveur injoignable : adresse erronée, projet en pause (relancez-le dans Supabase) ou réseau coupé."
    return f"Erreur inattendue : {texte[:200]}"


class DepotMemoire:
    def __init__(self):
        self._joueurs: dict[str, dict] = {}       # spotify_id -> joueur
        self._collection: dict[tuple, int] = {}   # (joueur_id, carte_id) -> exemplaires
        self._boosters: list[dict] = []
        self._sessions: dict[str, tuple[str, datetime]] = {}  # empreinte du jeton -> (joueur_id, expire_le)

    def joueur_par_spotify(self, spotify_id: str, nom: str | None) -> str:
        joueur = self._joueurs.setdefault(spotify_id, {"id": str(uuid.uuid4())})
        joueur["nom"] = nom
        return joueur["id"]

    def nom_joueur(self, joueur_id: str) -> str | None:
        return next((j["nom"] for j in self._joueurs.values() if j["id"] == joueur_id), None)

    def creer_session(self, empreinte: str, joueur_id: str, expire_le: datetime) -> None:
        self._sessions[empreinte] = (joueur_id, expire_le)

    def joueur_de_session(self, empreinte: str, maintenant: datetime) -> str | None:
        session = self._sessions.get(empreinte)
        return session[0] if session and session[1] > maintenant else None

    def supprimer_session(self, empreinte: str) -> None:
        self._sessions.pop(empreinte, None)

    def dernier_booster(self, joueur_id: str, type_booster: str) -> datetime | None:
        dates = [b["ouvert_le"] for b in self._boosters if b["joueur_id"] == joueur_id and b["type"] == type_booster]
        return max(dates, default=None)

    def enregistrer_booster(self, joueur_id: str, type_booster: str, carte_ids: list[str], moment: datetime) -> None:
        self._boosters.append({"joueur_id": joueur_id, "type": type_booster, "cartes": carte_ids, "ouvert_le": moment})

    def ajouter_carte(self, joueur_id: str, carte_id: str, max_exemplaires: int) -> None:
        cle = (joueur_id, carte_id)
        self._collection[cle] = min(self._collection.get(cle, 0) + 1, max_exemplaires)

    def collection(self, joueur_id: str) -> dict[str, int]:
        return {carte: n for (joueur, carte), n in self._collection.items() if joueur == joueur_id}

    def verifier(self) -> EtatBase:
        return EtatBase(
            "memoire",
            "Base de données non configurée : données en mémoire, perdues au redémarrage",
            "Ajoutez la section [supabase] dans les secrets (voir docs/SETUP.md, section 7).",
            lignes={
                "joueurs": len(self._joueurs),
                "collection": len(self._collection),
                "boosters": len(self._boosters),
                "sessions": len(self._sessions),
            },
        )


class DepotSupabase:
    def __init__(self, client):
        self.db = client

    @classmethod
    def depuis_config(cls, url: str, cle_secrete: str) -> "DepotSupabase":
        from supabase import create_client

        return cls(create_client(url, cle_secrete))

    def joueur_par_spotify(self, spotify_id: str, nom: str | None) -> str:
        reponse = self.db.table("joueurs").upsert({"spotify_id": spotify_id, "nom": nom}, on_conflict="spotify_id").execute()
        return reponse.data[0]["id"]

    def nom_joueur(self, joueur_id: str) -> str | None:
        reponse = self.db.table("joueurs").select("nom").eq("id", joueur_id).limit(1).execute()
        return reponse.data[0]["nom"] if reponse.data else None

    def creer_session(self, empreinte: str, joueur_id: str, expire_le: datetime) -> None:
        self.db.table("sessions").insert(
            {"empreinte": empreinte, "joueur_id": joueur_id, "expire_le": expire_le.isoformat()}
        ).execute()

    def joueur_de_session(self, empreinte: str, maintenant: datetime) -> str | None:
        reponse = (
            self.db.table("sessions").select("joueur_id")
            .eq("empreinte", empreinte).gt("expire_le", maintenant.isoformat())
            .limit(1).execute()
        )
        return reponse.data[0]["joueur_id"] if reponse.data else None

    def supprimer_session(self, empreinte: str) -> None:
        self.db.table("sessions").delete().eq("empreinte", empreinte).execute()

    def dernier_booster(self, joueur_id: str, type_booster: str) -> datetime | None:
        reponse = (
            self.db.table("boosters").select("ouvert_le")
            .eq("joueur_id", joueur_id).eq("type", type_booster)
            .order("ouvert_le", desc=True).limit(1).execute()
        )
        return datetime.fromisoformat(reponse.data[0]["ouvert_le"]) if reponse.data else None

    def enregistrer_booster(self, joueur_id: str, type_booster: str, carte_ids: list[str], moment: datetime) -> None:
        self.db.table("boosters").insert(
            {"joueur_id": joueur_id, "type": type_booster, "cartes": carte_ids, "ouvert_le": moment.isoformat()}
        ).execute()

    def ajouter_carte(self, joueur_id: str, carte_id: str, max_exemplaires: int) -> None:
        self.db.rpc("ajouter_carte", {"p_joueur": joueur_id, "p_carte": carte_id, "p_max": max_exemplaires}).execute()

    def collection(self, joueur_id: str) -> dict[str, int]:
        reponse = self.db.table("collection").select("carte_id, exemplaires").eq("joueur_id", joueur_id).execute()
        return {ligne["carte_id"]: ligne["exemplaires"] for ligne in reponse.data}

    def verifier(self) -> EtatBase:
        """Interroge chaque table (comptage seul, aucune donnée lue) et mesure le temps de réponse."""
        debut = time.perf_counter()
        lignes = {}
        try:
            for table in TABLES:
                lignes[table] = self.db.table(table).select("*", count="exact", head=True).execute().count
        except Exception as erreur:  # noqa: BLE001 — toute erreur est affichée telle quelle à l'équipe
            return EtatBase("erreur", "Connexion à la base impossible", expliquer_erreur(erreur), lignes=lignes)
        latence = round((time.perf_counter() - debut) * 1000 / len(TABLES))
        return EtatBase("ok", "Base de données connectée (Supabase)", latence_ms=latence, lignes=lignes)


@dataclass
class DepotIndisponible(DepotMemoire):
    """Supabase est configuré mais le client n'a pas pu être créé : on joue en mémoire et on le signale."""

    erreur: Exception = None

    def __post_init__(self):
        DepotMemoire.__init__(self)

    def verifier(self) -> EtatBase:
        return EtatBase(
            "erreur",
            "Connexion à la base impossible : données en mémoire, perdues au redémarrage",
            expliquer_erreur(self.erreur),
        )
