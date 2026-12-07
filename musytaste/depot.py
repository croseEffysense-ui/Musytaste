"""Stockage des données des joueurs.

Deux implémentations de la même interface :
- DepotMemoire : pour les tests, et en secours quand Supabase n'est pas configuré (données perdues au redémarrage) ;
- DepotSupabase : la vraie base (schéma dans supabase/schema.sql).
"""

import uuid
from datetime import datetime


class DepotMemoire:
    def __init__(self):
        self._joueurs: dict[str, dict] = {}       # spotify_id -> joueur
        self._collection: dict[tuple, int] = {}   # (joueur_id, carte_id) -> exemplaires
        self._boosters: list[dict] = []

    def joueur_par_spotify(self, spotify_id: str, nom: str | None) -> str:
        joueur = self._joueurs.setdefault(spotify_id, {"id": str(uuid.uuid4())})
        joueur["nom"] = nom
        return joueur["id"]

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
