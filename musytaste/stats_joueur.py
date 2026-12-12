"""Statistiques du joueur (section 6.6 du document de conception) : des valeurs qui s'améliorent avec son
niveau et pilotent les mécaniques du jeu (cartes par booster, recharge, réserve, échanges…).

Point d'entrée unique : `stat_joueur(cle, niveau, reglages)`. La table est `progression.statistiques` des
réglages ; chaque statistique y est une table de paliers « niveau → valeur », la valeur tenant jusqu'au
palier suivant. Une statistique peut être regroupée par type de booster : sa clé est alors pointée
(« cartes_par_booster.catalogue_commun »).

Verrouillage : seul `deblocages.est_debloque` dit si une fonctionnalité est accessible. Une statistique ne
vaut jamais 0 pour dire « verrouillé » ; `FONCTIONS` relie une statistique à sa clé de déblocage, pour
l'affichage et pour que la logique de jeu vérifie le niveau avant de lire la valeur.
"""

from dataclasses import dataclass

from musytaste import deblocages

RACINE = "progression.statistiques"  # chemin de la table dans les réglages

# Statistique → fonctionnalité de `progression.deblocages` qu'elle concerne (affichée « 🔒 » avant).
FONCTIONS = {
    "cartes_par_booster.mon_catalogue": "booster_quotidien",
    "cartes_par_booster.catalogue_commun": "booster_quotidien",
    "cartes_par_booster.ecoute": "booster_ecoute",
    "recharge.boosters_du_jour": "booster_quotidien",
    "reserve.boosters_du_jour": "booster_quotidien",
    "recharge.ecoute": "booster_ecoute",
    "reserve.ecoute": "booster_ecoute",
    "boosters_par_jour.ecoute": "booster_ecoute",
    "echanges_par_jour": "echanges",
    "liste_souhaits_max": "liste_souhaits",
}

# Statistiques dont une valeur plus basse est une amélioration (temps de recharge) : elles ne montent jamais.
QUI_BAISSENT = ("recharge.boosters_du_jour", "recharge.ecoute")

# Pourcentages : entre 0 et 100, 0 voulant dire « désactivé ». Toutes les autres valeurs sont des entiers ≥ 1.
POURCENTAGES = ("chance_obtenir_creation_pct",)


class StatistiqueInconnue(ValueError):
    """Clé absente de `progression.statistiques` : une faute de frappe ne doit pas passer en silence."""


@dataclass(frozen=True)
class Amelioration:
    """Une statistique qui change au passage d'un niveau : `avant` → `apres` au niveau `niveau`."""

    cle: str
    niveau: int
    avant: float
    apres: float


@dataclass(frozen=True)
class Ligne:
    """Une statistique telle que le joueur la voit à son niveau (onglet « Niveau »)."""

    cle: str
    valeur: float
    prochaine: tuple[int, float] | None  # (niveau, valeur) de la prochaine amélioration
    verrouillee_jusqu_a: int | None      # niveau qui débloque la fonctionnalité, si elle est encore verrouillée


def table(reglages: dict) -> dict:
    return reglages["progression"]["statistiques"]


def est_table_de_paliers(valeur) -> bool:
    """Une table de paliers : un objet dont toutes les clés sont des niveaux (« 1 », « 10 »…)."""
    return isinstance(valeur, dict) and bool(valeur) and all(isinstance(k, str) and k.isdigit() for k in valeur)


def cles(reglages: dict) -> list[str]:
    """Toutes les statistiques, dans l'ordre du fichier (« explication » et textes ignorés)."""
    resultat = []

    def parcourir(noeud: dict, prefixe: str) -> None:
        for cle, valeur in noeud.items():
            if est_table_de_paliers(valeur):
                resultat.append(prefixe + cle)
            elif isinstance(valeur, dict):
                parcourir(valeur, f"{prefixe}{cle}.")

    parcourir(table(reglages), "")
    return resultat


def paliers(cle: str, reglages: dict) -> list[tuple[int, float]]:
    """Paliers (niveau, valeur) de la statistique, triés par niveau. Lève StatistiqueInconnue."""
    noeud = table(reglages)
    for partie in cle.split("."):
        if not isinstance(noeud, dict) or est_table_de_paliers(noeud) or partie not in noeud:
            raise StatistiqueInconnue(f"Statistique inconnue : {cle!r} (absente de progression.statistiques).")
        noeud = noeud[partie]
    if not est_table_de_paliers(noeud):
        raise StatistiqueInconnue(f"Statistique inconnue : {cle!r} (ce n'est pas une table de paliers).")
    return sorted((int(n), v) for n, v in noeud.items())


def stat_joueur(cle: str, niveau: int, reglages: dict):
    """Valeur de la statistique `cle` au niveau `niveau` : celle du dernier palier atteint.
    Un niveau sous le premier palier prend la valeur du premier (le palier « 1 » est obligatoire)."""
    liste = paliers(cle, reglages)
    valeur = liste[0][1]
    for palier, v in liste:
        if palier > niveau:
            break
        valeur = v
    return valeur


def prochaine_amelioration(cle: str, niveau: int, reglages: dict) -> tuple[int, float] | None:
    """(niveau, valeur) du prochain palier qui change la valeur, ou None si elle n'évoluera plus."""
    actuelle = stat_joueur(cle, niveau, reglages)
    for palier, valeur in paliers(cle, reglages):
        if palier > niveau and valeur != actuelle:
            return palier, valeur
    return None


def ameliorations(niveau_avant: int, niveau_apres: int, reglages: dict) -> list[Amelioration]:
    """Statistiques qui changent entre ces deux niveaux (plusieurs niveaux d'un coup compris), triées par
    niveau puis dans l'ordre du fichier ; rien si le niveau ne monte pas."""
    resultat = []
    for cle in cles(reglages):
        precedente = stat_joueur(cle, niveau_avant, reglages)
        for palier, valeur in paliers(cle, reglages):
            if niveau_avant < palier <= niveau_apres and valeur != precedente:
                resultat.append(Amelioration(cle, palier, precedente, valeur))
                precedente = valeur
    return sorted(resultat, key=lambda a: a.niveau)


def fonction_requise(cle: str) -> str | None:
    """Clé de déblocage dont dépend la statistique (None : disponible dès le niveau 1)."""
    return FONCTIONS.get(cle)


def ligne(cle: str, niveau: int, reglages: dict) -> Ligne:
    """Valeur actuelle, prochaine amélioration et verrou (via `deblocages`, seule source du verrouillage).
    Encore verrouillée : la « prochaine » valeur est celle qu'elle aura au niveau qui la débloque."""
    fonction = fonction_requise(cle)
    if fonction is not None and not deblocages.est_debloque(fonction, niveau, reglages):
        verrou = deblocages.niveau_requis(fonction, reglages)
        return Ligne(cle, stat_joueur(cle, niveau, reglages), (verrou, stat_joueur(cle, verrou, reglages)), verrou)
    return Ligne(cle, stat_joueur(cle, niveau, reglages), prochaine_amelioration(cle, niveau, reglages), None)


def prochain_niveau_utile(niveau: int, reglages: dict) -> int | None:
    """Le prochain niveau qui améliore au moins une statistique (None : plus rien à gagner)."""
    niveaux = [p[0] for cle in cles(reglages) if (p := prochaine_amelioration(cle, niveau, reglages))]
    return min(niveaux, default=None)


def erreurs(reglages: dict) -> list[str]:
    """Paliers valides : le palier 1 existe, niveaux entre 1 et le maximum, valeurs positives (entiers ≥ 1,
    ou pourcentages entre 0 et 100), progression jamais décroissante (jamais croissante pour une recharge)."""
    maximum = reglages["progression"]["niveau_max"]
    problemes = []
    for cle in cles(reglages):
        brut = lire_brut(cle, reglages)
        nom = f"Statistique « {cle} »"
        if "1" not in brut:
            problemes.append(f"{nom} : il faut une valeur au niveau 1.")
        niveaux = [int(n) for n in brut]
        if any(not 1 <= n <= maximum for n in niveaux):
            problemes.append(f"{nom} : chaque palier est un niveau entre 1 et le niveau maximum ({maximum}).")
        valeurs = [v for _, v in sorted((int(n), v) for n, v in brut.items())]
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in valeurs):
            problemes.append(f"{nom} : chaque valeur est un nombre.")
            continue
        if cle.split(".")[-1] in POURCENTAGES or cle in POURCENTAGES:
            if any(not 0 <= v <= 100 for v in valeurs):
                problemes.append(f"{nom} : une probabilité est entre 0 et 100 %.")
        elif any(not isinstance(v, int) or v < 1 for v in valeurs):
            problemes.append(f"{nom} : chaque valeur est un nombre entier d'au moins 1.")
        paires = list(zip(valeurs, valeurs[1:]))
        if cle in QUI_BAISSENT and any(b > a for a, b in paires):
            problemes.append(f"{nom} : un temps de recharge ne remonte jamais avec le niveau.")
        elif cle not in QUI_BAISSENT and any(b < a for a, b in paires):
            problemes.append(f"{nom} : la valeur ne baisse jamais avec le niveau.")
    return problemes


def lire_brut(cle: str, reglages: dict) -> dict:
    """La table de paliers telle qu'écrite dans les réglages (clés textes)."""
    noeud = table(reglages)
    for partie in cle.split("."):
        noeud = noeud[partie]
    return noeud
