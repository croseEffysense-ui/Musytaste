"""Administration des réglages : modifier en direct les chiffres du jeu, sans redéployer.

Réservée à un seul joueur, désigné par le secret `ADMIN_JOUEUR_ID` (lu par l'app, jamais dans le code).
- `champs` : les réglages modifiables, déduits de la structure de `config/reglages.json` ; libellés,
  aides, bornes et sections viennent de `config/reglages_admin.json`.
- `valider` : types et bornes de chaque valeur, puis cohérence de l'ensemble (musytaste.coherence).
- `enregistrer` : refuse tout autre joueur, valide, puis écrit les changements et leur historique.

Brouillon : changements en cours de saisie, chemin → nouvelle valeur ou DEFAUT (revenir au fichier).
"""

import json
from dataclasses import dataclass
from datetime import datetime
from fnmatch import fnmatchcase
from functools import lru_cache
from pathlib import Path

from musytaste.coherence import incoherences
from musytaste.reglages import appliquer, lire
from musytaste.resistance import erreurs_table
from musytaste.stats_joueur import RACINE as RACINE_STATISTIQUES, est_table_de_paliers

CHEMIN_PRESENTATION = Path(__file__).resolve().parent.parent / "config" / "reglages_admin.json"
SECTION_AUTRES = "Autres"
DEFAUT = "__valeur_par_defaut__"  # dans un brouillon : revenir à la valeur de reglages.json
TABLE_TAPS = "taps_pour_retourner"  # nom de la table des cartes qui résistent (genre « taps »)
GARANTIES = "garanties"  # emplacements à taux propres d'un booster (genre « garanties »)


class AccesRefuse(PermissionError):
    """Seul l'administrateur modifie les réglages."""


class ReglagesRefuses(ValueError):
    """Valeurs refusées : rien n'est enregistré. `raisons` dit pourquoi."""

    def __init__(self, raisons: list[str]):
        super().__init__(" ".join(raisons))
        self.raisons = raisons


@dataclass(frozen=True)
class Champ:
    chemin: str          # ex. "boosters.mon_catalogue.cartes_min"
    section: str
    groupe: str          # libellés des parents, ex. "Booster quotidien" ; vide au premier niveau
    libelle: str
    aide: str
    genre: str           # "nombre", "booleen", "texte", "choix", "liste", "garanties", "taps" ou "paliers"
    defaut: object
    decimal: bool = False
    min: float | None = None
    max: float | None = None
    choix: tuple = ()          # genre "choix" : valeurs possibles
    elements: tuple = ()       # genre "liste" : libellé de chaque élément
    lecture_seule: bool = False


@dataclass(frozen=True)
class Modification:
    """Un changement de réglage, tel qu'il est enregistré dans l'historique."""

    chemin: str
    ancienne: object
    nouvelle: object
    retour_au_defaut: bool = False
    auteur: str | None = None
    moment: datetime | None = None


@lru_cache
def charger_presentation(chemin: Path = CHEMIN_PRESENTATION) -> dict:
    return json.loads(Path(chemin).read_text(encoding="utf-8"))


def correspond(motif: str, chemin: str) -> bool:
    """`*` : un élément du chemin (ou une partie de son nom) ; `**` : n'importe quel nombre d'éléments."""
    def suite(m: list[str], c: list[str]) -> bool:
        if not m:
            return not c
        if m[0] == "**":
            return any(suite(m[1:], c[i:]) for i in range(len(c) + 1))
        return bool(c) and fnmatchcase(c[0], m[0]) and suite(m[1:], c[1:])

    return suite(motif.split("."), chemin.split("."))


def est_admin(joueur_id: str | None, admin_id: str | None) -> bool:
    """Vrai seulement si un administrateur est désigné et que c'est ce joueur."""
    return bool(admin_id) and bool(joueur_id) and str(joueur_id) == str(admin_id).strip()


def outils_de_test_visibles(mode_apercu: bool, joueur_id: str | None, admin_id: str | None) -> bool:
    """Outils de test (booster supplémentaire, écoutes simulées, XP, Vinyles) : seulement dans l'aperçu
    (secret MODE_APERCU) et, si un administrateur est désigné (secret ADMIN_JOUEUR_ID), pour lui seul.
    Sans administrateur désigné (app de test, poste local), tout visiteur de l'aperçu les voit."""
    if not mode_apercu:
        return False
    return not str(admin_id or "").strip() or est_admin(joueur_id, admin_id)


def _nom(cle: str, presentation: dict) -> str:
    return presentation["noms"].get(cle) or cle.replace("_", " ").capitalize()


def _proprietes(chemin: str, presentation: dict) -> dict:
    props = {}
    for entree in presentation["champs"]:
        if correspond(entree["motif"], chemin):
            props.update({k: v for k, v in entree.items() if k != "motif"})
    cle = chemin.split(".")[-1]
    props["libelle"] = props.get("libelle", "{nom}").replace("{nom}", _nom(cle, presentation))
    return props


def _section(chemin: str, presentation: dict) -> str:
    for section in presentation["sections"]:
        if any(correspond(motif, chemin) for motif in section["motifs"]):
            return section["titre"]
    return SECTION_AUTRES


def _est_nombre(valeur) -> bool:
    return isinstance(valeur, (int, float)) and not isinstance(valeur, bool)


def _options(source: str, reglages: dict) -> tuple:
    valeur = lire(reglages, source)
    return tuple(valeur) if isinstance(valeur, (list, dict)) else ()


def champs(defauts: dict, presentation: dict | None = None) -> list[Champ]:
    """Réglages modifiables, dans l'ordre du fichier. Un paramètre ajouté à reglages.json apparaît ici
    sans changer le code (dans « Autres » tant qu'il n'a pas de section)."""
    presentation = presentation or charger_presentation()
    resultat = []

    def parcourir(noeud: dict, prefixe: str, groupes: tuple[str, ...]) -> None:
        for cle, valeur in noeud.items():
            chemin = f"{prefixe}{cle}"
            if any(correspond(m, chemin) for m in presentation["exclus"]):
                continue
            props = _proprietes(chemin, presentation)
            if cle == TABLE_TAPS and isinstance(valeur, dict):
                genre = "taps"  # tableau raretés × taps, modifié d'un bloc (pas une liste par rareté)
            elif chemin.startswith(RACINE_STATISTIQUES + ".") and est_table_de_paliers(valeur):
                genre = "paliers"  # statistique du joueur : niveau → valeur, modifiée d'un bloc
            elif isinstance(valeur, dict):
                # Le premier niveau (« boosters », « tirage »…) est déjà dit par la section.
                parcourir(valeur, chemin + ".", groupes + ((props["libelle"],) if prefixe else ()))
                continue
            elif cle == GARANTIES and isinstance(valeur, list):
                genre = "garanties"
            elif isinstance(valeur, list) and valeur and all(_est_nombre(v) for v in valeur):
                genre = "liste"
            elif isinstance(valeur, bool):
                genre = "booleen"
            elif _est_nombre(valeur):
                genre = "nombre"
            elif isinstance(valeur, str) and "choix" in props:
                genre = "choix"
            elif isinstance(valeur, str) and props.get("texte"):
                genre = "texte"
            else:
                continue  # listes de noms, textes descriptifs : pas modifiables ici
            elements = ()
            if genre == "liste":
                noms = _options(props["elements"], defauts) if "elements" in props else ()
                elements = tuple(_nom(n, presentation) for n in noms) if len(noms) == len(valeur) else tuple(
                    f"{i + 1}" for i in range(len(valeur))
                )
            resultat.append(Champ(
                chemin=chemin,
                section=_section(chemin, presentation),
                groupe=" › ".join(groupes),
                libelle=props["libelle"],
                aide=props.get("aide", ""),
                genre=genre,
                defaut=valeur,
                decimal=bool(props.get("decimal")) or isinstance(valeur, float)
                or (genre == "liste" and any(isinstance(v, float) for v in valeur)),
                min=props.get("min"),
                max=props.get("max"),
                choix=_options(props["choix"], defauts) if genre == "choix" else (),
                elements=elements,
                lecture_seule=bool(props.get("lecture_seule")),
            ))

    parcourir(defauts, "", ())
    return resultat


def sections(liste: list[Champ], presentation: dict | None = None) -> list[tuple[str, str]]:
    """(titre, aide) des sections qui ont des champs, dans l'ordre de la présentation, « Autres » en dernier."""
    presentation = presentation or charger_presentation()
    presentes = {c.section for c in liste}
    resultat = [(s["titre"], s.get("aide", "")) for s in presentation["sections"] if s["titre"] in presentes]
    if SECTION_AUTRES in presentes:
        resultat.append((SECTION_AUTRES, "Réglages sans section : ajoutez-les à config/reglages_admin.json."))
    return resultat


def _erreur_nombre(champ: Champ, valeur, nom: str) -> str | None:
    if not _est_nombre(valeur):
        return f"{nom} : un nombre est attendu."
    if not champ.decimal and not isinstance(valeur, int):
        return f"{nom} : un nombre entier est attendu."
    if champ.min is not None and valeur < champ.min:
        return f"{nom} : {valeur:g} est sous le minimum ({champ.min:g})."
    if champ.max is not None and valeur > champ.max:
        return f"{nom} : {valeur:g} dépasse le maximum ({champ.max:g})."
    return None


def _erreurs_garanties(champ: Champ, valeur, nom: str, ordre: list[str]) -> list[str]:
    if not isinstance(valeur, list):
        return [f"{nom} : une liste de garanties est attendue."]
    erreurs = []
    if champ.min is not None and len(valeur) < champ.min:
        erreurs.append(f"{nom} : au moins {champ.min:g} garantie(s).")
    if champ.max is not None and len(valeur) > champ.max:
        erreurs.append(f"{nom} : au plus {champ.max:g} garanties.")
    for i, emplacement in enumerate(valeur, start=1):
        taux = emplacement.get("taux") if isinstance(emplacement, dict) else None
        if taux == "standard":
            continue
        if not isinstance(taux, dict) or not taux:
            erreurs.append(f"{nom}, garantie {i} : « standard » ou des taux par rareté sont attendus.")
            continue
        for rarete, t in taux.items():
            if rarete not in ordre:
                erreurs.append(f"{nom}, garantie {i} : rareté inconnue « {rarete} ».")
            elif not _est_nombre(t) or not 0 <= t <= 100:
                erreurs.append(f"{nom}, garantie {i} : le taux {_nom(rarete, charger_presentation())} est entre 0 et 100 %.")
    return erreurs


def _erreurs_taps(champ: Champ, valeur, ordre: list[str]) -> list[str]:
    """Table des taps : raretés, bornes et dernière colonne (resistance.erreurs_table), nombre de colonnes."""
    erreurs = erreurs_table(valeur, ordre, charger_presentation()["noms"])
    if isinstance(valeur, dict) and valeur:
        colonnes = max(len(ligne) if isinstance(ligne, list) else 0 for ligne in valeur.values())
        if champ.min is not None and colonnes < champ.min:
            erreurs.append(f"{champ.libelle} : au moins {champ.min:g} colonne(s) de tap.")
        if champ.max is not None and colonnes > champ.max:
            erreurs.append(f"{champ.libelle} : au plus {champ.max:g} colonnes de tap.")
    return erreurs


def _erreurs_paliers(champ: Champ, valeur, nom: str, niveau_max: int) -> list[str]:
    """Table niveau → valeur : niveaux entiers de 1 au niveau maximum, valeurs dans les bornes du champ
    (palier 1 et progression : règle de cohérence `stats_joueur.erreurs`)."""
    if not isinstance(valeur, dict) or not valeur:
        return [f"{nom} : au moins un palier (niveau → valeur) est attendu."]
    erreurs = []
    for niveau, v in valeur.items():
        if not (isinstance(niveau, str) and niveau.isdigit() and 1 <= int(niveau) <= niveau_max):
            erreurs.append(f"{nom} : « {niveau} » n'est pas un niveau entre 1 et {niveau_max}.")
        elif e := _erreur_nombre(champ, v, f"{nom} (niveau {niveau})"):
            erreurs.append(e)
    return erreurs


def erreurs_valeur(champ: Champ, valeur, reglages: dict) -> list[str]:
    """Types et bornes d'une valeur (la cohérence avec les autres réglages est vérifiée à part)."""
    nom = f"{champ.groupe} › {champ.libelle}" if champ.groupe else champ.libelle
    if champ.genre == "nombre":
        return [e] if (e := _erreur_nombre(champ, valeur, nom)) else []
    if champ.genre == "booleen":
        return [] if isinstance(valeur, bool) else [f"{nom} : oui ou non est attendu."]
    if champ.genre == "texte":
        return [] if isinstance(valeur, str) else [f"{nom} : un texte est attendu."]
    if champ.genre == "choix":
        options = _options(_proprietes(champ.chemin, charger_presentation())["choix"], reglages)
        return [] if valeur in options else [f"{nom} : « {valeur} » n'est pas un choix possible."]
    if champ.genre == "liste":
        if not isinstance(valeur, list) or len(valeur) != len(champ.defaut):
            return [f"{nom} : {len(champ.defaut)} valeurs sont attendues."]
        return [e for i, v in enumerate(valeur) if (e := _erreur_nombre(champ, v, f"{nom} ({champ.elements[i]})"))]
    if champ.genre == "taps":
        return _erreurs_taps(champ, valeur, reglages["raretes"]["ordre"])
    if champ.genre == "paliers":
        return _erreurs_paliers(champ, valeur, nom, reglages["progression"]["niveau_max"])
    return _erreurs_garanties(champ, valeur, nom, reglages["raretes"]["ordre"])


def valider(defauts: dict, modifiees: dict) -> list[str]:
    """Raisons de refuser ces valeurs modifiées (vide si elles sont acceptées)."""
    par_chemin = {c.chemin: c for c in champs(defauts)}
    raisons = [f"« {chemin} » n'est pas un réglage modifiable." for chemin in modifiees if chemin not in par_chemin]
    reglages, _ = appliquer(defauts, {k: v for k, v in modifiees.items() if k in par_chemin})
    for chemin, valeur in modifiees.items():
        if chemin in par_chemin:
            raisons += erreurs_valeur(par_chemin[chemin], valeur, reglages)
    return raisons or incoherences(reglages)


def modifications(defauts: dict, actuelles: dict, brouillon: dict) -> list[Modification]:
    """Changements réels d'un brouillon par rapport aux valeurs modifiées `actuelles`.

    Une valeur égale à celle de reglages.json devient un retour par défaut ; un brouillon qui ne
    change rien ne donne aucune modification.
    """
    resultat = []
    for chemin, nouvelle in brouillon.items():
        try:
            defaut = lire(defauts, chemin)
        except KeyError:
            defaut = None  # réglage disparu du fichier : seul un retour par défaut (suppression) a un sens
        ancienne = actuelles.get(chemin, defaut)
        retour = nouvelle == DEFAUT or nouvelle == defaut
        if retour:
            if chemin in actuelles:
                resultat.append(Modification(chemin, ancienne, defaut, retour_au_defaut=True))
        elif nouvelle != ancienne:
            resultat.append(Modification(chemin, ancienne, nouvelle))
    return resultat


def apres(actuelles: dict, liste: list[Modification]) -> dict:
    """Valeurs modifiées une fois `liste` appliquée."""
    resultat = dict(actuelles)
    for m in liste:
        if m.retour_au_defaut:
            resultat.pop(m.chemin, None)
        else:
            resultat[m.chemin] = m.nouvelle
    return resultat


def enregistrer(
    depot, joueur_id: str | None, admin_id: str | None, brouillon: dict, defauts: dict, moment: datetime
) -> list[Modification]:
    """Enregistre le brouillon de l'administrateur, avec son historique. Rend les modifications faites.

    Lève AccesRefuse pour tout autre joueur, ReglagesRefuses si une valeur est refusée : rien n'est écrit.
    """
    if not est_admin(joueur_id, admin_id):
        raise AccesRefuse("Seul l'administrateur peut modifier les réglages du jeu.")
    actuelles = depot.reglages_modifies()
    liste = modifications(defauts, actuelles, brouillon)
    if not liste:
        return []
    connus = {c.chemin for c in champs(defauts)}
    # Les valeurs déjà enregistrées mais disparues du fichier sont ignorées (effectifs les ignore aussi).
    resultat = {k: v for k, v in apres(actuelles, liste).items() if k in connus}
    inconnus = [m.chemin for m in liste if not m.retour_au_defaut and m.chemin not in connus]
    raisons = [f"« {c} » n'est pas un réglage modifiable." for c in inconnus] or valider(defauts, resultat)
    if raisons:
        raise ReglagesRefuses(raisons)
    depot.modifier_reglages(joueur_id, liste, moment)
    return liste
