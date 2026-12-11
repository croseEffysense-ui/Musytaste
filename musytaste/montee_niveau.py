"""Fenêtre « Gain de niveau » (section 6.3 du document de conception) : son contenu et le moment de l'afficher.

Fonctions pures : le contenu vient de `stats_joueur` et `deblocages`, comme l'onglet « Niveau » ; l'app ne
fait que l'afficher. Une seule fenêtre par montée de niveau, même de plusieurs niveaux d'un coup
(« Niv. 5 → 7 », valeurs de départ et d'arrivée cumulées).

« Déjà annoncé » : le dernier niveau annoncé est gardé en base (`joueurs.niveau_annonce`) et noté quand le
joueur ferme la fenêtre. Fermée, elle ne revient pas après un rechargement ; jamais fermée (app quittée),
elle revient à la visite suivante. `None` : joueur d'avant la fenêtre, rien ne lui est annoncé
rétroactivement.
"""

from dataclasses import dataclass

from musytaste import deblocages, stats_joueur
from musytaste.deblocages import Deblocage


@dataclass(frozen=True)
class StatChangee:
    """Une statistique qui change avec la montée de niveau : `avant` → `apres`.
    `debloquee` : sa fonctionnalité était verrouillée avant et ne l'est plus (affichée « 🔒 → valeur »)."""

    cle: str
    avant: float
    apres: float
    debloquee: bool


@dataclass(frozen=True)
class GroupeAnnonce:
    titre: str
    icone: str
    bientot: bool
    stats: tuple[StatChangee, ...]


@dataclass(frozen=True)
class Annonce:
    avant: int
    apres: int
    deblocages: tuple[Deblocage, ...]
    groupes: tuple[GroupeAnnonce, ...]  # seulement les groupes où une statistique change
    prochain: int | None                # prochain niveau qui améliore une statistique


def stat_changee(cle: str, avant: int, apres: int, reglages: dict) -> StatChangee | None:
    """La statistique entre les deux niveaux, ou None si elle ne change pas pour le joueur : même valeur,
    ou fonctionnalité encore verrouillée à l'arrivée (l'onglet « Niveau » la montre « 🔒 »)."""
    fonction = stats_joueur.fonction_requise(cle)
    verrouillee_avant = fonction is not None and not deblocages.est_debloque(fonction, avant, reglages)
    if fonction is not None and not deblocages.est_debloque(fonction, apres, reglages):
        return None
    valeur_avant = stats_joueur.stat_joueur(cle, avant, reglages)
    valeur_apres = stats_joueur.stat_joueur(cle, apres, reglages)
    if not verrouillee_avant and valeur_avant == valeur_apres:
        return None
    return StatChangee(cle, valeur_avant, valeur_apres, verrouillee_avant)


def annonce(avant: int, apres: int, reglages: dict, presentation: dict) -> Annonce:
    """Contenu de la fenêtre pour le passage `avant` → `apres`. `presentation` : la partie « statistiques »
    de `config/reglages_admin.json` (groupes par thème, dans l'ordre de l'onglet « Niveau »)."""
    connues = set(stats_joueur.cles(reglages))
    groupes = []
    for groupe in presentation["groupes"]:
        stats = [s for cle in groupe["cles"] if cle in connues and (s := stat_changee(cle, avant, apres, reglages))]
        if stats:
            groupes.append(GroupeAnnonce(groupe["titre"], groupe.get("icone", ""), bool(groupe.get("bientot")), tuple(stats)))
    return Annonce(
        avant, apres, tuple(deblocages.nouveaux_deblocages(avant, apres, reglages)), tuple(groupes),
        stats_joueur.prochain_niveau_utile(apres, reglages),
    )


def annonce_en_attente(niveau: int, niveau_annonce: int | None, booster_en_cours: bool) -> tuple[int, int] | None:
    """(niveau de départ, niveau d'arrivée) à annoncer maintenant, ou None. Jamais pendant un booster en
    cours : la fenêtre attend que toutes ses cartes soient retournées (ou qu'il ne soit plus affiché)."""
    if niveau_annonce is None or niveau <= niveau_annonce or booster_en_cours:
        return None
    return niveau_annonce, niveau


def niveau_a_noter_sans_annonce(niveau: int, niveau_annonce: int | None) -> int | None:
    """Niveau à enregistrer sans rien annoncer, ou None : premier passage d'un joueur d'avant la fenêtre
    (pas d'annonce rétroactive), ou niveau qui a baissé (outil d'aperçu, courbe d'XP modifiée)."""
    if niveau_annonce is None or niveau < niveau_annonce:
        return niveau
    return None


def booster_termine(nombre_de_faces: int, retournees) -> bool:
    """Vrai quand toutes les faces du booster (carte des Vinyles comprise) sont retournées."""
    return set(range(nombre_de_faces)) <= set(retournees)
