"""Niveaux et XP des joueurs (section 6 du document de conception).

Fonctions pures : rien ici ne lit ni n'écrit la base. `jeu.synchroniser_xp` et
`jeu.ouvrir_booster_quotidien` s'en servent pour enregistrer les gains.

Chaque gain a une clé, unique par joueur (ex. « carte:artiste:… », « palier:album:…:or ») :
la base refuse une clé déjà présente, donc la même XP n'est jamais donnée deux fois, même si
le calcul est relancé à chaque affichage.

XP d'un booster : celle du booster du jour est donnée à l'ouverture ; celle de chaque carte (nouvelle
carte, paliers atteints dès l'obtention) est mise de côté à l'ouverture (`XPReservee`) et donnée quand
le joueur retourne la carte, ou plus tard s'il ne la retourne pas (voir `jeu.crediter_xp_en_attente`).

Sources branchées : booster quotidien, nouvelle carte, palier de maîtrise, tutoriel du parcours
d'arrivée (et outil d'aperçu).
Pas encore branchées, faute de fonctionnalité : booster d'écoute, missions, échanges, sets,
bonus de série de jours.
"""

import math
import uuid
from dataclasses import dataclass
from datetime import date

from musytaste.maitrise import Maitrise

SOURCES = ("booster_quotidien", "nouvelle_carte", "palier_maitrise", "tutoriel", "apercu")
CLE_TUTORIEL = "tutoriel:carte_expliquee"  # une seule fois par joueur, même s'il rouvre la fenêtre


@dataclass(frozen=True)
class GainXP:
    source: str   # une des SOURCES
    cle: str      # unique par joueur : un gain déjà enregistré n'est pas redonné
    montant: int  # négatif seulement pour l'outil d'aperçu « fixer le niveau »


@dataclass(frozen=True)
class XPReservee:
    """Gain d'XP d'une carte de booster, mis de côté à l'ouverture et donné quand la carte est retournée."""

    position: int                  # place de la carte dans le booster (0 : la première)
    gain: GainXP
    booster_id: int | None = None  # rempli par le dépôt une fois le booster enregistré


@dataclass(frozen=True)
class EtatNiveau:
    niveau: int
    xp_totale: int
    xp_dans_niveau: int  # XP gagnée depuis le début du niveau en cours
    xp_du_niveau: int    # XP entre ce niveau et le suivant ; 0 au niveau maximum
    est_max: bool

    @property
    def xp_manquante(self) -> int:
        return 0 if self.est_max else self.xp_du_niveau - self.xp_dans_niveau

    @property
    def part(self) -> float:
        """Avancement vers le niveau suivant, de 0 à 1 (1 au niveau maximum)."""
        return 1.0 if self.est_max else self.xp_dans_niveau / self.xp_du_niveau


def angle_xp(etat: EtatNiveau) -> float:
    """Angle du contour du profil (écran Compte), en radians : 2π × avancement dans le niveau en cours.
    0 au début d'un niveau, π à mi-chemin, 2π (cercle complet) au niveau maximum."""
    return 2 * math.pi * etat.part


def niveau_max(reglages: dict) -> int:
    return reglages["progression"]["niveau_max"]


def xp_pour_niveau(niveau: int, reglages: dict) -> int:
    """XP totale pour atteindre ce niveau : coefficient × (N − 1)^exposant, arrondie à l'entier le plus proche."""
    conf = reglages["progression"]
    if not 1 <= niveau <= conf["niveau_max"] + 1:  # max + 1 : sert à calculer l'XP du dernier niveau
        raise ValueError(f"Niveau hors limites : {niveau}")
    return round(conf["coefficient"] * (niveau - 1) ** conf["exposant"])


def etat_niveau(xp_totale: int, reglages: dict) -> EtatNiveau:
    """Niveau atteint avec cette XP totale, et progression vers le suivant.

    Au niveau maximum, l'XP continue de s'accumuler mais la barre reste pleine.
    """
    xp_totale = max(0, xp_totale)
    maximum = niveau_max(reglages)
    niveau = 1
    while niveau < maximum and xp_totale >= xp_pour_niveau(niveau + 1, reglages):
        niveau += 1
    debut = xp_pour_niveau(niveau, reglages)
    if niveau == maximum:
        return EtatNiveau(niveau, xp_totale, xp_totale - debut, 0, True)
    return EtatNiveau(niveau, xp_totale, xp_totale - debut, xp_pour_niveau(niveau + 1, reglages) - debut, False)


def xp_pour_fixer_niveau(niveau: int, xp_actuelle: int, reglages: dict) -> int:
    """Outil d'aperçu : XP à ajouter (ou retirer) pour arriver au tout début de ce niveau."""
    return xp_pour_niveau(niveau, reglages) - xp_actuelle


def gain_booster_quotidien(jour: date, reglages: dict) -> GainXP:
    """Une fois par jour de jeu : un booster supplémentaire (outil de test) ne rapporte rien de plus."""
    return GainXP("booster_quotidien", f"booster_quotidien:{jour.isoformat()}", reglages["progression"]["xp"]["booster_quotidien"])


def gain_tutoriel(reglages: dict) -> GainXP:
    """Parcours d'arrivée : XP donnée à la fermeture de la fenêtre explicative, une seule fois par joueur."""
    return GainXP("tutoriel", CLE_TUTORIEL, reglages["progression"]["xp"]["tutoriel"])


def gains_nouvelles_cartes(raretes: dict[str, str], reglages: dict) -> list[GainXP]:
    """XP de chaque carte obtenue (`raretes` : carte → rareté), une seule fois par carte."""
    xp = reglages["progression"]["xp"]["nouvelle_carte"]
    return [GainXP("nouvelle_carte", f"carte:{carte_id}", xp[rarete]) for carte_id, rarete in raretes.items()]


def gains_paliers(maitrises: dict[str, Maitrise], reglages: dict) -> list[GainXP]:
    """XP de chaque palier atteint par une carte obtenue, premier palier (Vierge) exclu : il est donné à l'obtention.

    Une carte qui saute un palier (pré-maîtrise appliquée à l'obtention) rapporte aussi le palier sauté.
    """
    paliers = reglages["maitrise"]["paliers"]
    xp = reglages["progression"]["xp"]["palier_maitrise"]
    gains = []
    for carte_id, maitrise in maitrises.items():
        if not maitrise.obtenue:
            continue
        for palier in paliers[1 : paliers.index(maitrise.palier) + 1]:
            gains.append(GainXP("palier_maitrise", f"palier:{carte_id}:{palier}", xp[palier]))
    return gains


def gains_par_carte(
    carte_ids: list[str], raretes: dict[str, str], maitrises: dict[str, Maitrise], reglages: dict
) -> list[XPReservee]:
    """XP de chaque carte d'un booster, par position : nouvelle carte, plus les paliers de maîtrise atteints
    dès l'obtention (pré-maîtrise). `maitrises` : maîtrise des cartes telle qu'elle sera une fois obtenues.

    Une carte sortie plusieurs fois ne rapporte qu'à sa première position. Les gains déjà donnés
    (carte déjà possédée…) sont écartés par le dépôt, qui connaît le journal.
    """
    reservees, vues = [], set()
    for position, carte_id in enumerate(carte_ids):
        if carte_id in vues:
            continue
        vues.add(carte_id)
        gains = gains_nouvelles_cartes({carte_id: raretes[carte_id]}, reglages)
        if carte_id in maitrises:
            gains += gains_paliers({carte_id: maitrises[carte_id]}, reglages)
        reservees += [XPReservee(position, gain) for gain in gains]
    return reservees


def xp_par_position(reservees: list[XPReservee], nombre_de_cartes: int) -> list[int]:
    """Total d'XP mis de côté pour chaque carte du booster (0 pour une carte qui ne rapporte rien)."""
    totaux = [0] * nombre_de_cartes
    for r in reservees:
        if 0 <= r.position < nombre_de_cartes:
            totaux[r.position] += r.gain.montant
    return totaux


def seuils_des_niveaux(reglages: dict) -> list[int]:
    """XP totale pour atteindre chaque niveau, du niveau 1 au niveau maximum (pour l'animation du bandeau)."""
    return [xp_pour_niveau(n, reglages) for n in range(1, niveau_max(reglages) + 1)]


def gain_apercu(montant: int) -> GainXP:
    """Outil d'aperçu : chaque ajout est un gain distinct, gardé dans le journal comme les autres."""
    return GainXP("apercu", f"apercu:{uuid.uuid4()}", montant)
