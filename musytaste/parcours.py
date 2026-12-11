"""Parcours d'arrivée : l'interface se dévoile étape par étape (section 6.5 du document de conception).

Machine à états pure : rien ici ne lit ni n'écrit la base ni ne dépend de Streamlit.
`app.py` demande seulement `visibles(...)` ; `jeu.avancer_parcours` et `jeu.terminer_tutoriel`
enregistrent l'étape d'un joueur.

Étape 0 : pas encore de joueur (visiteur). Pas de demande de compte : pendant la phase de test, seuls les
comptes Spotify ajoutés par l'administrateur chez Spotify (User Management) peuvent se connecter, et leur
première connexion crée le joueur.
Étapes 1 à 3 : gardées sur le joueur (`joueurs.etape_parcours`). Une étape atteinte ne se perd jamais.

Le parcours peut seulement masquer en plus ce que le niveau débloque (`deblocages.est_debloque`) : il ne
débloque jamais un élément que le niveau refuse, pour que l'interface et la logique de jeu disent la même chose.
"""

from dataclasses import dataclass

from musytaste.deblocages import est_debloque

# Dans l'ordre du parcours.
VISITEUR = "visiteur"                      # 0 : booster de démo et « Relier mon compte Spotify »
COMPTE_VALIDE = "compte_valide"            # 1 : compte créé ; « À obtenir » seul
CARTE_EXPLIQUEE = "carte_expliquee"        # 2 : fenêtre explicative fermée, XP de tutoriel reçue
TERMINE = "termine"                        # 3 : premier booster du jour ouvert ; tout est visible

ETAPES = (VISITEUR, COMPTE_VALIDE, CARTE_EXPLIQUEE, TERMINE)
ETAPES_JOUEUR = (COMPTE_VALIDE, CARTE_EXPLIQUEE, TERMINE)  # celles qu'on enregistre sur un joueur

# Événements, et l'étape qu'ils font atteindre.
COMPTE_CREE = "compte_cree"
FENETRE_FERMEE = "fenetre_fermee"
BOOSTER_OUVERT = "booster_ouvert"
TRANSITIONS = {
    (VISITEUR, COMPTE_CREE): COMPTE_VALIDE,
    (COMPTE_VALIDE, FENETRE_FERMEE): CARTE_EXPLIQUEE,
    (CARTE_EXPLIQUEE, BOOSTER_OUVERT): TERMINE,
}


class EtapeInconnue(ValueError):
    pass


def rang(etape: str) -> int:
    if etape not in ETAPES:
        raise EtapeInconnue(f"Étape du parcours inconnue : {etape!r}.")
    return ETAPES.index(etape)


def avancer(etape: str, evenement: str) -> str:
    """Étape après l'événement. Un événement sans effet à cette étape (rejoué, en avance ou en retard)
    la laisse telle quelle. On ne revient jamais en arrière."""
    return TRANSITIONS.get((etape, evenement), etape)


def plus_avancee(a: str, b: str) -> str:
    """Une étape enregistrée ne recule jamais : on garde la plus avancée des deux."""
    return a if rang(a) >= rang(b) else b


@dataclass(frozen=True)
class Visibles:
    """Ce que l'interface montre à cette étape."""

    demo: bool            # booster de démonstration
    relier_spotify: bool   # bouton « Relier mon compte Spotify » (visiteur sans compte)
    bandeau: bool          # pseudo, niveau, XP, Vinyles et cartes
    navigation: bool       # onglet Collection, écran Compte
    a_obtenir: bool        # section « À obtenir »
    exemples: bool         # cartes d'exemple quand « À obtenir » est vide
    tutoriel: bool         # toucher une carte ouvre la fenêtre explicative
    boosters: bool         # section Boosters (choix entre les deux boosters du jour)
    aides: bool            # section « Aides »
    ma_collection: bool    # section « Ma collection », filtres et « À découvrir »
    amis: bool             # onglet Amis (niveau `amis` atteint et parcours terminé)


def visibles(etape: str, niveau: int, reglages: dict) -> Visibles:
    """Éléments visibles à l'étape `etape` pour un joueur de niveau `niveau`.

    La section Boosters demande aussi le niveau du booster quotidien (`deblocages`, clé `booster_quotidien`),
    à toutes les étapes : l'XP ne baisse pas en jeu, seul l'outil d'aperçu « Fixer le niveau » la fait reculer."""
    n = rang(etape)
    joueur = n >= rang(COMPTE_VALIDE)
    return Visibles(
        demo=not joueur,
        relier_spotify=etape == VISITEUR,
        bandeau=joueur,
        navigation=joueur,
        a_obtenir=joueur,
        exemples=etape == COMPTE_VALIDE,
        tutoriel=etape == COMPTE_VALIDE,
        boosters=n >= rang(CARTE_EXPLIQUEE) and est_debloque("booster_quotidien", niveau, reglages),
        aides=n >= rang(CARTE_EXPLIQUEE),
        ma_collection=etape == TERMINE,
        amis=etape == TERMINE and est_debloque("amis", niveau, reglages),
    )
