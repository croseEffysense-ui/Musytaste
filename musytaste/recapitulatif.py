"""Récapitulatif d'absence (section 2.3 du document de conception) : ce qui s'est passé depuis la dernière visite.

Fonctions pures : rien ici ne lit ni n'écrit la base. L'app lit une fois l'historique d'écoute, le catalogue,
les obtentions et le journal d'XP, puis `calculer` fait le reste.

« Dernière visite » : le moment jusqu'où le joueur a vu son dernier récapitulatif (`joueurs.recap_vu_jusqu_au`).
La période couverte va de ce repère (`debut`, exclu) à la `borne` (comprise), l'instant du calcul, pris après
l'import automatique et la synchronisation de l'XP. Ce qui arrive après la borne ira dans le récapitulatif suivant.

Une écoute compte dans la période selon sa date d'import, pas sa date d'écoute : une écoute importée en retard
fait progresser la maîtrise au moment où elle arrive. La maîtrise « avant » est donc recalculée avec les
écoutes importées jusqu'au repère et les cartes obtenues jusqu'au repère.
"""

from dataclasses import dataclass, field
from datetime import datetime

from musytaste import maitrise
from musytaste.catalogue import Carte, Entite
from musytaste.collection import MASQUE, CarteInconnue, pourcentage, progression_maitrise
from musytaste.ecoutes import EcouteHistorique
from musytaste.maitrise import Maitrise
from musytaste.progression import GainXP

# Sources d'XP liées à l'écoute : les autres (booster horaire, tutoriel, outil d'aperçu) ne sont pas de
# l'activité hors ligne.
SOURCES_HORS_LIGNE = ("palier_maitrise", "nouvelle_carte")


@dataclass(frozen=True)
class Periode:
    debut: datetime  # exclu : jusque-là, le joueur a déjà vu le récapitulatif
    borne: datetime  # comprise


@dataclass(frozen=True)
class CarteProgressee:
    """Une carte possédée qui a gagné des points de maîtrise pendant la période."""

    carte_id: str
    rarete: str
    avant: Maitrise
    apres: Maitrise
    paliers_gagnes: int
    gain_pct: int | None  # progression gagnée sur la jauge ; None : palier changé, ou dernier palier déjà atteint


@dataclass(frozen=True)
class GroupeMasque:
    """Cartes créées par le joueur et pas encore obtenues, d'un même type et d'une même rareté. Rien d'autre
    n'est dévoilé : ni nom, ni identifiant."""

    categorie: str
    rarete: str
    nombre: int
    progression: float  # meilleure part du plafond de pré-maîtrise atteinte dans le groupe, de 0 à 1


@dataclass(frozen=True)
class BoostersPrets:
    """Ce qui attend le joueur dans la section Boosters."""

    horaires: int                 # boosters horaires prêts à ouvrir
    reserve: int                  # nombre de boosters horaires que la réserve peut garder
    prochain: datetime | None     # début du créneau suivant
    offerts: int = 0              # boosters offerts par l'administrateur, pas encore ouverts
    nouveaux: bool = False        # un booster horaire est devenu prêt, ou un booster d'écoute gagné, pendant la période
    ecoute: int = 0               # boosters d'écoute prêts à ouvrir
    reserve_ecoute: int = 0       # nombre de boosters d'écoute que la réserve peut garder (0 : pas débloqué)
    ecoute_gagnes: int = 0        # boosters d'écoute gagnés pendant la période

    @property
    def a_ouvrir(self) -> int:
        return self.horaires + self.offerts + self.ecoute


@dataclass(frozen=True)
class Recapitulatif:
    periode: Periode
    ecoutes_importees: int
    creees_possedees: tuple[str, ...]          # cartes créées et dans la collection, plus rares d'abord
    creees_masquees: tuple[GroupeMasque, ...]  # cartes créées pas encore obtenues, par type et rareté
    progressees: tuple[CarteProgressee, ...]   # plus marquantes d'abord
    inconnues_qui_progressent: int             # cartes « à obtenir » (hors créations) dont la pré-maîtrise monte
    xp: dict[str, int] = field(default_factory=dict)  # source -> XP gagnée
    boosters: BoostersPrets | None = None
    probleme_import: str | None = None         # import suspendu ou impossible : le message à afficher

    @property
    def cartes_creees(self) -> int:
        return len(self.creees_possedees) + sum(g.nombre for g in self.creees_masquees)

    @property
    def xp_totale(self) -> int:
        return sum(self.xp.values())

    @property
    def activite(self) -> bool:
        """Vrai si quelque chose s'est passé : écoute importée, carte créée ou qui progresse, XP."""
        return bool(self.ecoutes_importees or self.cartes_creees or self.progressees
                    or self.inconnues_qui_progressent or self.xp_totale)


def dans_la_periode(moment: datetime | None, periode: Periode) -> bool:
    return moment is not None and periode.debut < moment <= periode.borne


def gain_affiche(avant: Maitrise, apres: Maitrise) -> int | None:
    """Progression gagnée, en points de pourcentage de la jauge (`pourcentage` de « Ma collection »).

    Même palier : différence entre la jauge d'aujourd'hui et celle de la dernière visite, au moins 1 dès qu'un
    point est gagné. Palier changé : None, la jauge repart d'un autre seuil (l'app affiche le nouveau palier).
    Dernier palier déjà atteint : None aussi, la jauge est pleine."""
    if apres.palier != avant.palier or apres.seuil_suivant is None:
        return None
    ecart = pourcentage(progression_maitrise(apres)) - pourcentage(progression_maitrise(avant))
    return max(1, ecart) if apres.points > avant.points else 0


def carte_de_la_cle(gain: GainXP) -> str | None:
    """Carte à laquelle se rapporte un gain d'XP : « carte:<carte> » ou « palier:<carte>:<palier> »."""
    if gain.cle.startswith("carte:"):
        return gain.cle.removeprefix("carte:")
    if gain.cle.startswith("palier:"):
        return gain.cle.removeprefix("palier:").rsplit(":", 1)[0]
    return None


def calculer(
    periode: Periode,
    joueur_id: str,
    historique: list[EcouteHistorique],
    entites: list[Entite],
    obtentions: dict[str, datetime],
    journal_xp: list[tuple[GainXP, datetime]],
    reglages: dict,
    boosters: BoostersPrets | None = None,
    probleme_import: str | None = None,
) -> Recapitulatif:
    """Le récapitulatif de la période. `obtentions` : date de première obtention de chaque carte possédée.
    Une écoute sans date d'import (gardée avant que la date soit notée) compte comme déjà vue."""
    ordre = reglages["raretes"]["ordre"]
    paliers = reglages["maitrise"]["paliers"]
    raretes = {e.carte_id: e.rarete for e in entites}

    def importee_avant(e: EcouteHistorique) -> bool:
        return e.importee_le is None or e.importee_le <= periode.debut

    hist_avant = [e for e in historique if importee_avant(e)]
    hist_apres = [e for e in historique if importee_avant(e) or dans_la_periode(e.importee_le, periode)]
    obt_avant = {c: d for c, d in obtentions.items() if d <= periode.debut}
    obt_apres = {c: d for c, d in obtentions.items() if d <= periode.borne}
    m_avant = maitrise.calculer(hist_avant, entites, obt_avant, reglages)
    m_apres = maitrise.calculer(hist_apres, entites, obt_apres, reglages)

    def rang(carte_id: str) -> int:
        return ordre.index(raretes.get(carte_id, ordre[0]))

    # 1. Cartes que ses écoutes ont fait entrer dans le catalogue.
    creees = [e for e in entites if e.cree_par == joueur_id and dans_la_periode(e.cree_le, periode)]
    creees_possedees = sorted((e.carte_id for e in creees if e.carte_id in obt_apres), key=lambda c: (-rang(c), c))
    groupes: dict[tuple[str, str], list[float]] = {}
    for e in creees:
        if e.carte_id not in obt_apres:
            m = m_apres.get(e.carte_id)
            plafond = maitrise.plafond_pre_maitrise(e.categorie, e.rarete, reglages)
            part = min(1.0, m.points / plafond) if m is not None and plafond else 0.0
            groupes.setdefault((e.categorie, e.rarete), []).append(part)
    creees_masquees = sorted(
        (GroupeMasque(cat, rarete, len(parts), max(parts)) for (cat, rarete), parts in groupes.items()),
        key=lambda g: (-ordre.index(g.rarete), -g.nombre, g.categorie),
    )

    # 2. Cartes possédées avant et après, qui ont gagné des points.
    progressees = []
    for carte_id in obt_avant:
        avant, apres = m_avant.get(carte_id), m_apres.get(carte_id)
        if avant is None or apres is None or apres.points <= avant.points:
            continue
        progressees.append(CarteProgressee(
            carte_id, raretes.get(carte_id, ordre[0]), avant, apres,
            paliers.index(apres.palier) - paliers.index(avant.palier), gain_affiche(avant, apres),
        ))
    progressees.sort(key=lambda p: (
        -p.paliers_gagnes, -ordre.index(p.rarete),
        -(progression_maitrise(p.apres) - progression_maitrise(p.avant)), p.carte_id,
    ))

    # Pré-maîtrise : un nombre seulement, les créations étant déjà comptées au-dessus.
    ids_creees = {e.carte_id for e in creees}
    inconnues = sum(
        1 for c, m in m_apres.items()
        if c not in obt_apres and c not in ids_creees
        and m.en_attente > (m_avant[c].en_attente if c in m_avant else 0)
    )

    # 3. XP liée à ces cartes, dans la période.
    concernees = set(creees_possedees) | {p.carte_id for p in progressees}
    xp: dict[str, int] = {}
    for gain, moment in journal_xp:
        if (gain.source in SOURCES_HORS_LIGNE and dans_la_periode(moment, periode)
                and carte_de_la_cle(gain) in concernees):
            xp[gain.source] = xp.get(gain.source, 0) + gain.montant

    return Recapitulatif(
        periode,
        sum(1 for e in historique if dans_la_periode(e.importee_le, periode)),
        tuple(creees_possedees),
        tuple(creees_masquees),
        tuple(progressees),
        inconnues,
        xp,
        boosters,
        probleme_import,
    )


RETOUR = "retour"  # fenêtre du retour sans rien de nouveau


def fenetre(recap: Recapitulatif, intervalle_import_minutes: float, absence_minutes: float | None = None) -> str | None:
    """Quelle fenêtre ouvrir : « complete », « reduite », « retour » ou None (aucune).

    - Activité pendant la période : fenêtre complète.
    - Sinon, import suspendu ou impossible, ou booster horaire devenu prêt pendant la période : fenêtre réduite.
      Le message d'import n'est donné que si la période dure au moins l'intervalle entre deux imports : un
      simple rechargement de la page ne le répète pas.
    - Sinon, absence d'au moins `absence_minutes` : fenêtre du retour (« Rien de nouveau », boosters prêts),
      pour que le joueur retrouve à chaque visite où il en est.
    - Sinon : aucune fenêtre."""
    if recap.activite:
        return "complete"
    duree_min = (recap.periode.borne - recap.periode.debut).total_seconds() / 60
    if recap.probleme_import and duree_min >= intervalle_import_minutes:
        return "reduite"
    if recap.boosters is not None and recap.boosters.nouveaux and recap.boosters.a_ouvrir:
        return "reduite"
    if absence_minutes is not None and duree_min >= absence_minutes:
        return RETOUR
    return None


def plus_marquantes(elements: list, limite: int) -> tuple[list, int]:
    """Les `limite` premiers éléments (déjà triés) et le nombre de ceux qui ne sont pas montrés."""
    return list(elements[:limite]), max(0, len(elements) - limite)


def tuile_masquee(groupe: GroupeMasque, rang: int, reglages: dict) -> CarteInconnue:
    """La carte qui représente un groupe de créations pas encore obtenues : une carte inventée, déjà masquée,
    qui ne porte que le type et la rareté. Aucune vraie carte n'y entre : rien ne peut fuiter."""
    carte = Carte(
        f"recap-masquee-{rang}", MASQUE, groupe.categorie, reglages["categories"][groupe.categorie]["label"],
        groupe.rarete, MASQUE if groupe.categorie != "artiste" else "", MASQUE if groupe.categorie == "morceau" else "",
    )
    return CarteInconnue(carte, carte.id, groupe.progression)
