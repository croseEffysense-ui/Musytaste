"""Parcours d'arrivée : l'interface se dévoile étape par étape (section 6.5 du document de conception).

Machine à états pure : rien ici ne lit ni n'écrit la base ni ne dépend de Streamlit.
`app.py` demande seulement `visibles(...)` ; `jeu.avancer_parcours` et `jeu.terminer_tutoriel`
enregistrent l'étape d'un joueur.

Étapes 0 et 1 : pas encore de joueur, l'étape se déduit de la demande de compte (`etape_visiteur`).
Étapes 2 à 4 : gardées sur le joueur (`joueurs.etape_parcours`). Une étape atteinte ne se perd jamais.
"""

from dataclasses import dataclass

# Dans l'ordre du parcours.
VISITEUR = "visiteur"                      # 0 : booster de démo et « Créer un compte »
DEMANDE_EN_ATTENTE = "demande_en_attente"  # 1 : demande envoyée, pas encore validée
COMPTE_VALIDE = "compte_valide"            # 2 : compte créé ; « À obtenir » seul
CARTE_EXPLIQUEE = "carte_expliquee"        # 3 : fenêtre explicative fermée, XP de tutoriel reçue
TERMINE = "termine"                        # 4 : premier booster du jour ouvert ; tout est visible

ETAPES = (VISITEUR, DEMANDE_EN_ATTENTE, COMPTE_VALIDE, CARTE_EXPLIQUEE, TERMINE)
ETAPES_JOUEUR = (COMPTE_VALIDE, CARTE_EXPLIQUEE, TERMINE)  # celles qu'on enregistre sur un joueur

# Événements, et l'étape qu'ils font atteindre.
DEMANDE_ENVOYEE = "demande_envoyee"
DEMANDE_REFUSEE = "demande_refusee"
COMPTE_CREE = "compte_cree"
FENETRE_FERMEE = "fenetre_fermee"
BOOSTER_OUVERT = "booster_ouvert"
TRANSITIONS = {
    (VISITEUR, DEMANDE_ENVOYEE): DEMANDE_EN_ATTENTE,
    (DEMANDE_EN_ATTENTE, DEMANDE_REFUSEE): VISITEUR,
    (DEMANDE_EN_ATTENTE, COMPTE_CREE): COMPTE_VALIDE,
    (COMPTE_VALIDE, FENETRE_FERMEE): CARTE_EXPLIQUEE,
    (CARTE_EXPLIQUEE, BOOSTER_OUVERT): TERMINE,
}

# Statuts d'une demande de compte (table demandes_compte).
EN_ATTENTE, VALIDEE, REFUSEE = "en_attente", "validee", "refusee"


class EtapeInconnue(ValueError):
    pass


def rang(etape: str) -> int:
    if etape not in ETAPES:
        raise EtapeInconnue(f"Étape du parcours inconnue : {etape!r}.")
    return ETAPES.index(etape)


def avancer(etape: str, evenement: str) -> str:
    """Étape après l'événement. Un événement sans effet à cette étape (rejoué, en avance ou en retard)
    la laisse telle quelle. Seul le refus d'une demande ramène en arrière, avant la création du compte."""
    return TRANSITIONS.get((etape, evenement), etape)


def plus_avancee(a: str, b: str) -> str:
    """Une étape enregistrée ne recule jamais : on garde la plus avancée des deux."""
    return a if rang(a) >= rang(b) else b


def etape_visiteur(statut_demande: str | None) -> str:
    """Étape d'un visiteur sans compte, d'après sa demande (None : aucune demande).
    Une demande validée reste à l'étape 1 tant que le compte n'est pas créé (liaison Spotify)."""
    return DEMANDE_EN_ATTENTE if statut_demande in (EN_ATTENTE, VALIDEE) else VISITEUR


@dataclass(frozen=True)
class Visibles:
    """Ce que l'interface montre à cette étape."""

    demo: bool            # booster de démonstration
    creer_un_compte: bool  # bouton « Créer un compte » (aucune demande en cours)
    demande_en_cours: bool  # message de la demande en attente ou validée
    bandeau: bool          # pseudo, niveau, XP, Vinyles et cartes
    navigation: bool       # onglet Collection, écran Compte
    a_obtenir: bool        # section « À obtenir »
    exemples: bool         # cartes d'exemple quand « À obtenir » est vide
    tutoriel: bool         # toucher une carte ouvre la fenêtre explicative
    boosters: bool         # section Boosters (choix entre les deux boosters du jour)
    aides: bool            # section « Aides »
    ma_collection: bool    # section « Ma collection », filtres et « À découvrir »


def visibles(etape: str, niveau: int, reglages: dict) -> Visibles:
    """Éléments visibles à l'étape `etape` pour un joueur de niveau `niveau`.

    La section Boosters demande aussi le niveau du booster quotidien (`progression.niveau_booster_quotidien`),
    sauf une fois le parcours terminé : un élément débloqué ne disparaît plus."""
    n = rang(etape)
    joueur = n >= rang(COMPTE_VALIDE)
    niveau_ok = niveau >= reglages["progression"]["niveau_booster_quotidien"]
    return Visibles(
        demo=not joueur,
        creer_un_compte=etape == VISITEUR,
        demande_en_cours=etape == DEMANDE_EN_ATTENTE,
        bandeau=joueur,
        navigation=joueur,
        a_obtenir=joueur,
        exemples=etape == COMPTE_VALIDE,
        tutoriel=etape == COMPTE_VALIDE,
        boosters=etape == TERMINE or (n >= rang(CARTE_EXPLIQUEE) and niveau_ok),
        aides=n >= rang(CARTE_EXPLIQUEE),
        ma_collection=etape == TERMINE,
    )
