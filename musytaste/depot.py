"""Stockage des données des joueurs.

Deux implémentations de la même interface :
- DepotMemoire : pour les tests, et en secours quand Supabase n'est pas configuré (données perdues au redémarrage) ;
- DepotSupabase : la vraie base (schéma dans supabase/schema.sql).
"""

import copy
import threading
import time
import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone

from musytaste import parcours
from musytaste.admin import AccesRefuse, Modification
from musytaste.catalogue import Entite, decouper_id_carte
from musytaste.demandes import Demande
from musytaste.ecoutes import EcouteHistorique
from musytaste.progression import GainXP, XPReservee
from musytaste.pseudo import PseudoPris, cle as cle_pseudo
from musytaste.vinyles import MouvementVinyles, Ouverture, SoldeInsuffisant, cle_bonus, cle_doublon

TABLES = ("joueurs", "collection", "boosters", "sessions", "artistes", "albums", "morceaux", "ecoutes",
          "jetons_spotify", "gains_xp", "xp_reservee", "mouvements_vinyles", "reglages_modifies",
          "historique_reglages", "demandes_compte", "boosters_offerts")
TABLE_DE = {"artiste": "artistes", "album": "albums", "morceau": "morceaux"}
TAILLE_PAGE = 1000  # nombre maximal de lignes rendues par Supabase en une requête (réglage par défaut)
# Réglage technique, pas une règle de jeu : durée pendant laquelle le catalogue et l'historique d'écoute
# lus dans Supabase sont gardés en mémoire. Ce que l'app écrit elle-même vide le cache tout de suite ;
# seules les écritures d'une autre instance de l'app peuvent mettre jusqu'à cette durée à apparaître.
DUREE_CACHE_S = 60


PREFIXE_OFFERT = "offert:"  # clé d'un booster offert par l'administrateur : « offert:<id du don> »


@dataclass(frozen=True)
class Offre:
    """Un booster offert à tous les joueurs d'un coup, pour l'historique de l'écran d'administration."""

    offert_le: datetime
    joueurs: int   # joueurs qui l'ont reçu (ceux qui avaient un compte à ce moment)
    ouverts: int   # combien l'ont déjà ouvert


def _offres(lignes: list[dict], ouverts: set[int], limite: int) -> list[Offre]:
    """Regroupe les dons d'un même clic (même date), du plus récent au plus ancien."""
    par_date: dict[datetime, list[int]] = {}
    for ligne in lignes:
        par_date.setdefault(ligne["offert_le"], []).append(ligne["id"])
    return [
        Offre(moment, len(ids), sum(i in ouverts for i in ids))
        for moment, ids in sorted(par_date.items(), reverse=True)[:limite]
    ]


class BoosterEnCours(Exception):
    """Le joueur ouvre déjà un booster : un seul à la fois."""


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
        self._catalogue: dict[str, Entite] = {}   # carte_id -> élément ; vide au départ
        self._obtenu_le: dict[tuple, datetime] = {}  # (joueur_id, carte_id) -> première obtention
        self._ecoutes: dict[tuple, EcouteHistorique] = {}  # (joueur_id, morceau_id, fin) -> écoute
        self._jetons_spotify: dict[str, dict] = {}  # joueur_id -> jeton de renouvellement, dernier import
        self._pseudos: dict[str, str] = {}         # joueur_id -> pseudo
        self._xp: dict[str, int] = {}              # joueur_id -> XP totale
        self._gains_xp: list[dict] = []            # journal : joueur, source, clé, montant, date
        self._xp_reservee: list[tuple[str, XPReservee]] = []  # (joueur, XP de carte mise de côté)
        self._vinyles: dict[str, int] = {}         # joueur_id -> solde
        self._mouvements: list[tuple[str, MouvementVinyles]] = []  # journal : (joueur, mouvement)
        self._verrou = threading.Lock()            # protège `_ouvertures` (l'app sert plusieurs visiteurs à la fois)
        self._ouvertures: set[str] = set()         # joueurs qui ouvrent un booster en ce moment
        self._reglages: dict[str, object] = {}     # chemin -> valeur modifiée par l'administrateur
        self._historique_reglages: list[Modification] = []
        # Tient lieu de la table `administrateur` de Supabase : l'app y recopie le secret ADMIN_JOUEUR_ID.
        self.administrateur: str | None = None
        self._etapes: dict[str, str] = {}          # joueur_id -> étape du parcours d'arrivée
        self._demandes: list[dict] = []            # demandes de compte
        self._offerts: list[dict] = []             # boosters offerts : id, joueur_id, offert_le

    def joueur_par_spotify(self, spotify_id: str, nom: str | None) -> str:
        joueur = self._joueurs.setdefault(spotify_id, {"id": str(uuid.uuid4())})
        joueur["nom"] = nom
        self._etapes.setdefault(joueur["id"], parcours.COMPTE_VALIDE)  # un nouveau joueur commence le parcours
        return joueur["id"]

    def joueur_existant(self, spotify_id: str) -> str | None:
        """Joueur déjà lié à ce compte Spotify, sans en créer."""
        joueur = self._joueurs.get(spotify_id)
        return joueur["id"] if joueur else None

    def etape_parcours(self, joueur_id: str) -> str:
        """Étape du parcours d'arrivée. Un identifiant sans fiche (tests) compte comme un joueur inscrit
        avant le parcours, comme ceux que la migration place à la fin."""
        return self._etapes.get(joueur_id, parcours.TERMINE)

    def fixer_etape_parcours(self, joueur_id: str, etape: str) -> None:
        if etape not in parcours.ETAPES_JOUEUR:
            raise parcours.EtapeInconnue(f"Étape impossible pour un joueur : {etape!r}.")
        self._etapes[joueur_id] = etape

    def creer_demande(self, empreinte: str, email: str, moment: datetime) -> Demande:
        """Nouvelle demande « en attente ». Une adresse déjà en attente ou validée (pas encore utilisée)
        retrouve sa demande, qui passe sur ce jeton."""
        for d in self._demandes:
            if d["email"] == email and d["statut"] != parcours.REFUSEE and d["joueur_id"] is None:
                d["empreinte"] = empreinte
                return self._demande(d)
        ligne = {"id": len(self._demandes) + 1, "empreinte": empreinte, "email": email,
                 "statut": parcours.EN_ATTENTE, "joueur_id": None, "cree_le": moment, "traitee_le": None}
        self._demandes.append(ligne)
        return self._demande(ligne)

    @staticmethod
    def _demande(ligne: dict, avec_email: bool = False) -> Demande:
        return Demande(ligne["id"], ligne["statut"], ligne["cree_le"],
                       ligne["email"] if avec_email else None, ligne["joueur_id"])

    def demande_par_empreinte(self, empreinte: str) -> Demande | None:
        """Demande du visiteur, sans son adresse (elle n'est montrée qu'à l'administrateur)."""
        ligne = next((d for d in self._demandes if d["empreinte"] == empreinte), None)
        return self._demande(ligne) if ligne else None

    def demandes_en_attente(self) -> list[Demande]:
        """Demandes à traiter, avec leur adresse, de la plus ancienne à la plus récente."""
        return [self._demande(d, avec_email=True) for d in self._demandes if d["statut"] == parcours.EN_ATTENTE]

    def traiter_demande(self, admin: str, demande_id: int, statut: str, moment: datetime) -> None:
        """Valide ou refuse une demande en attente ; un refus efface l'adresse.
        Lève AccesRefuse si `admin` n'est pas l'administrateur."""
        if self.administrateur is None or admin != self.administrateur:
            raise AccesRefuse("Ce joueur n'est pas l'administrateur des réglages.")
        for d in self._demandes:
            if d["id"] == demande_id and d["statut"] == parcours.EN_ATTENTE:
                d.update(statut=statut, traitee_le=moment)
                if statut == parcours.REFUSEE:
                    d["email"] = None

    def lier_demande(self, demande_id: int, joueur_id: str) -> None:
        """Le compte joueur est créé : la demande lui est rattachée et l'adresse est effacée."""
        for d in self._demandes:
            if d["id"] == demande_id:
                d.update(joueur_id=joueur_id, email=None)

    def nom_joueur(self, joueur_id: str) -> str | None:
        return next((j["nom"] for j in self._joueurs.values() if j["id"] == joueur_id), None)

    def creer_session(self, empreinte: str, joueur_id: str, expire_le: datetime, maintenant: datetime) -> None:
        """Crée la session et efface au passage les sessions expirées du joueur."""
        for cle, (joueur, fin) in list(self._sessions.items()):
            if joueur == joueur_id and fin < maintenant:
                del self._sessions[cle]
        self._sessions[empreinte] = (joueur_id, expire_le)

    def joueur_de_session(self, empreinte: str, maintenant: datetime) -> str | None:
        session = self._sessions.get(empreinte)
        return session[0] if session and session[1] > maintenant else None

    def supprimer_session(self, empreinte: str) -> None:
        self._sessions.pop(empreinte, None)

    def dernier_booster(self, joueur_id: str, type_booster: str) -> datetime | None:
        dates = [b["ouvert_le"] for b in self._boosters if b["joueur_id"] == joueur_id and b["type"] == type_booster]
        return max(dates, default=None)

    def type_du_booster(self, joueur_id: str, cle: str) -> str | None:
        """Type du booster de ce joueur enregistré avec cette clé, ou None s'il n'y en a pas."""
        return next((b["type"] for b in self._boosters if b["joueur_id"] == joueur_id and b["cle"] == cle), None)

    def offrir_booster_a_tous(self, admin: str, moment: datetime) -> int:
        """Un booster offert à chaque joueur inscrit. Lève AccesRefuse si `admin` n'est pas l'administrateur.
        Rend le nombre de joueurs servis."""
        if self.administrateur is None or admin != self.administrateur:
            raise AccesRefuse("Ce joueur n'est pas l'administrateur des réglages.")
        for joueur in self._joueurs.values():
            self._offerts.append({"id": len(self._offerts) + 1, "joueur_id": joueur["id"], "offert_le": moment})
        return len(self._joueurs)

    def boosters_offerts(self, joueur_id: str) -> list[int]:
        """Identifiants des boosters offerts à ce joueur et pas encore ouverts, du plus ancien au plus récent."""
        ouverts = {b["cle"] for b in self._boosters if b["joueur_id"] == joueur_id}
        return [o["id"] for o in self._offerts if o["joueur_id"] == joueur_id and f"{PREFIXE_OFFERT}{o['id']}" not in ouverts]

    def offres(self, limite: int) -> list[Offre]:
        ouverts = {int(b["cle"][len(PREFIXE_OFFERT):]) for b in self._boosters
                   if (b["cle"] or "").startswith(PREFIXE_OFFERT)}
        return _offres(self._offerts, ouverts, limite)

    def enregistrer_booster(
        self, joueur_id: str, type_booster: str, carte_ids: list[str], moment: datetime, cle: str | None = None
    ) -> int:
        booster_id = len(self._boosters) + 1
        self._boosters.append({"id": booster_id, "joueur_id": joueur_id, "type": type_booster, "cartes": carte_ids,
                               "ouvert_le": moment, "cle": cle})
        return booster_id

    def ouvrir_booster(
        self, joueur_id: str, type_booster: str, cle: str, carte_ids: list[str], max_exemplaires: int,
        valeurs_doublon: dict[str, int], bonus: int, moment: datetime, gains_xp: list[GainXP] = (),
        xp_reservee: list[XPReservee] = (),
    ) -> Ouverture | None:
        """Enregistre le booster, ajoute ses cartes et crédite ses Vinyles, en une seule opération.

        Dans la même opération : +1 au compteur de tirages de chaque carte, « premier tirage » des
        cartes que personne n'avait tirées, et gains d'XP `gains_xp` (une clé déjà donnée est ignorée).
        L'XP encore mise de côté d'un booster précédent est d'abord créditée ; celle des cartes de ce
        booster (`xp_reservee`) est mise de côté, sauf les clés déjà données ou déjà de côté.
        Doublon : carte déjà possédée au moment de son ajout (une carte sortie deux fois dans le
        même booster compte donc une fois en double). Rend None si ce booster (`cle`) est déjà
        enregistré : rien ne change. Lève BoosterEnCours si le joueur ouvre déjà un booster.
        """
        with self._verrou:
            if joueur_id in self._ouvertures:
                raise BoosterEnCours("Un booster est déjà en cours d'ouverture.")
            self._ouvertures.add(joueur_id)
        try:
            if any(b["joueur_id"] == joueur_id and b["cle"] == cle for b in self._boosters):
                return None
            booster_id = self.enregistrer_booster(joueur_id, type_booster, carte_ids, moment, cle)
            for ancien in {r.booster_id for j, r in self._xp_reservee if j == joueur_id}:
                self.crediter_xp_reservee(joueur_id, ancien, None, moment)
            mouvements = []
            for position, carte_id in enumerate(carte_ids):
                deja = (joueur_id, carte_id) in self._collection
                self.ajouter_carte(joueur_id, carte_id, max_exemplaires, moment)
                if deja and valeurs_doublon.get(carte_id, 0) > 0:
                    mouvements.append(MouvementVinyles(
                        "doublon", cle_doublon(booster_id, position), valeurs_doublon[carte_id], booster_id, carte_id, moment
                    ))
            if bonus > 0:
                mouvements.append(MouvementVinyles("bonus_booster", cle_bonus(booster_id), bonus, booster_id, None, moment))
            self.mouvementer_vinyles(joueur_id, mouvements, moment)
            self.compter_tirages(carte_ids)
            self.marquer_premier_tirage(carte_ids, joueur_id, moment)
            self.gagner_xp(joueur_id, list(gains_xp), moment)
            return Ouverture(booster_id, mouvements, self._reserver_xp(joueur_id, booster_id, xp_reservee))
        finally:
            with self._verrou:
                self._ouvertures.discard(joueur_id)

    def derniers_boosters(self, joueur_id: str, limite: int) -> list[list[str]]:
        """Cartes des `limite` derniers boosters du joueur, tous types, du plus récent au plus ancien."""
        # reversed : à date égale, le dernier enregistré passe en premier (le tri garde cet ordre).
        siens = [b for b in reversed(self._boosters) if b["joueur_id"] == joueur_id]
        siens.sort(key=lambda b: b["ouvert_le"], reverse=True)
        return [b["cartes"] for b in siens[:limite]]

    def ajouter_carte(self, joueur_id: str, carte_id: str, max_exemplaires: int, moment: datetime) -> None:
        cle = (joueur_id, carte_id)
        self._collection[cle] = min(self._collection.get(cle, 0) + 1, max_exemplaires)
        self._obtenu_le.setdefault(cle, moment)

    def collection(self, joueur_id: str) -> dict[str, int]:
        return {carte: n for (joueur, carte), n in self._collection.items() if joueur == joueur_id}

    def obtentions(self, joueur_id: str) -> dict[str, datetime]:
        """Date de première obtention de chaque carte du joueur."""
        return {carte: moment for (joueur, carte), moment in self._obtenu_le.items() if joueur == joueur_id}

    def collection_et_obtentions(self, joueur_id: str) -> tuple[dict[str, int], dict[str, datetime]]:
        """`collection` et `obtentions` en une seule lecture."""
        return self.collection(joueur_id), self.obtentions(joueur_id)

    def enregistrer_ecoutes(self, joueur_id: str, ecoutes: list[EcouteHistorique]) -> int:
        """Ajoute les écoutes absentes de l'historique du joueur. Rend le nombre d'écoutes ajoutées."""
        ajoutees = 0
        for ecoute in ecoutes:
            cle = (joueur_id, ecoute.morceau_id, ecoute.fin)
            if cle not in self._ecoutes:
                self._ecoutes[cle] = ecoute
                ajoutees += 1
        return ajoutees

    def historique(self, joueur_id: str) -> list[EcouteHistorique]:
        return sorted((e for (joueur, _, _), e in self._ecoutes.items() if joueur == joueur_id), key=lambda e: e.debut)

    def enregistrer_jeton_spotify(self, joueur_id: str, jeton: str) -> None:
        ligne = self._jetons_spotify.setdefault(joueur_id, {"dernier_import_le": None})
        ligne["jeton"], ligne["maj_le"] = jeton, datetime.now(timezone.utc)

    def jeton_spotify(self, joueur_id: str) -> tuple[str, datetime | None] | None:
        """(jeton de renouvellement, date du dernier import), ou None si aucun compte Spotify n'est gardé."""
        ligne = self._jetons_spotify.get(joueur_id)
        return (ligne["jeton"], ligne["dernier_import_le"]) if ligne else None

    def noter_import_spotify(self, joueur_id: str, moment: datetime) -> None:
        if joueur_id in self._jetons_spotify:
            self._jetons_spotify[joueur_id]["dernier_import_le"] = moment

    def supprimer_jeton_spotify(self, joueur_id: str) -> None:
        self._jetons_spotify.pop(joueur_id, None)

    def pseudo_joueur(self, joueur_id: str) -> str | None:
        return self._pseudos.get(joueur_id)

    def pseudo_pris(self, pseudo: str, sauf: str | None = None) -> bool:
        """Vrai si un autre joueur que `sauf` a déjà ce pseudo (majuscules ignorées)."""
        return any(cle_pseudo(p) == cle_pseudo(pseudo) and j != sauf for j, p in self._pseudos.items())

    def definir_pseudo(self, joueur_id: str, pseudo: str) -> None:
        if self.pseudo_pris(pseudo, sauf=joueur_id):
            raise PseudoPris(f"« {pseudo} » est déjà pris.")
        self._pseudos[joueur_id] = pseudo

    def xp_joueur(self, joueur_id: str) -> int:
        return self._xp.get(joueur_id, 0)

    def fiche_joueur(self, joueur_id: str) -> tuple[str | None, int, int]:
        """(pseudo, XP totale, solde de Vinyles) en une seule lecture."""
        return self.pseudo_joueur(joueur_id), self.xp_joueur(joueur_id), self.vinyles_joueur(joueur_id)

    def gagner_xp(self, joueur_id: str, gains: list[GainXP], moment: datetime) -> int:
        """Enregistre les gains dont la clé est nouvelle pour ce joueur, en une fois. Rend l'XP totale."""
        deja = {g["gain"].cle for g in self._gains_xp if g["joueur_id"] == joueur_id}
        ajout = 0
        for gain in gains:
            if gain.cle not in deja and gain.montant:
                deja.add(gain.cle)
                self._gains_xp.append({"joueur_id": joueur_id, "gain": gain, "gagne_le": moment})
                ajout += gain.montant
        self._xp[joueur_id] = max(0, self.xp_joueur(joueur_id) + ajout)
        return self._xp[joueur_id]

    def journal_xp(self, joueur_id: str) -> list[tuple[GainXP, datetime]]:
        """Gains d'XP du joueur, du plus ancien au plus récent."""
        return [(g["gain"], g["gagne_le"]) for g in self._gains_xp if g["joueur_id"] == joueur_id]

    def _reserver_xp(self, joueur_id: str, booster_id: int, reservees: list[XPReservee]) -> list[XPReservee]:
        deja = {g["gain"].cle for g in self._gains_xp if g["joueur_id"] == joueur_id}
        deja |= {r.gain.cle for j, r in self._xp_reservee if j == joueur_id}
        gardees = []
        for r in reservees:
            if r.gain.montant > 0 and r.gain.cle not in deja:
                deja.add(r.gain.cle)
                gardees.append(replace(r, booster_id=booster_id))
        self._xp_reservee += [(joueur_id, r) for r in gardees]
        return gardees

    def xp_reservee(self, joueur_id: str) -> list[XPReservee]:
        """XP des cartes de booster pas encore retournées, mise de côté à l'ouverture."""
        return [r for j, r in self._xp_reservee if j == joueur_id]

    def crediter_xp_reservee(
        self, joueur_id: str, booster_id: int, positions: list[int] | None, moment: datetime
    ) -> int:
        """Donne l'XP mise de côté pour ces cartes du booster (toutes si `positions` vaut None), en une fois :
        elle quitte la réserve et entre dans le journal. Rejouer ne donne rien de plus. Rend l'XP totale."""
        def prise(j: str, r: XPReservee) -> bool:
            return j == joueur_id and r.booster_id == booster_id and (positions is None or r.position in positions)

        gains = [r.gain for j, r in self._xp_reservee if prise(j, r)]
        self._xp_reservee = [(j, r) for j, r in self._xp_reservee if not prise(j, r)]
        return self.gagner_xp(joueur_id, gains, moment)

    def vinyles_joueur(self, joueur_id: str) -> int:
        return self._vinyles.get(joueur_id, 0)

    def mouvementer_vinyles(self, joueur_id: str, mouvements: list[MouvementVinyles], moment: datetime) -> int:
        """Enregistre les mouvements dont la clé est nouvelle pour ce joueur, tous ou aucun. Rend le solde.

        Lève SoldeInsuffisant (et n'enregistre rien) si le solde devenait négatif.
        """
        deja = {m.cle for j, m in self._mouvements if j == joueur_id}
        nouveaux = []
        for mouvement in mouvements:
            if mouvement.cle not in deja and mouvement.montant:
                deja.add(mouvement.cle)
                nouveaux.append(replace(mouvement, moment=moment))
        solde = self.vinyles_joueur(joueur_id) + sum(m.montant for m in nouveaux)
        if solde < 0:
            raise SoldeInsuffisant("Pas assez de Vinyles.")
        self._mouvements += [(joueur_id, m) for m in nouveaux]
        self._vinyles[joueur_id] = solde
        return solde

    def mouvements_vinyles(self, joueur_id: str) -> list[MouvementVinyles]:
        """Mouvements de Vinyles du joueur, du plus ancien au plus récent."""
        return [m for j, m in self._mouvements if j == joueur_id]

    def reglages_modifies(self) -> dict:
        """Valeurs modifiées par l'administrateur : chemin -> valeur."""
        return copy.deepcopy(self._reglages)

    def modifier_reglages(self, auteur: str, modifications: list[Modification], moment: datetime) -> None:
        """Applique les modifications et les ajoute à l'historique, toutes ou aucune.
        Lève AccesRefuse si `auteur` n'est pas l'administrateur."""
        if self.administrateur is None or auteur != self.administrateur:
            raise AccesRefuse("Ce joueur n'est pas l'administrateur des réglages.")
        for m in modifications:
            if m.retour_au_defaut:
                self._reglages.pop(m.chemin, None)
            else:
                self._reglages[m.chemin] = copy.deepcopy(m.nouvelle)
            self._historique_reglages.append(replace(m, auteur=auteur, moment=moment))

    def historique_reglages(self, limite: int) -> list[Modification]:
        """Dernières modifications des réglages, de la plus récente à la plus ancienne."""
        return list(reversed(self._historique_reglages))[:limite]

    def enregistrer_lot(self, entites: list[Entite], joueur_id: str, moment: datetime) -> int:
        """Crée les éléments absents du catalogue ; ceux déjà présents ne changent pas. Rend le nombre créé."""
        crees = 0
        for entite in entites:
            if entite.carte_id not in self._catalogue:
                self._catalogue[entite.carte_id] = replace(entite, cree_par=joueur_id, cree_le=moment)
                crees += 1
        return crees

    def entites_catalogue(self) -> list[Entite]:
        return list(self._catalogue.values())

    def marquer_premier_tirage(self, carte_ids: list[str], joueur_id: str, moment: datetime) -> list[str]:
        """Note le premier joueur à tirer chaque carte ; une carte déjà tirée ne change plus. Rend les cartes marquées."""
        marquees = []
        for carte_id in dict.fromkeys(carte_ids):
            entite = self._catalogue.get(carte_id)
            if entite is not None and entite.premier_tirage_le is None:
                self._catalogue[carte_id] = replace(entite, premier_tirage_par=joueur_id, premier_tirage_le=moment)
                marquees.append(carte_id)
        return marquees

    def compter_tirages(self, carte_ids: list[str]) -> None:
        """+1 au compteur de chaque carte tirée (+2 si elle sort deux fois dans le même booster)."""
        for carte_id in carte_ids:
            entite = self._catalogue.get(carte_id)
            if entite is not None:
                self._catalogue[carte_id] = replace(entite, tirages=entite.tirages + 1)

    def verifier(self) -> EtatBase:
        par_categorie = {table: 0 for table in TABLE_DE.values()}
        for entite in self._catalogue.values():
            par_categorie[TABLE_DE[entite.categorie]] += 1
        return EtatBase(
            "memoire",
            "Base de données non configurée : données en mémoire, perdues au redémarrage",
            "Ajoutez la section [supabase] dans les secrets (voir docs/SETUP.md, section 7).",
            lignes={
                "joueurs": len(self._joueurs),
                "collection": len(self._collection),
                "boosters": len(self._boosters),
                "sessions": len(self._sessions),
                **par_categorie,
                "ecoutes": len(self._ecoutes),
                "jetons_spotify": len(self._jetons_spotify),
                "gains_xp": len(self._gains_xp),
                "xp_reservee": len(self._xp_reservee),
                "mouvements_vinyles": len(self._mouvements),
                "reglages_modifies": len(self._reglages),
                "historique_reglages": len(self._historique_reglages),
                "demandes_compte": len(self._demandes),
            },
        )


class DepotSupabase:
    def __init__(self, client, horloge=time.monotonic):
        self.db = client
        # Caches de lecture (le dépôt est partagé par tous les visiteurs de l'app) : sans eux, chaque clic
        # relirait tout le catalogue et tout l'historique d'écoute du joueur.
        self._horloge = horloge
        self._verrou_cache = threading.Lock()
        self._cache_catalogue: tuple[float, list[Entite]] | None = None
        self._cache_historique: dict[str, tuple[float, list[EcouteHistorique]]] = {}

    def _frais(self, entree) -> bool:
        return entree is not None and self._horloge() - entree[0] < DUREE_CACHE_S

    def _oublier_catalogue(self) -> None:
        with self._verrou_cache:
            self._cache_catalogue = None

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

    def joueur_existant(self, spotify_id: str) -> str | None:
        """Joueur déjà lié à ce compte Spotify, sans en créer."""
        reponse = self.db.table("joueurs").select("id").eq("spotify_id", spotify_id).limit(1).execute()
        return reponse.data[0]["id"] if reponse.data else None

    def etape_parcours(self, joueur_id: str) -> str:
        reponse = self.db.table("joueurs").select("etape_parcours").eq("id", joueur_id).limit(1).execute()
        return reponse.data[0]["etape_parcours"] if reponse.data else parcours.TERMINE

    def fixer_etape_parcours(self, joueur_id: str, etape: str) -> None:
        if etape not in parcours.ETAPES_JOUEUR:
            raise parcours.EtapeInconnue(f"Étape impossible pour un joueur : {etape!r}.")
        self.db.table("joueurs").update({"etape_parcours": etape}).eq("id", joueur_id).execute()

    def creer_demande(self, empreinte: str, email: str, moment: datetime) -> Demande:
        """Nouvelle demande « en attente ». Une adresse déjà en attente ou validée (pas encore utilisée)
        retrouve sa demande, qui passe sur ce jeton (index demandes_compte_email)."""
        existante = (
            self.db.table("demandes_compte").select("id").eq("email", email).neq("statut", parcours.REFUSEE)
            .is_("joueur_id", "null").limit(1).execute()
        )
        if existante.data:
            requete = self.db.table("demandes_compte").update({"empreinte": empreinte}).eq("id", existante.data[0]["id"])
        else:
            requete = self.db.table("demandes_compte").insert(
                {"empreinte": empreinte, "email": email, "cree_le": moment.isoformat()}
            )
        return _demande(requete.execute().data[0])

    def demande_par_empreinte(self, empreinte: str) -> Demande | None:
        """Demande du visiteur, sans son adresse (elle n'est montrée qu'à l'administrateur)."""
        reponse = (
            self.db.table("demandes_compte").select("id, statut, cree_le, joueur_id")
            .eq("empreinte", empreinte).limit(1).execute()
        )
        return _demande(reponse.data[0]) if reponse.data else None

    def demandes_en_attente(self) -> list[Demande]:
        """Demandes à traiter, avec leur adresse, de la plus ancienne à la plus récente."""
        reponse = (
            self.db.table("demandes_compte").select("id, statut, cree_le, joueur_id, email")
            .eq("statut", parcours.EN_ATTENTE).order("id").execute()
        )
        return [_demande(ligne, avec_email=True) for ligne in reponse.data or []]

    def traiter_demande(self, admin: str, demande_id: int, statut: str, moment: datetime) -> None:
        """Fonction SQL `traiter_demande_compte` : refuse tout autre joueur que celui de la table
        `administrateur` (traduit en AccesRefuse) ; un refus efface l'adresse."""
        try:
            self.db.rpc(
                "traiter_demande_compte",
                {"p_admin": admin, "p_demande": demande_id, "p_statut": statut, "p_moment": moment.isoformat()},
            ).execute()
        except Exception as erreur:  # noqa: BLE001 — seul le refus de l'administrateur est traduit
            if "administrateur des réglages" in str(erreur):
                raise AccesRefuse("Ce joueur n'est pas l'administrateur enregistré dans la base.") from erreur
            raise

    def lier_demande(self, demande_id: int, joueur_id: str) -> None:
        """Le compte joueur est créé : la demande lui est rattachée et l'adresse est effacée."""
        self.db.table("demandes_compte").update({"joueur_id": joueur_id, "email": None}).eq("id", demande_id).execute()

    def creer_session(self, empreinte: str, joueur_id: str, expire_le: datetime, maintenant: datetime) -> None:
        """Crée la session et efface au passage les sessions expirées du joueur (index sessions_joueur)."""
        self.db.table("sessions").delete().eq("joueur_id", joueur_id).lt("expire_le", maintenant.isoformat()).execute()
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

    def type_du_booster(self, joueur_id: str, cle: str) -> str | None:
        """Type du booster de ce joueur enregistré avec cette clé, ou None s'il n'y en a pas."""
        reponse = self.db.table("boosters").select("type").eq("joueur_id", joueur_id).eq("cle", cle).limit(1).execute()
        return reponse.data[0]["type"] if reponse.data else None

    def offrir_booster_a_tous(self, admin: str, moment: datetime) -> int:
        """Fonction SQL `offrir_booster_a_tous` : refuse tout autre joueur que celui de la table
        `administrateur` (traduit en AccesRefuse). Rend le nombre de joueurs servis."""
        try:
            reponse = self.db.rpc("offrir_booster_a_tous", {"p_admin": admin, "p_moment": moment.isoformat()}).execute()
        except Exception as erreur:  # noqa: BLE001 — seul le refus de l'administrateur est traduit
            if "administrateur des réglages" in str(erreur):
                raise AccesRefuse("Ce joueur n'est pas l'administrateur enregistré dans la base.") from erreur
            raise
        return int(reponse.data or 0)

    def _cles_offertes_ouvertes(self, joueur_id: str | None = None) -> set[int]:
        requete = self.db.table("boosters").select("cle").like("cle", f"{PREFIXE_OFFERT}%")
        if joueur_id is not None:
            requete = requete.eq("joueur_id", joueur_id)
        return {int(ligne["cle"][len(PREFIXE_OFFERT):]) for ligne in requete.execute().data or []}

    def boosters_offerts(self, joueur_id: str) -> list[int]:
        """Identifiants des boosters offerts à ce joueur et pas encore ouverts, du plus ancien au plus récent."""
        reponse = self.db.table("boosters_offerts").select("id").eq("joueur_id", joueur_id).order("id").execute()
        ouverts = self._cles_offertes_ouvertes(joueur_id)
        return [ligne["id"] for ligne in reponse.data or [] if ligne["id"] not in ouverts]

    def offres(self, limite: int) -> list[Offre]:
        reponse = self.db.table("boosters_offerts").select("id, offert_le").order("id", desc=True).execute()
        lignes = [{"id": l["id"], "offert_le": datetime.fromisoformat(l["offert_le"])} for l in reponse.data or []]
        return _offres(lignes, self._cles_offertes_ouvertes(), limite)

    def enregistrer_booster(
        self, joueur_id: str, type_booster: str, carte_ids: list[str], moment: datetime, cle: str | None = None
    ) -> int:
        ligne = {"joueur_id": joueur_id, "type": type_booster, "cartes": carte_ids, "ouvert_le": moment.isoformat()}
        if cle is not None:  # colonne ajoutée par la migration des Vinyles
            ligne["cle"] = cle
        reponse = self.db.table("boosters").insert(ligne).execute()
        return reponse.data[0]["id"]

    def ouvrir_booster(
        self, joueur_id: str, type_booster: str, cle: str, carte_ids: list[str], max_exemplaires: int,
        valeurs_doublon: dict[str, int], bonus: int, moment: datetime, gains_xp: list[GainXP] = (),
        xp_reservee: list[XPReservee] = (),
    ) -> Ouverture | None:
        """Fonction SQL `ouvrir_booster` : booster, cartes, Vinyles, compteurs de tirages, premier tirage,
        XP du booster et XP des cartes mise de côté (`xp_reservee`, après avoir crédité celle d'un booster
        précédent) en une seule transaction, la ligne du joueur verrouillée sans attente. Rend None si ce
        booster (`cle`) est déjà enregistré ; lève BoosterEnCours si le joueur ouvre déjà un booster
        (erreur 55P03 de la base)."""
        try:
            reponse = self.db.rpc("ouvrir_booster", {
                "p_joueur": joueur_id, "p_type": type_booster, "p_cle": cle, "p_cartes": carte_ids,
                "p_max": max_exemplaires, "p_valeurs": valeurs_doublon, "p_bonus": bonus, "p_moment": moment.isoformat(),
                "p_gains_xp": [{"source": g.source, "cle": g.cle, "montant": g.montant} for g in gains_xp if g.montant],
                "p_xp_reservee": [
                    {"position": r.position, "source": r.gain.source, "cle": r.gain.cle, "montant": r.gain.montant}
                    for r in xp_reservee if r.gain.montant > 0
                ],
            }).execute()
        except Exception as erreur:  # noqa: BLE001 — seul le verrou déjà pris est traduit
            if "55P03" in str(erreur) or "could not obtain lock" in str(erreur):
                raise BoosterEnCours("Un booster est déjà en cours d'ouverture.") from erreur
            raise
        if not reponse.data:
            return None
        self._oublier_catalogue()  # compteurs de tirages et premier tirage ont changé
        booster_id = reponse.data["booster_id"]
        return Ouverture(
            booster_id,
            [
                MouvementVinyles(m["source"], m["cle"], m["montant"], booster_id, m.get("carte_id"), moment)
                for m in reponse.data["mouvements"]
            ],
            [_xp_reservee(ligne, booster_id) for ligne in reponse.data.get("xp_reservee") or []],
        )

    def derniers_boosters(self, joueur_id: str, limite: int) -> list[list[str]]:
        """Cartes des `limite` derniers boosters du joueur, tous types, du plus récent au plus ancien."""
        reponse = (
            self.db.table("boosters").select("cartes")
            .eq("joueur_id", joueur_id).order("ouvert_le", desc=True).limit(limite).execute()
        )
        return [ligne["cartes"] for ligne in reponse.data or []]

    def ajouter_carte(self, joueur_id: str, carte_id: str, max_exemplaires: int, moment: datetime) -> None:
        self.db.rpc(
            "ajouter_carte",
            {"p_joueur": joueur_id, "p_carte": carte_id, "p_max": max_exemplaires, "p_moment": moment.isoformat()},
        ).execute()

    def collection(self, joueur_id: str) -> dict[str, int]:
        lignes = self._tout_lire("collection", "carte_id, exemplaires", ("carte_id",), joueur_id=joueur_id)
        return {ligne["carte_id"]: ligne["exemplaires"] for ligne in lignes}

    def obtentions(self, joueur_id: str) -> dict[str, datetime]:
        lignes = self._tout_lire("collection", "carte_id, premiere_obtention", ("carte_id",), joueur_id=joueur_id)
        return {ligne["carte_id"]: datetime.fromisoformat(ligne["premiere_obtention"]) for ligne in lignes}

    def collection_et_obtentions(self, joueur_id: str) -> tuple[dict[str, int], dict[str, datetime]]:
        """`collection` et `obtentions` en une seule lecture de la table."""
        lignes = self._tout_lire(
            "collection", "carte_id, exemplaires, premiere_obtention", ("carte_id",), joueur_id=joueur_id
        )
        return (
            {ligne["carte_id"]: ligne["exemplaires"] for ligne in lignes},
            {ligne["carte_id"]: datetime.fromisoformat(ligne["premiere_obtention"]) for ligne in lignes},
        )

    def enregistrer_ecoutes(self, joueur_id: str, ecoutes: list[EcouteHistorique]) -> int:
        """Ajoute les écoutes absentes de l'historique (clé : joueur, morceau, fin). Rend le nombre ajouté."""
        if not ecoutes:
            return 0
        lignes = [
            {
                "joueur_id": joueur_id, "morceau_id": e.morceau_id, "debut": e.debut.isoformat(),
                "fin": e.fin.isoformat(), "duree_ecoutee_s": e.duree_ecoutee_s, "duree_estimee": e.duree_estimee,
                "source": e.source, "confiance": e.confiance,
            }
            for e in ecoutes
        ]
        reponse = self.db.table("ecoutes").upsert(
            lignes, on_conflict="joueur_id,morceau_id,fin", ignore_duplicates=True
        ).execute()
        with self._verrou_cache:
            self._cache_historique.pop(joueur_id, None)
        return len(reponse.data or [])

    def historique(self, joueur_id: str) -> list[EcouteHistorique]:
        """Historique d'écoute du joueur, gardé en mémoire DUREE_CACHE_S secondes (vidé à chaque import)."""
        with self._verrou_cache:
            entree = self._cache_historique.get(joueur_id)
        if self._frais(entree):
            return list(entree[1])
        ecoutes = self._lire_historique(joueur_id)
        with self._verrou_cache:
            # Les entrées périmées des autres joueurs sont oubliées au passage.
            self._cache_historique = {j: e for j, e in self._cache_historique.items() if self._frais(e)}
            self._cache_historique[joueur_id] = (self._horloge(), ecoutes)
        return list(ecoutes)

    def _lire_historique(self, joueur_id: str) -> list[EcouteHistorique]:
        lignes = self._tout_lire(
            "ecoutes", "morceau_id, debut, duree_ecoutee_s, source, confiance, duree_estimee",
            ("debut", "morceau_id"), joueur_id=joueur_id,
        )
        return [
            EcouteHistorique(
                l["morceau_id"], datetime.fromisoformat(l["debut"]), l["duree_ecoutee_s"], l["source"],
                l["confiance"], l["duree_estimee"],
            )
            for l in lignes
        ]

    def enregistrer_jeton_spotify(self, joueur_id: str, jeton: str) -> None:
        self.db.table("jetons_spotify").upsert(
            {"joueur_id": joueur_id, "jeton_renouvellement": jeton, "maj_le": datetime.now(timezone.utc).isoformat()},
            on_conflict="joueur_id",
        ).execute()

    def jeton_spotify(self, joueur_id: str) -> tuple[str, datetime | None] | None:
        reponse = (
            self.db.table("jetons_spotify").select("jeton_renouvellement, dernier_import_le")
            .eq("joueur_id", joueur_id).limit(1).execute()
        )
        if not reponse.data:
            return None
        ligne = reponse.data[0]
        dernier = ligne["dernier_import_le"]
        return ligne["jeton_renouvellement"], datetime.fromisoformat(dernier) if dernier else None

    def noter_import_spotify(self, joueur_id: str, moment: datetime) -> None:
        self.db.table("jetons_spotify").update({"dernier_import_le": moment.isoformat()}).eq("joueur_id", joueur_id).execute()

    def supprimer_jeton_spotify(self, joueur_id: str) -> None:
        self.db.table("jetons_spotify").delete().eq("joueur_id", joueur_id).execute()

    def pseudo_joueur(self, joueur_id: str) -> str | None:
        reponse = self.db.table("joueurs").select("pseudo").eq("id", joueur_id).limit(1).execute()
        return reponse.data[0]["pseudo"] if reponse.data else None

    def pseudo_pris(self, pseudo: str, sauf: str | None = None) -> bool:
        """Vrai si un autre joueur que `sauf` a déjà ce pseudo (colonne `pseudo_cle` : en minuscules)."""
        requete = self.db.table("joueurs").select("id").eq("pseudo_cle", cle_pseudo(pseudo))
        if sauf:
            requete = requete.neq("id", sauf)
        return bool(requete.limit(1).execute().data)

    def definir_pseudo(self, joueur_id: str, pseudo: str) -> None:
        try:
            self.db.table("joueurs").update({"pseudo": pseudo}).eq("id", joueur_id).execute()
        except Exception as erreur:  # noqa: BLE001 — seule la violation d'unicité est traduite
            if "23505" in str(erreur) or "duplicate key" in str(erreur):
                raise PseudoPris(f"« {pseudo} » est déjà pris.") from erreur
            raise

    def xp_joueur(self, joueur_id: str) -> int:
        reponse = self.db.table("joueurs").select("xp").eq("id", joueur_id).limit(1).execute()
        return reponse.data[0]["xp"] if reponse.data else 0

    def fiche_joueur(self, joueur_id: str) -> tuple[str | None, int, int]:
        """(pseudo, XP totale, solde de Vinyles) en une seule requête sur la ligne du joueur."""
        reponse = self.db.table("joueurs").select("pseudo, xp, vinyles").eq("id", joueur_id).limit(1).execute()
        if not reponse.data:
            return None, 0, 0
        ligne = reponse.data[0]
        return ligne["pseudo"], ligne["xp"], ligne["vinyles"]

    def gagner_xp(self, joueur_id: str, gains: list[GainXP], moment: datetime) -> int:
        """Fonction SQL `gagner_xp` : journal et XP totale changent ensemble, en une transaction ;
        une clé déjà présente est ignorée. Rend l'XP totale."""
        lignes = [{"source": g.source, "cle": g.cle, "montant": g.montant} for g in gains if g.montant]
        if not lignes:
            return self.xp_joueur(joueur_id)
        reponse = self.db.rpc(
            "gagner_xp", {"p_joueur": joueur_id, "p_gains": lignes, "p_moment": moment.isoformat()}
        ).execute()
        return int(reponse.data or 0)

    def journal_xp(self, joueur_id: str) -> list[tuple[GainXP, datetime]]:
        lignes = self._tout_lire("gains_xp", "source, cle, montant, gagne_le", ("id",), joueur_id=joueur_id)
        return [(GainXP(l["source"], l["cle"], l["montant"]), datetime.fromisoformat(l["gagne_le"])) for l in lignes]

    def xp_reservee(self, joueur_id: str) -> list[XPReservee]:
        """XP des cartes de booster pas encore retournées, mise de côté à l'ouverture."""
        lignes = self._tout_lire(
            "xp_reservee", "booster_id, position, source, cle, montant", ("booster_id", "position", "cle"),
            joueur_id=joueur_id,
        )
        return [_xp_reservee(ligne, ligne["booster_id"]) for ligne in lignes]

    def crediter_xp_reservee(
        self, joueur_id: str, booster_id: int, positions: list[int] | None, moment: datetime
    ) -> int:
        """Fonction SQL `crediter_xp_reservee` : l'XP mise de côté pour ces cartes (toutes si `positions`
        vaut None) quitte la réserve et entre dans le journal, en une transaction. Rend l'XP totale."""
        reponse = self.db.rpc("crediter_xp_reservee", {
            "p_joueur": joueur_id, "p_booster": booster_id, "p_positions": positions, "p_moment": moment.isoformat(),
        }).execute()
        return int(reponse.data or 0)

    def vinyles_joueur(self, joueur_id: str) -> int:
        reponse = self.db.table("joueurs").select("vinyles").eq("id", joueur_id).limit(1).execute()
        return reponse.data[0]["vinyles"] if reponse.data else 0

    def mouvementer_vinyles(self, joueur_id: str, mouvements: list[MouvementVinyles], moment: datetime) -> int:
        """Fonction SQL `mouvementer_vinyles` : journal et solde changent ensemble ; une clé déjà présente
        est ignorée. Lève SoldeInsuffisant si le solde devenait négatif (rien n'est enregistré). Rend le solde."""
        lignes = [
            {"source": m.source, "cle": m.cle, "montant": m.montant, "booster_id": m.booster_id, "carte_id": m.carte_id}
            for m in mouvements if m.montant
        ]
        if not lignes:
            return self.vinyles_joueur(joueur_id)
        try:
            reponse = self.db.rpc(
                "mouvementer_vinyles", {"p_joueur": joueur_id, "p_mouvements": lignes, "p_moment": moment.isoformat()}
            ).execute()
        except Exception as erreur:  # noqa: BLE001 — seul le solde négatif est traduit
            if "joueurs_vinyles_positif" in str(erreur):
                raise SoldeInsuffisant("Pas assez de Vinyles.") from erreur
            raise
        return int(reponse.data or 0)

    def mouvements_vinyles(self, joueur_id: str) -> list[MouvementVinyles]:
        lignes = self._tout_lire(
            "mouvements_vinyles", "source, cle, montant, booster_id, carte_id, cree_le", ("id",), joueur_id=joueur_id
        )
        return [
            MouvementVinyles(l["source"], l["cle"], l["montant"], l["booster_id"], l["carte_id"],
                             datetime.fromisoformat(l["cree_le"]))
            for l in lignes
        ]

    def reglages_modifies(self) -> dict:
        lignes = self._tout_lire("reglages_modifies", "chemin, valeur", ("chemin",))
        return {ligne["chemin"]: ligne["valeur"] for ligne in lignes}

    def modifier_reglages(self, auteur: str, modifications: list[Modification], moment: datetime) -> None:
        """Fonction SQL `modifier_reglages` : valeurs et historique changent ensemble, en une transaction.
        Elle refuse tout joueur autre que celui de la table `administrateur` (traduit en AccesRefuse)."""
        if not modifications:
            return
        lignes = [
            {"chemin": m.chemin, "ancienne": m.ancienne, "nouvelle": m.nouvelle, "retour_au_defaut": m.retour_au_defaut}
            for m in modifications
        ]
        try:
            self.db.rpc(
                "modifier_reglages", {"p_auteur": auteur, "p_modifs": lignes, "p_moment": moment.isoformat()}
            ).execute()
        except Exception as erreur:  # noqa: BLE001 — seul le refus de l'administrateur est traduit
            if "administrateur des réglages" in str(erreur):
                raise AccesRefuse("Ce joueur n'est pas l'administrateur enregistré dans la base.") from erreur
            raise

    def historique_reglages(self, limite: int) -> list[Modification]:
        """Dernières modifications des réglages, de la plus récente à la plus ancienne."""
        reponse = (
            self.db.table("historique_reglages")
            .select("chemin, ancienne_valeur, nouvelle_valeur, retour_au_defaut, auteur, modifie_le")
            .order("id", desc=True).limit(limite).execute()
        )
        return [
            Modification(l["chemin"], l["ancienne_valeur"], l["nouvelle_valeur"], l["retour_au_defaut"],
                         l["auteur"], datetime.fromisoformat(l["modifie_le"]))
            for l in reponse.data or []
        ]

    def enregistrer_lot(self, entites: list[Entite], joueur_id: str, moment: datetime) -> int:
        """Crée les éléments absents du catalogue ; ceux déjà présents ne changent pas. Rend le nombre créé.

        « on conflict do nothing » : si deux joueurs importent le même élément en même temps,
        le premier arrivé reste le créateur. Un import interrompu se complète au suivant.
        """
        self._oublier_catalogue()
        trace = {"cree_par": joueur_id, "cree_le": moment.isoformat()}
        par_categorie = {c: [e for e in entites if e.categorie == c] for c in TABLE_DE}

        def inserer(table: str, lignes: list[dict], cle: str) -> int:
            if not lignes:
                return 0
            reponse = self.db.table(table).upsert(lignes, on_conflict=cle, ignore_duplicates=True).execute()
            return len(reponse.data or [])  # seules les lignes vraiment créées sont rendues

        crees = inserer("artistes", [
            {"id": e.id, "nom": e.nom, "rarete": e.rarete, **trace} for e in par_categorie["artiste"]
        ], "id")
        crees += inserer("albums", [
            {"id": e.id, "nom": e.nom, "rarete": e.rarete, **trace} for e in par_categorie["album"]
        ], "id")
        inserer("album_artistes", [
            {"album_id": e.id, "artiste_id": a, "position": i}
            for e in par_categorie["album"] for i, a in enumerate(e.artistes)
        ], "album_id,artiste_id")
        crees += inserer("morceaux", [
            {"id": e.id, "nom": e.nom, "rarete": e.rarete, "album_id": e.album_id,
             "duree_ms": e.duree_ms, "isrc": e.isrc, **trace}
            for e in par_categorie["morceau"]
        ], "id")
        inserer("morceau_artistes", [
            {"morceau_id": e.id, "artiste_id": a, "position": i}
            for e in par_categorie["morceau"] for i, a in enumerate(e.artistes)
        ], "morceau_id,artiste_id")
        return crees

    def _tout_lire(self, table: str, colonnes: str, ordre: tuple[str, ...], **egal) -> list[dict]:
        """Lit une table entière (ou ses lignes où colonne = valeur), page par page :
        Supabase plafonne le nombre de lignes rendues par requête."""
        lignes, debut = [], 0
        while True:
            requete = self.db.table(table).select(colonnes)
            for colonne, valeur in egal.items():
                requete = requete.eq(colonne, valeur)
            for colonne in ordre:
                requete = requete.order(colonne)
            page = requete.range(debut, debut + TAILLE_PAGE - 1).execute().data or []
            lignes += page
            if len(page) < TAILLE_PAGE:
                return lignes
            debut += TAILLE_PAGE

    def entites_catalogue(self) -> list[Entite]:
        """Tout le catalogue, gardé en mémoire DUREE_CACHE_S secondes (vidé dès que l'app y écrit)."""
        with self._verrou_cache:
            entree = self._cache_catalogue
        if self._frais(entree):
            return list(entree[1])
        entites = self._lire_catalogue()
        with self._verrou_cache:
            self._cache_catalogue = (self._horloge(), entites)
        return list(entites)

    def _lire_catalogue(self) -> list[Entite]:
        trace = "cree_par, cree_le, premier_tirage_par, premier_tirage_le, tirages"
        liens = {}
        for table, cle in (("album_artistes", "album_id"), ("morceau_artistes", "morceau_id")):
            for ligne in self._tout_lire(table, f"{cle}, artiste_id, position", (cle, "position")):
                liens.setdefault((table, ligne[cle]), []).append(ligne["artiste_id"])

        def date(valeur: str | None) -> datetime | None:
            return datetime.fromisoformat(valeur) if valeur else None

        def entite(categorie: str, ligne: dict, **autres) -> Entite:
            return Entite(
                categorie, ligne["id"], ligne["nom"], ligne["rarete"],
                cree_par=ligne["cree_par"], cree_le=date(ligne["cree_le"]),
                premier_tirage_par=ligne["premier_tirage_par"], premier_tirage_le=date(ligne["premier_tirage_le"]),
                tirages=ligne["tirages"], **autres,
            )

        entites = [entite("artiste", l) for l in self._tout_lire("artistes", f"id, nom, rarete, {trace}", ("id",))]
        entites += [
            entite("album", l, artistes=tuple(liens.get(("album_artistes", l["id"]), ())))
            for l in self._tout_lire("albums", f"id, nom, rarete, {trace}", ("id",))
        ]
        entites += [
            entite(
                "morceau", l, artistes=tuple(liens.get(("morceau_artistes", l["id"]), ())),
                album_id=l["album_id"], duree_ms=l["duree_ms"], isrc=l["isrc"],
            )
            for l in self._tout_lire("morceaux", f"id, nom, rarete, album_id, duree_ms, isrc, {trace}", ("id",))
        ]
        return entites

    def marquer_premier_tirage(self, carte_ids: list[str], joueur_id: str, moment: datetime) -> list[str]:
        """Note le premier joueur à tirer chaque carte ; une carte déjà tirée ne change plus. Rend les cartes marquées."""
        cartes = [c for c in dict.fromkeys(carte_ids) if decouper_id_carte(c)[0] in TABLE_DE]
        if not cartes:
            return []
        reponse = self.db.rpc(
            "marquer_premier_tirage", {"p_cartes": cartes, "p_joueur": joueur_id, "p_moment": moment.isoformat()}
        ).execute()
        self._oublier_catalogue()
        return [ligne["carte_id"] for ligne in reponse.data or []]

    def compter_tirages(self, carte_ids: list[str]) -> None:
        """+1 au compteur de chaque carte tirée, par une fonction SQL : l'incrément est fait par la base,
        donc juste même si deux joueurs ouvrent un booster au même moment."""
        cartes = [c for c in carte_ids if decouper_id_carte(c)[0] in TABLE_DE]
        if cartes:
            self.db.rpc("compter_tirages", {"p_cartes": cartes}).execute()
            self._oublier_catalogue()

    def verifier(self) -> EtatBase:
        """Interroge chaque table (comptage seul, aucune donnée lue) et mesure le temps de réponse.

        Comptage estimé : exact sur les petites tables, tiré des statistiques de la base sur les grandes
        (évite de parcourir toute la table chaque minute)."""
        debut = time.perf_counter()
        lignes = {}
        try:
            for table in TABLES:
                lignes[table] = self.db.table(table).select("*", count="estimated", head=True).execute().count
        except Exception as erreur:  # noqa: BLE001 — toute erreur est affichée telle quelle à l'équipe
            return EtatBase("erreur", "Connexion à la base impossible", expliquer_erreur(erreur), lignes=lignes)
        latence = round((time.perf_counter() - debut) * 1000 / len(TABLES))
        return EtatBase("ok", "Base de données connectée (Supabase)", latence_ms=latence, lignes=lignes)


def _demande(ligne: dict, avec_email: bool = False) -> Demande:
    return Demande(ligne["id"], ligne["statut"], datetime.fromisoformat(ligne["cree_le"]),
                   ligne.get("email") if avec_email else None, ligne.get("joueur_id"))


def _xp_reservee(ligne: dict, booster_id: int) -> XPReservee:
    return XPReservee(ligne["position"], GainXP(ligne["source"], ligne["cle"], ligne["montant"]), booster_id)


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
