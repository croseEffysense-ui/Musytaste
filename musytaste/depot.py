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
from datetime import date, datetime, timezone

from musytaste import journal, parcours, suppression
from musytaste.admin import AccesRefuse, Modification
from musytaste.booster_ecoute import PREFIXE as PREFIXE_ECOUTE, BoosterEcoute, EtatEcoute
from musytaste.catalogue import Entite, decouper_id_carte
from musytaste.ecoutes import EcouteHistorique
from musytaste.progression import GainXP, XPReservee
from musytaste.pseudo import PseudoPris, cle as cle_pseudo
from musytaste.suppression import Bilan, CarteRetiree, CompteAdministrateur, ConfirmationIncorrecte, JoueurInconnu
from musytaste.vinyles import MouvementVinyles, Ouverture, SoldeInsuffisant, cle_bonus, cle_doublon

TABLES = ("joueurs", "collection", "boosters", "sessions", "artistes", "albums", "morceaux", "ecoutes",
          "jetons_spotify", "gains_xp", "xp_reservee", "mouvements_vinyles", "reglages_modifies",
          "historique_reglages", "boosters_offerts", "boosters_ecoute")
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


@dataclass(frozen=True)
class FicheJoueur:
    """Une ligne du tableau des joueurs de l'onglet Administrateur."""

    id: str
    pseudo: str | None
    nom: str | None          # nom affiché par Spotify
    xp: int
    cartes: int              # cartes différentes de sa collection
    inscrit_le: datetime | None
    cartes_creees: int = 0   # artistes, albums et morceaux qu'il a fait entrer dans le catalogue
    boosters_ouverts: int = 0  # tous types : horaires, offerts, de test
    derniere_connexion: datetime | None = None  # dernière ouverture de l'app ou connexion Spotify


class BoosterEnCours(Exception):
    """Le joueur ouvre déjà un booster : un seul à la fois."""


class ImportConcurrent(Exception):
    """Un autre import du même joueur est passé entre la lecture et l'enregistrement : rien n'a été enregistré,
    le calcul est à refaire (`jeu.importer_ecoutes` le refait)."""


# Refus des fonctions SQL de suppression et de don (repérés par leur message) → exceptions de la logique de jeu.
ERREURS_SQL = (
    ("Musytaste : session invalide", AccesRefuse, "Session invalide : seul le joueur connecté peut supprimer son compte."),
    ("administrateur des réglages", AccesRefuse, "Ce joueur n'est pas l'administrateur enregistré dans la base."),
    ("Musytaste : compte administrateur", CompteAdministrateur, "Le compte administrateur ne peut pas être supprimé."),
    ("Musytaste : confirmation incorrecte", ConfirmationIncorrecte, "Le texte tapé ne correspond pas au pseudo."),
    ("Musytaste : joueur inconnu", JoueurInconnu, "Ce joueur n'existe pas ou a déjà été supprimé."),
    ("55P03", BoosterEnCours, "Un booster est en cours d'ouverture : réessayez dans un instant."),
    ("could not obtain lock", BoosterEnCours, "Un booster est en cours d'ouverture : réessayez dans un instant."),
)


def _erreur_traduite(erreur: Exception) -> Exception | None:
    texte = str(erreur)
    return next((classe(message) for marque, classe, message in ERREURS_SQL if marque in texte), None)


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
        self._import_auto: dict[str, bool] = {}    # joueur_id -> import automatique (absent : activé)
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
        self._niveaux_annonces: dict[str, int] = {}  # joueur_id -> dernier niveau annoncé (absent : None)
        # joueur_id -> récapitulatif d'absence : vu_jusqu_au, puis la réservation en cours (jeton, borne, pris_le)
        self._recaps: dict[str, dict] = {}
        self._offerts: list[dict] = []             # boosters offerts : id, joueur_id, offert_le
        self._comptes_supprimes: list[datetime] = []  # rappels pour l'administrateur : dates seulement
        self._retirees: set[str] = set()           # cartes retirées du catalogue par une suppression de compte
        self._etats_ecoute: dict[str, EtatEcoute] = {}  # joueur_id -> minutes vers le prochain booster d'écoute
        self._boosters_ecoute: list[tuple[str, BoosterEcoute]] = []  # (joueur, booster d'écoute gagné)

    def joueur_par_spotify(self, spotify_id: str, nom: str | None) -> str:
        joueur = self._joueurs.setdefault(spotify_id, {"id": str(uuid.uuid4()), "cree_le": datetime.now(timezone.utc)})
        joueur["nom"] = nom
        self._etapes.setdefault(joueur["id"], parcours.COMPTE_VALIDE)  # un nouveau joueur commence le parcours
        self._niveaux_annonces.setdefault(joueur["id"], 1)  # comme la valeur par défaut de la colonne en base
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

    def offrir_booster(self, admin: str, joueur_id: str, moment: datetime) -> int:
        """Un booster offert à ce seul joueur. Lève AccesRefuse si `admin` n'est pas l'administrateur,
        JoueurInconnu si le joueur n'existe pas. Rend l'identifiant du don."""
        if self.administrateur is None or admin != self.administrateur:
            raise AccesRefuse("Ce joueur n'est pas l'administrateur des réglages.")
        if not any(j["id"] == joueur_id for j in self._joueurs.values()):
            raise JoueurInconnu("Ce joueur n'existe pas ou a été supprimé.")
        self._offerts.append({"id": len(self._offerts) + 1, "joueur_id": joueur_id, "offert_le": moment})
        return len(self._offerts)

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
        xp_reservee: list[XPReservee] = (), taps: list[int] = (),
    ) -> Ouverture | None:
        """Enregistre le booster, ajoute ses cartes et crédite ses Vinyles, en une seule opération.

        Dans la même opération : +1 au compteur de tirages de chaque carte, « premier tirage » des
        cartes que personne n'avait tirées, et gains d'XP `gains_xp` (une clé déjà donnée est ignorée).
        L'XP encore mise de côté d'un booster précédent est d'abord créditée ; celle des cartes de ce
        booster (`xp_reservee`) est mise de côté, sauf les clés déjà données ou déjà de côté.
        Doublon : carte déjà possédée au moment de son ajout (une carte sortie deux fois dans le
        même booster compte donc une fois en double). Rend None si ce booster (`cle`) est déjà
        enregistré : rien ne change. Lève BoosterEnCours si le joueur ouvre déjà un booster.
        `taps` : nombre de taps pour retourner chaque carte, gardé avec le booster (musytaste.resistance).
        """
        with self._verrou:
            if joueur_id in self._ouvertures:
                raise BoosterEnCours("Un booster est déjà en cours d'ouverture.")
            self._ouvertures.add(joueur_id)
        try:
            if retirees := [c for c in carte_ids if c in self._retirees]:
                raise CarteRetiree(f"Carte retirée du catalogue : {retirees[0]}.")
            if any(b["joueur_id"] == joueur_id and b["cle"] == cle for b in self._boosters):
                return None
            booster_id = self.enregistrer_booster(joueur_id, type_booster, carte_ids, moment, cle)
            self._boosters[-1]["taps"] = list(taps)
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
            premiers = self.marquer_premier_tirage(carte_ids, joueur_id, moment)
            self.gagner_xp(joueur_id, list(gains_xp), moment)
            return Ouverture(booster_id, mouvements, self._reserver_xp(joueur_id, booster_id, xp_reservee), premiers,
                             list(taps))
        finally:
            with self._verrou:
                self._ouvertures.discard(joueur_id)

    def taps_du_booster(self, joueur_id: str, booster_id: int) -> list[int]:
        """Taps enregistrés pour retourner chaque carte de ce booster du joueur ; [] s'il n'en a pas
        (booster ouvert avant les cartes qui résistent : 1 tap par carte)."""
        for b in self._boosters:
            if b["id"] == booster_id and b["joueur_id"] == joueur_id:
                return list(b.get("taps") or [])
        return []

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

    def enregistrer_ecoutes(self, joueur_id: str, ecoutes: list[EcouteHistorique], moment: datetime | None = None) -> int:
        """Ajoute les écoutes absentes de l'historique du joueur, importées à `moment` (maintenant par défaut).
        Rend le nombre d'écoutes ajoutées."""
        moment = moment or datetime.now(timezone.utc)
        ajoutees = 0
        for ecoute in ecoutes:
            cle = (joueur_id, ecoute.morceau_id, ecoute.fin)
            if cle not in self._ecoutes:
                self._ecoutes[cle] = replace(ecoute, importee_le=moment)
                ajoutees += 1
        return ajoutees

    def historique(self, joueur_id: str) -> list[EcouteHistorique]:
        return sorted((e for (joueur, _, _), e in self._ecoutes.items() if joueur == joueur_id), key=lambda e: e.debut)

    def etat_ecoute(self, joueur_id: str) -> EtatEcoute:
        """Minutes acquises vers le prochain booster d'écoute (en secondes), début de la tranche, version."""
        return self._etats_ecoute.get(joueur_id, EtatEcoute())

    def boosters_ecoute(self, joueur_id: str) -> list[BoosterEcoute]:
        """Boosters d'écoute gagnés par le joueur, du plus ancien au plus récent, `ouvert` rempli."""
        ouverts = {b["cle"] for b in self._boosters if b["joueur_id"] == joueur_id}
        return [replace(b, ouvert=b.cle in ouverts) for j, b in self._boosters_ecoute if j == joueur_id]

    def enregistrer_ecoutes_et_boosters(
        self, joueur_id: str, ecoutes: list[EcouteHistorique], moment: datetime, avant: EtatEcoute,
        apres: EtatEcoute, gagnes: list[BoosterEcoute],
    ) -> int:
        """En une seule opération : écoutes nouvelles, minutes vers le prochain booster d'écoute et boosters
        gagnés. Lève ImportConcurrent (rien n'est enregistré) si un autre import est passé depuis la lecture
        de `avant` ou si une de ces écoutes est déjà dans l'historique. Rend le nombre d'écoutes ajoutées."""
        with self._verrou:
            if self.etat_ecoute(joueur_id).version != avant.version or any(
                (joueur_id, e.morceau_id, e.fin) in self._ecoutes for e in ecoutes
            ):
                raise ImportConcurrent("Un autre import vient de passer.")
            ajoutees = self.enregistrer_ecoutes(joueur_id, ecoutes, moment)
            self._etats_ecoute[joueur_id] = replace(apres, version=avant.version + 1)
            self._boosters_ecoute += [(joueur_id, replace(b, gagne_le=moment)) for b in gagnes]
            return ajoutees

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

    def import_auto(self, joueur_id: str) -> bool:
        """Choix du joueur : ses écoutes sont-elles importées automatiquement ? Activé par défaut."""
        return self._import_auto.get(joueur_id, True)

    def fixer_import_auto(self, joueur_id: str, actif: bool) -> None:
        self._import_auto[joueur_id] = bool(actif)

    def joueurs_lies(self) -> list[str]:
        """Joueurs dont l'accès Spotify est gardé (pour l'import planifié)."""
        return list(self._jetons_spotify)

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

    def niveau_annonce(self, joueur_id: str) -> int | None:
        """Dernier niveau annoncé par la fenêtre « Gain de niveau » (`montee_niveau`). Un identifiant sans
        fiche (tests) compte comme un joueur d'avant la fenêtre : None."""
        return self._niveaux_annonces.get(joueur_id)

    def noter_niveau_annonce(self, joueur_id: str, niveau: int) -> None:
        self._niveaux_annonces[joueur_id] = niveau

    def prendre_recapitulatif(
        self, joueur_id: str, jeton: str, borne: datetime, maintenant: datetime, bail_s: int,
    ) -> datetime | None:
        """Réserve le récapitulatif d'absence pour cet onglet (`jeton`) et rend le début de sa période, ou None :
        premier passage (le repère est posé à `borne`, rien n'est montré), ou récapitulatif tenu par un autre
        onglet depuis moins de `bail_s` secondes. Même règle que la fonction SQL `prendre_recapitulatif`."""
        with self._verrou:
            ligne = self._recaps.setdefault(joueur_id, {"vu": None, "jeton": None, "borne": None, "pris_le": None})
            if ligne["vu"] is None:
                ligne.update(vu=borne, jeton=None, borne=None, pris_le=None)
                return None
            tenu = (ligne["jeton"] is not None and ligne["jeton"] != jeton
                    and (maintenant - ligne["pris_le"]).total_seconds() < bail_s)
            if tenu:
                return None
            ligne.update(jeton=jeton, borne=max(borne, ligne["vu"]), pris_le=maintenant)
            return ligne["vu"]

    def clore_recapitulatif(self, joueur_id: str, jeton: str) -> bool:
        """Le récapitulatif réservé par `jeton` a été vu : le repère passe à sa borne. Faux si la réservation
        n'est plus à cet onglet (un autre l'a reprise après expiration)."""
        with self._verrou:
            ligne = self._recaps.get(joueur_id)
            if ligne is None or ligne["jeton"] != jeton:
                return False
            ligne.update(vu=max(ligne["vu"], ligne["borne"]), jeton=None, borne=None, pris_le=None)
            return True

    def avancer_recapitulatif(self, joueur_id: str, moment: datetime) -> None:
        """Import fait pendant la visite, déjà annoncé : le repère avance jusqu'à `moment`, sauf si un
        récapitulatif est réservé (il garde sa période ; rien ne se perd)."""
        with self._verrou:
            ligne = self._recaps.get(joueur_id)
            if ligne is not None and ligne["vu"] is not None and ligne["jeton"] is None:
                ligne["vu"] = max(ligne["vu"], moment)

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
                self._retirees.discard(entite.carte_id)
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

    def noter_connexion(self, joueur_id: str, moment: datetime) -> None:
        """Le joueur vient d'ouvrir l'app (ou de relier Spotify) : sa dernière connexion, pour l'administrateur."""
        for joueur in self._joueurs.values():
            if joueur["id"] == joueur_id:
                joueur["derniere_connexion"] = moment

    def liste_joueurs(self) -> list[FicheJoueur]:
        """Tous les joueurs inscrits, du plus ancien au plus récent."""
        fiches = [
            FicheJoueur(
                j["id"], self._pseudos.get(j["id"]), j["nom"], self.xp_joueur(j["id"]), len(self.collection(j["id"])),
                j.get("cree_le"),
                cartes_creees=sum(e.cree_par == j["id"] for e in self._catalogue.values()),
                boosters_ouverts=sum(b["joueur_id"] == j["id"] for b in self._boosters),
                derniere_connexion=j.get("derniere_connexion"),
            )
            for j in self._joueurs.values()
        ]
        return sorted(fiches, key=lambda f: f.inscrit_le or datetime.min.replace(tzinfo=timezone.utc))

    def _exiger_admin(self, joueur_id: str | None) -> None:
        """Comme la table `administrateur` de Supabase : refuse tout autre joueur."""
        if self.administrateur is None or joueur_id != self.administrateur:
            raise AccesRefuse("Ce joueur n'est pas l'administrateur.")

    def _creations(self, filtres: "journal.Filtres") -> list["journal.Creation"]:
        noms = {j["id"]: self._pseudos.get(j["id"]) or j.get("nom") for j in self._joueurs.values()}
        return journal.creations(list(self._catalogue.values()), filtres, noms)

    def journal_cartes_creees(self, admin: str, filtres: "journal.Filtres", limite: int,
                              decalage: int) -> list["journal.Creation"]:
        """Cartes créées retenues par les filtres, plus récentes d'abord : `limite` lignes après `decalage`.
        Réservé à l'administrateur."""
        self._exiger_admin(admin)
        return self._creations(filtres)[decalage:decalage + limite]

    def totaux_creations(self, admin: str, filtres: "journal.Filtres") -> list["journal.Total"]:
        """Cartes créées par joueur, pour les mêmes filtres que le journal. Réservé à l'administrateur."""
        self._exiger_admin(admin)
        return journal.totaux_par_joueur(self._creations(filtres))

    def rappels_suppression(self) -> list[datetime]:
        """Dates des comptes supprimés que l'administrateur doit encore retirer chez Spotify (sans identité)."""
        return sorted(self._comptes_supprimes)

    def effacer_rappels_suppression(self, admin: str) -> None:
        """L'administrateur a retiré les comptes chez Spotify. Lève AccesRefuse pour tout autre joueur."""
        if self.administrateur is None or admin != self.administrateur:
            raise AccesRefuse("Ce joueur n'est pas l'administrateur des réglages.")
        self._comptes_supprimes.clear()

    def supprimer_compte(self, joueur_id: str, empreinte_session: str, confirmation: str, moment: datetime) -> Bilan:
        """Le joueur supprime son propre compte : sa session (empreinte du cookie) doit être valide et à lui,
        et `confirmation` son pseudo. Lève AccesRefuse, ConfirmationIncorrecte, CompteAdministrateur ou
        BoosterEnCours ; dans ces cas, rien ne change."""
        session = self._sessions.get(empreinte_session)
        if session is None or session[0] != joueur_id or session[1] <= moment:
            raise AccesRefuse("Session invalide : seul le joueur connecté peut supprimer son compte.")
        return self._supprimer(joueur_id, confirmation, moment)

    def supprimer_joueur_par_admin(self, admin: str, joueur_id: str, confirmation: str, moment: datetime) -> Bilan:
        """L'administrateur supprime un joueur (`confirmation` : son pseudo). Lève AccesRefuse pour tout
        autre joueur, CompteAdministrateur pour lui-même, JoueurInconnu si le joueur n'existe plus."""
        if self.administrateur is None or admin != self.administrateur:
            raise AccesRefuse("Ce joueur n'est pas l'administrateur des réglages.")
        return self._supprimer(joueur_id, confirmation, moment)

    _HORS_ETAT = ("_verrou", "_ouvertures", "erreur")  # ni copiés ni restaurés par une suppression annulée

    def _supprimer(self, joueur_id: str, confirmation: str, moment: datetime) -> Bilan:
        """Toute la suppression, ou rien : l'état est copié avant et remis tel quel en cas d'erreur
        (comme la transaction de la fonction SQL). Les autres ouvertures de booster attendent la fin."""
        with self._verrou:
            spotify_id = next((s for s, j in self._joueurs.items() if j["id"] == joueur_id), None)
            if spotify_id is None:
                raise JoueurInconnu("Ce joueur n'existe pas ou a déjà été supprimé.")
            if self.administrateur is not None and joueur_id == self.administrateur:
                raise CompteAdministrateur("Le compte administrateur ne peut pas être supprimé.")
            if not suppression.confirmation_valide(confirmation, self._pseudos.get(joueur_id)):
                raise ConfirmationIncorrecte("Le texte tapé ne correspond pas au pseudo.")
            if joueur_id in self._ouvertures:
                raise BoosterEnCours("Un booster est en cours d'ouverture : réessayez dans un instant.")
            sauvegarde = copy.deepcopy({k: v for k, v in vars(self).items() if k not in self._HORS_ETAT})
            try:
                self._effacer_donnees_personnelles(joueur_id, spotify_id)
                bilan = self._retirer_cartes(joueur_id)
                self._comptes_supprimes.append(moment)
                return bilan
            except BaseException:
                vars(self).update(sauvegarde)
                raise

    def _effacer_donnees_personnelles(self, joueur_id: str, spotify_id: str) -> None:
        del self._joueurs[spotify_id]
        for table in (self._collection, self._obtenu_le):
            for cle in [c for c in table if c[0] == joueur_id]:
                del table[cle]
        for cle in [c for c in self._ecoutes if c[0] == joueur_id]:
            del self._ecoutes[cle]
        for cle in [c for c, (j, _) in self._sessions.items() if j == joueur_id]:
            del self._sessions[cle]
        for table in (self._jetons_spotify, self._import_auto, self._pseudos, self._xp, self._vinyles, self._etapes,
                      self._niveaux_annonces, self._recaps, self._etats_ecoute):
            table.pop(joueur_id, None)
        self._boosters = [b for b in self._boosters if b["joueur_id"] != joueur_id]
        self._offerts = [o for o in self._offerts if o["joueur_id"] != joueur_id]
        self._boosters_ecoute = [(j, b) for j, b in self._boosters_ecoute if j != joueur_id]
        self._gains_xp = [g for g in self._gains_xp if g["joueur_id"] != joueur_id]
        self._xp_reservee = [(j, r) for j, r in self._xp_reservee if j != joueur_id]
        self._mouvements = [(j, m) for j, m in self._mouvements if j != joueur_id]
        # Comme « on delete set null » en base : l'historique des réglages reste, sans son auteur.
        self._historique_reglages = [
            replace(m, auteur=None) if m.auteur == joueur_id else m for m in self._historique_reglages
        ]

    def _retirer_cartes(self, joueur_id: str) -> Bilan:
        """Cartes du joueur que plus personne n'utilise : retirées ; « créé par » et « premier tirage »
        du joueur : vidés partout. Appelée après l'effacement de ses données (seules celles des autres restent)."""
        retirees = suppression.cartes_a_retirer(
            joueur_id, self._catalogue.values(),
            {carte for _, carte in self._collection}, {morceau for _, morceau, _ in self._ecoutes},
        )
        crees = suppression.crees_par(joueur_id, self._catalogue.values())
        for carte_id in retirees:
            del self._catalogue[carte_id]
        self._retirees |= retirees
        for carte_id, e in self._catalogue.items():
            if joueur_id in (e.cree_par, e.premier_tirage_par):
                self._catalogue[carte_id] = replace(
                    e, cree_par=None if e.cree_par == joueur_id else e.cree_par,
                    premier_tirage_par=None if e.premier_tirage_par == joueur_id else e.premier_tirage_par,
                )
        return Bilan(len(retirees), len(crees) - len(retirees))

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
                "comptes_supprimes": len(self._comptes_supprimes),
                "boosters_ecoute": len(self._boosters_ecoute),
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

    def offrir_booster(self, admin: str, joueur_id: str, moment: datetime) -> int:
        """Fonction SQL `offrir_booster` : refuse tout autre joueur que celui de la table `administrateur`
        (AccesRefuse) et un joueur inexistant (JoueurInconnu). Rend l'identifiant du don."""
        try:
            reponse = self.db.rpc(
                "offrir_booster", {"p_admin": admin, "p_joueur": joueur_id, "p_moment": moment.isoformat()}
            ).execute()
        except Exception as erreur:  # noqa: BLE001 — seuls les refus prévus sont traduits
            if traduite := _erreur_traduite(erreur):
                raise traduite from erreur
            raise
        return int(reponse.data)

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
        xp_reservee: list[XPReservee] = (), taps: list[int] = (),
    ) -> Ouverture | None:
        """Fonction SQL `ouvrir_booster` : booster, cartes, Vinyles, compteurs de tirages, premier tirage,
        XP du booster et XP des cartes mise de côté (`xp_reservee`, après avoir crédité celle d'un booster
        précédent) en une seule transaction, la ligne du joueur verrouillée sans attente. Rend None si ce
        booster (`cle`) est déjà enregistré ; lève BoosterEnCours si le joueur ouvre déjà un booster
        (erreur 55P03 de la base). `taps` est enregistré avec le booster ; la base rend ce qu'elle a gardé."""
        try:
            reponse = self.db.rpc("ouvrir_booster", {
                "p_joueur": joueur_id, "p_type": type_booster, "p_cle": cle, "p_cartes": carte_ids,
                "p_max": max_exemplaires, "p_valeurs": valeurs_doublon, "p_bonus": bonus, "p_moment": moment.isoformat(),
                "p_gains_xp": [{"source": g.source, "cle": g.cle, "montant": g.montant} for g in gains_xp if g.montant],
                "p_xp_reservee": [
                    {"position": r.position, "source": r.gain.source, "cle": r.gain.cle, "montant": r.gain.montant}
                    for r in xp_reservee if r.gain.montant > 0
                ],
                "p_taps": list(taps),
            }).execute()
        except Exception as erreur:  # noqa: BLE001 — seuls le verrou déjà pris et la carte retirée sont traduits
            if "55P03" in str(erreur) or "could not obtain lock" in str(erreur):
                raise BoosterEnCours("Un booster est déjà en cours d'ouverture.") from erreur
            if "Musytaste : carte retirée" in str(erreur):
                self._oublier_catalogue()
                raise CarteRetiree("Une carte de ce booster vient d'être retirée du catalogue.") from erreur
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
            list(reponse.data.get("premiers_tirages") or []),
            list(reponse.data.get("taps") or []),
        )

    def taps_du_booster(self, joueur_id: str, booster_id: int) -> list[int]:
        """Taps enregistrés pour retourner chaque carte de ce booster du joueur ; [] s'il n'en a pas
        (booster ouvert avant les cartes qui résistent : 1 tap par carte)."""
        reponse = (
            self.db.table("boosters").select("taps").eq("id", booster_id).eq("joueur_id", joueur_id).limit(1).execute()
        )
        return list((reponse.data or [{}])[0].get("taps") or [])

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

    def enregistrer_ecoutes(self, joueur_id: str, ecoutes: list[EcouteHistorique], moment: datetime | None = None) -> int:
        """Ajoute les écoutes absentes de l'historique (clé : joueur, morceau, fin), importées à `moment`
        (colonne `importee_le` ; heure de la base par défaut). Rend le nombre ajouté."""
        if not ecoutes:
            return 0
        lignes = [
            {
                "joueur_id": joueur_id, "morceau_id": e.morceau_id, "debut": e.debut.isoformat(),
                "fin": e.fin.isoformat(), "duree_ecoutee_s": e.duree_ecoutee_s, "duree_estimee": e.duree_estimee,
                "source": e.source, "confiance": e.confiance,
                **({"importee_le": moment.isoformat()} if moment else {}),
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
            "ecoutes", "morceau_id, debut, duree_ecoutee_s, source, confiance, duree_estimee, importee_le",
            ("debut", "morceau_id"), joueur_id=joueur_id,
        )
        return [
            EcouteHistorique(
                l["morceau_id"], datetime.fromisoformat(l["debut"]), l["duree_ecoutee_s"], l["source"],
                l["confiance"], l["duree_estimee"],
                datetime.fromisoformat(l["importee_le"]) if l.get("importee_le") else None,
            )
            for l in lignes
        ]

    def etat_ecoute(self, joueur_id: str) -> EtatEcoute:
        """Colonnes `joueurs.ecoute_*` (migration 20261227090000_booster_ecoute.sql)."""
        reponse = (self.db.table("joueurs").select("ecoute_secondes, ecoute_tranche_debut, ecoute_version")
                   .eq("id", joueur_id).limit(1).execute())
        if not reponse.data:
            return EtatEcoute()
        ligne = reponse.data[0]
        debut = ligne.get("ecoute_tranche_debut")
        return EtatEcoute(ligne.get("ecoute_secondes") or 0, datetime.fromisoformat(debut) if debut else None,
                          ligne.get("ecoute_version") or 0)

    def boosters_ecoute(self, joueur_id: str) -> list[BoosterEcoute]:
        """Table `boosters_ecoute` ; un booster est ouvert quand sa clé « ecoute:<numero> » est dans `boosters`."""
        lignes = (self.db.table("boosters_ecoute").select("numero, debut, fin, jour, gagne_le")
                  .eq("joueur_id", joueur_id).order("numero").execute().data or [])
        ouverts = {l["cle"] for l in (self.db.table("boosters").select("cle").eq("joueur_id", joueur_id)
                                      .like("cle", f"{PREFIXE_ECOUTE}%").execute().data or [])}
        return [
            BoosterEcoute(
                l["numero"], datetime.fromisoformat(l["debut"]), datetime.fromisoformat(l["fin"]),
                date.fromisoformat(l["jour"]), datetime.fromisoformat(l["gagne_le"]) if l.get("gagne_le") else None,
                ouvert=f"{PREFIXE_ECOUTE}{l['numero']}" in ouverts,
            )
            for l in lignes
        ]

    def enregistrer_ecoutes_et_boosters(
        self, joueur_id: str, ecoutes: list[EcouteHistorique], moment: datetime, avant: EtatEcoute,
        apres: EtatEcoute, gagnes: list[BoosterEcoute],
    ) -> int:
        """Fonction SQL `enregistrer_ecoutes_et_boosters` : écoutes, minutes et boosters d'écoute gagnés en une
        transaction, la ligne du joueur verrouillée. Lève ImportConcurrent si la version a changé ou si une
        écoute était déjà là (rien n'est enregistré). Rend le nombre d'écoutes ajoutées."""
        try:
            reponse = self.db.rpc("enregistrer_ecoutes_et_boosters", {
                "p_joueur": joueur_id,
                "p_ecoutes": [
                    {"morceau_id": e.morceau_id, "debut": e.debut.isoformat(), "fin": e.fin.isoformat(),
                     "duree_ecoutee_s": e.duree_ecoutee_s, "duree_estimee": e.duree_estimee, "source": e.source,
                     "confiance": e.confiance}
                    for e in ecoutes
                ],
                "p_moment": moment.isoformat(), "p_version": avant.version, "p_secondes": apres.secondes,
                "p_tranche_debut": apres.tranche_debut.isoformat() if apres.tranche_debut else None,
                "p_boosters": [
                    {"numero": b.numero, "debut": b.debut.isoformat(), "fin": b.fin.isoformat(), "jour": b.jour.isoformat()}
                    for b in gagnes
                ],
            }).execute()
        except Exception as erreur:  # noqa: BLE001 — seul le conflit d'import est traduit
            if "Musytaste : import concurrent" in str(erreur):
                raise ImportConcurrent("Un autre import vient de passer.") from erreur
            raise
        finally:
            with self._verrou_cache:
                self._cache_historique.pop(joueur_id, None)
        if reponse.data is None:
            raise ImportConcurrent("Un autre import vient de passer.")
        return int(reponse.data)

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

    def import_auto(self, joueur_id: str) -> bool:
        """Colonne `joueurs.import_auto` (migration 20261223090000_import_auto_admin.sql)."""
        reponse = self.db.table("joueurs").select("import_auto").eq("id", joueur_id).limit(1).execute()
        return bool(reponse.data[0]["import_auto"]) if reponse.data else True

    def fixer_import_auto(self, joueur_id: str, actif: bool) -> None:
        self.db.table("joueurs").update({"import_auto": bool(actif)}).eq("id", joueur_id).execute()

    def joueurs_lies(self) -> list[str]:
        """Joueurs dont l'accès Spotify est gardé (pour l'import planifié)."""
        return [l["joueur_id"] for l in self._tout_lire("jetons_spotify", "joueur_id", ("joueur_id",))]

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

    def niveau_annonce(self, joueur_id: str) -> int | None:
        """Colonne `joueurs.niveau_annonce` (migration 20261225090000_niveau_annonce.sql)."""
        reponse = self.db.table("joueurs").select("niveau_annonce").eq("id", joueur_id).limit(1).execute()
        return reponse.data[0]["niveau_annonce"] if reponse.data else None

    def noter_niveau_annonce(self, joueur_id: str, niveau: int) -> None:
        self.db.table("joueurs").update({"niveau_annonce": niveau}).eq("id", joueur_id).execute()

    def prendre_recapitulatif(
        self, joueur_id: str, jeton: str, borne: datetime, maintenant: datetime, bail_s: int,
    ) -> datetime | None:
        """Fonction SQL `prendre_recapitulatif` (migration 20261226090000_recapitulatif_absence.sql) : la
        réservation est atomique, deux onglets ne peuvent pas la prendre en même temps."""
        reponse = self.db.rpc("prendre_recapitulatif", {
            "p_joueur": joueur_id, "p_jeton": jeton, "p_borne": borne.isoformat(),
            "p_maintenant": maintenant.isoformat(), "p_bail_s": bail_s,
        }).execute()
        return datetime.fromisoformat(reponse.data) if reponse.data else None

    def clore_recapitulatif(self, joueur_id: str, jeton: str) -> bool:
        reponse = self.db.rpc("clore_recapitulatif", {"p_joueur": joueur_id, "p_jeton": jeton}).execute()
        return bool(reponse.data)

    def avancer_recapitulatif(self, joueur_id: str, moment: datetime) -> None:
        self.db.rpc("avancer_recapitulatif", {"p_joueur": joueur_id, "p_moment": moment.isoformat()}).execute()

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

    def noter_connexion(self, joueur_id: str, moment: datetime) -> None:
        """Le joueur vient d'ouvrir l'app (ou de relier Spotify) : sa dernière connexion, pour l'administrateur."""
        self.db.table("joueurs").update({"derniere_connexion": moment.isoformat()}).eq("id", joueur_id).execute()

    def liste_joueurs(self) -> list[FicheJoueur]:
        """Fonction SQL `liste_joueurs` : tous les joueurs, du plus ancien au plus récent, avec leurs compteurs
        calculés par la base en une seule requête."""
        def date(valeur: str | None) -> datetime | None:
            return datetime.fromisoformat(valeur) if valeur else None

        return [
            FicheJoueur(
                l["id"], l["pseudo"], l["nom"], l["xp"], l["cartes"], date(l["inscrit_le"]),
                cartes_creees=l["cartes_creees"], boosters_ouverts=l["boosters_ouverts"],
                derniere_connexion=date(l["derniere_connexion"]),
            )
            for l in self.db.rpc("liste_joueurs", {}).execute().data or []
        ]

    def _rpc_admin(self, fonction: str, parametres: dict) -> list[dict]:
        """Fonction SQL réservée à l'administrateur : son refus est traduit en AccesRefuse."""
        try:
            return self.db.rpc(fonction, parametres).execute().data or []
        except Exception as erreur:  # noqa: BLE001 — seul le refus de l'administrateur est traduit
            if "administrateur" in str(erreur):
                raise AccesRefuse("Ce joueur n'est pas l'administrateur enregistré dans la base.") from erreur
            raise

    @staticmethod
    def _parametres_journal(admin: str, filtres: "journal.Filtres") -> dict:
        return {
            "p_admin": admin, "p_joueur": filtres.joueur, "p_categorie": filtres.categorie,
            "p_rarete": filtres.rarete,
            "p_du": filtres.du.isoformat() if filtres.du else None,
            "p_au": filtres.au.isoformat() if filtres.au else None,
        }

    def journal_cartes_creees(self, admin: str, filtres: "journal.Filtres", limite: int,
                              decalage: int) -> list["journal.Creation"]:
        """Fonction SQL `journal_cartes_creees` : filtres, tri et pagination faits par la base."""
        lignes = self._rpc_admin("journal_cartes_creees", {
            **self._parametres_journal(admin, filtres), "p_limite": limite, "p_decalage": decalage,
        })
        return [
            journal.Creation(
                datetime.fromisoformat(l["creee_le"]) if l["creee_le"] else None, l["createur_id"], l["createur"],
                l["categorie_carte"], l["id_carte"], l["nom_carte"], l["rarete_carte"],
            )
            for l in lignes
        ]

    def totaux_creations(self, admin: str, filtres: "journal.Filtres") -> list["journal.Total"]:
        """Fonction SQL `totaux_creations` : cartes créées par joueur, pour les mêmes filtres."""
        lignes = self._rpc_admin("totaux_creations", self._parametres_journal(admin, filtres))
        return [journal.Total(l["createur_id"], l["createur"], int(l["cartes"])) for l in lignes]

    def rappels_suppression(self) -> list[datetime]:
        """Dates des comptes supprimés que l'administrateur doit encore retirer chez Spotify (sans identité)."""
        reponse = self.db.table("comptes_supprimes").select("supprime_le").order("id").execute()
        return [datetime.fromisoformat(l["supprime_le"]) for l in reponse.data or []]

    def effacer_rappels_suppression(self, admin: str) -> None:
        """Fonction SQL `effacer_rappels_suppression`, qui refuse tout autre joueur que l'administrateur."""
        try:
            self.db.rpc("effacer_rappels_suppression", {"p_admin": admin}).execute()
        except Exception as erreur:  # noqa: BLE001 — seul le refus de l'administrateur est traduit
            if traduite := _erreur_traduite(erreur):
                raise traduite from erreur
            raise

    def supprimer_compte(self, joueur_id: str, empreinte_session: str, confirmation: str, moment: datetime) -> Bilan:
        """Fonction SQL `supprimer_compte` : vérifie que la session (empreinte du cookie) est valide et
        à ce joueur, puis supprime tout en une seule transaction."""
        return self._suppression("supprimer_compte", joueur_id, {
            "p_joueur": joueur_id, "p_session": empreinte_session, "p_confirmation": confirmation,
            "p_moment": moment.isoformat(),
        })

    def supprimer_joueur_par_admin(self, admin: str, joueur_id: str, confirmation: str, moment: datetime) -> Bilan:
        """Fonction SQL `supprimer_joueur_par_admin` : vérifie la table `administrateur`, puis supprime tout
        en une seule transaction."""
        return self._suppression("supprimer_joueur_par_admin", joueur_id, {
            "p_admin": admin, "p_joueur": joueur_id, "p_confirmation": confirmation, "p_moment": moment.isoformat(),
        })

    def _suppression(self, fonction: str, joueur_id: str, parametres: dict) -> Bilan:
        try:
            reponse = self.db.rpc(fonction, parametres).execute()
        except Exception as erreur:  # noqa: BLE001 — les refus prévus sont traduits, le reste remonte
            if traduite := _erreur_traduite(erreur):
                raise traduite from erreur
            raise
        self._oublier_catalogue()
        with self._verrou_cache:
            self._cache_historique.pop(joueur_id, None)
        return Bilan(reponse.data["cartes_retirees"], reponse.data["cartes_gardees"])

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
