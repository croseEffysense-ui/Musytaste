"""Règles de cohérence des réglages : vérifiées par les tests sur `config/reglages.json`, et avant
chaque enregistrement depuis l'écran d'administration.

Chaque règle rend la liste de ses problèmes, en français (vide si tout va bien).
`incoherences` les applique toutes.
"""

import re

TOLERANCE = 1e-6  # écart toléré sur un total de 100 % (taux décimaux)
BOOSTERS_DU_JOUR = ("mon_catalogue", "catalogue_commun")  # les mêmes que jeu.TYPES_QUOTIDIENS
BOOSTERS_SANS_VINYLES = ("demo",)  # le booster de démo ne rapporte rien


def _pct(valeur: float) -> str:
    return f"{valeur:g} %"


def _total_a_100(taux: dict, nom: str, ordre: list[str]) -> list[str]:
    problemes = []
    if inconnues := [r for r in taux if r not in ordre]:
        problemes.append(f"{nom} : rareté inconnue ({', '.join(inconnues)}).")
    if any(t < 0 for t in taux.values()):
        problemes.append(f"{nom} : un taux est négatif.")
    total = sum(taux.values())
    if abs(total - 100) > TOLERANCE:
        problemes.append(f"{nom} : les taux totalisent {_pct(total)} au lieu de 100 %.")
    return problemes


def taux_a_100(r: dict) -> list[str]:
    """Taux standard, taux de chaque garantie et rareté à la création : 100 % chacun."""
    ordre = r["raretes"]["ordre"]
    problemes = _total_a_100(r["raretes"]["taux_standard"], "Taux standard", ordre)
    for type_booster, booster in r["boosters"].items():
        for i, garantie in enumerate(booster["garanties"], start=1):
            taux = garantie.get("taux")
            if taux == "standard":
                continue
            if not isinstance(taux, dict) or not taux:
                problemes.append(f"Booster {type_booster}, garantie {i} : taux absents.")
                continue
            problemes += _total_a_100(taux, f"Booster {type_booster}, garantie {i}", ordre)
    for categorie, poids in r["catalogue"]["rarete_creation"].items():
        problemes += _total_a_100(poids, f"Rareté à la création ({categorie})", ordre)
    return problemes


def cartes_des_boosters(r: dict) -> list[str]:
    """Chaque booster a de la place pour ses garanties : la démo à son nombre fixe de cartes, les autres à
    chaque palier de leur statistique `cartes_par_booster`."""
    from musytaste.stats_joueur import StatistiqueInconnue, paliers  # import local : pas de dépendance circulaire

    problemes = []
    for type_booster, booster in r["boosters"].items():
        garanties = len(booster["garanties"])
        if type_booster == "demo":
            valeurs = [booster["cartes"]]
        else:
            try:
                valeurs = [v for _, v in paliers(f"cartes_par_booster.{type_booster}", r)]
            except StatistiqueInconnue:
                problemes.append(f"Booster {type_booster} : il lui faut une statistique « cartes par booster ».")
                continue
        if any(not isinstance(v, int) or v < max(1, garanties) for v in valeurs):
            problemes.append(
                f"Booster {type_booster} : il faut au moins {max(1, garanties)} carte(s) (une par garantie, au moins une)."
            )
    return problemes


def statistiques_du_joueur(r: dict) -> list[str]:
    """Statistiques du joueur (section 6.6) : voir `stats_joueur.erreurs`."""
    from musytaste.stats_joueur import erreurs

    return erreurs(r)


def reserves_de_tirage(r: dict) -> list[str]:
    """Les réserves totalisent 100 % et la part Écoute ami reste supérieure à la part Découverte."""
    reserves = r["tirage"]["reserves"]
    problemes = []
    if abs(sum(reserves.values()) - 100) > TOLERANCE:
        problemes.append(f"Réserves de tirage : elles totalisent {_pct(sum(reserves.values()))} au lieu de 100 %.")
    if reserves["ecoute_ami"] <= reserves["decouverte"]:
        problemes.append(
            f"Réserves de tirage : la part Écoute ami ({_pct(reserves['ecoute_ami'])}) doit rester supérieure "
            f"à la part Découverte ({_pct(reserves['decouverte'])})."
        )
    return problemes


def maitrise(r: dict) -> list[str]:
    """Multiplicateurs : un par rareté, 1 pour la première, croissants. Seuils : un par palier, de 0, croissants."""
    conf, problemes = r["maitrise"], []
    multiplicateurs = conf["multiplicateur_rarete"]
    valeurs = list(multiplicateurs.values())
    if list(multiplicateurs) != r["raretes"]["ordre"]:
        problemes.append("Maîtrise : il faut un multiplicateur par rareté, dans l'ordre des raretés.")
    elif valeurs[0] != 1 or not all(a < b for a, b in zip(valeurs, valeurs[1:])):
        problemes.append("Maîtrise : les multiplicateurs de rareté commencent à 1 et augmentent avec la rareté.")
    for categorie, seuils in conf["seuils"].items():
        if len(seuils) != len(conf["paliers"]):
            problemes.append(f"Seuils de maîtrise ({categorie}) : il faut un seuil par palier.")
        elif seuils[0] != 0 or not all(a < b for a, b in zip(seuils, seuils[1:])):
            problemes.append(f"Seuils de maîtrise ({categorie}) : ils commencent à 0 et augmentent d'un palier à l'autre.")
    return problemes


def xp(r: dict) -> list[str]:
    """Gains d'XP : un par rareté et par palier (sauf le premier) ; plafond égal au plein rendement d'écoute."""
    conf, problemes = r["progression"]["xp"], []
    if list(conf["nouvelle_carte"]) != r["raretes"]["ordre"]:
        problemes.append("XP : il faut un gain de nouvelle carte par rareté.")
    if list(conf["palier_maitrise"]) != r["maitrise"]["paliers"][1:]:
        problemes.append("XP : il faut un gain par palier de maîtrise (sauf le premier).")
    par_jour = r["progression"].get("statistiques", {}).get("boosters_par_jour", {}).get("ecoute", {})
    if isinstance(par_jour, dict) and "1" in par_jour and conf["booster_ecoute_max_par_jour"] > par_jour["1"]:
        problemes.append(
            "XP : les boosters d'écoute qui rapportent de l'XP par jour ne dépassent pas les boosters d'écoute "
            "gagnés par jour au niveau 1 (boosters_par_jour.ecoute)."
        )
    if conf["set_complete_min"] > conf["set_complete_max"]:
        problemes.append("XP : le gain minimum d'un set complété dépasse le maximum.")
    if conf["serie_bonus_pct_par_jour"] > conf["serie_bonus_pct_max"]:
        problemes.append("XP : le bonus de série par jour dépasse son maximum.")
    if r["progression"]["niveau_max"] < 1:
        problemes.append("Niveaux : le niveau maximum doit être au moins 1.")
    return problemes


def vinyles(r: dict) -> list[str]:
    """Un doublon rapporte moins que le coût de fabrication ; chaque type de booster a un bonus valide."""
    raretes, problemes = r["raretes"], []
    ordre = raretes["ordre"]
    if not list(raretes["vinyles_doublon"]) == ordre == list(raretes["cout_fabrication"]):
        problemes.append("Vinyles : il faut une valeur de doublon et un coût de fabrication par rareté.")
    else:
        for rarete in ordre:
            if not 0 < raretes["vinyles_doublon"][rarete] < raretes["cout_fabrication"][rarete]:
                problemes.append(f"Vinyles ({rarete}) : un doublon rapporte plus de 0 et moins que le coût de fabrication.")
    for type_booster in r["boosters"]:
        if type_booster in BOOSTERS_SANS_VINYLES:
            continue
        conf = r["vinyles"]["bonus_booster"].get(type_booster)
        if conf is None:
            problemes.append(f"Vinyles : le booster {type_booster} n'a pas de bonus.")
            continue
        if not 0 <= conf["probabilite_pct"] <= 100:
            problemes.append(f"Vinyles ({type_booster}) : la probabilité de bonus est entre 0 et 100 %.")
        if not conf["montants"] or not all(int(m) > 0 and p > 0 for m, p in conf["montants"].items()):
            problemes.append(f"Vinyles ({type_booster}) : les montants et leurs poids sont positifs.")
        if not conf.get("minimum", 0) >= 1:
            problemes.append(f"Vinyles ({type_booster}) : un booster rapporte toujours au moins 1 Vinyle (minimum).")
    return problemes


def boosters_du_jour(r: dict) -> list[str]:
    """Les deux boosters horaires existent ; « Mon catalogue » demande au moins une carte écoutée ;
    le nombre de stickers de chaque booster est positif ou nul."""
    problemes = [f"Booster {t} : absent des réglages." for t in BOOSTERS_DU_JOUR if t not in r["boosters"]]
    if "mon_catalogue" in r["boosters"] and r["boosters"]["mon_catalogue"].get("cartes_min", 0) < 1:
        problemes.append("Booster mon_catalogue : il faut au moins 1 carte écoutée pour l'ouvrir.")
    for type_booster, booster in r["boosters"].items():
        if booster.get("stickers", 0) < 0:
            problemes.append(f"Booster {type_booster} : le nombre de stickers est positif ou nul.")
    return problemes


def recharge_des_boosters_du_jour(r: dict) -> list[str]:
    """Recharge des boosters horaires : un diviseur de 24 heures à chaque palier (créneaux alignés sur minuit)."""
    paliers = r["progression"].get("statistiques", {}).get("recharge", {}).get("boosters_du_jour")
    if not isinstance(paliers, dict):
        return ["Statistiques du joueur : la recharge des boosters horaires (recharge.boosters_du_jour) manque."]
    return [f"Recharge des boosters horaires au niveau {n} : {v} h ne divise pas 24 h (1, 2, 3, 4, 6, 8, 12 ou 24)."
            for n, v in paliers.items() if not (isinstance(v, int) and v >= 1 and 24 % v == 0)]


def boosters_d_ecoute(r: dict) -> list[str]:
    """Statistiques du booster d'écoute présentes ; chaque confiance dit si ses minutes comptent."""
    stats, problemes = r["progression"].get("statistiques", {}), []
    for groupe in ("cartes_par_booster", "recharge", "reserve", "boosters_par_jour"):
        if not isinstance(stats.get(groupe, {}).get("ecoute"), dict):
            problemes.append(f"Booster d'écoute : la statistique {groupe}.ecoute manque.")
    for nom, conf in r["anti_triche"]["confiance"].items():
        if not isinstance(conf.get("compte_pour_booster_ecoute"), bool):
            problemes.append(f"Confiance « {nom} » : il faut dire si ses minutes comptent pour le booster d'écoute (oui / non).")
    return problemes


def tirage(r: dict) -> list[str]:
    """Usure, pitié et repli renvoient à des valeurs possibles."""
    conf, problemes = r["tirage"], []
    if not 0 <= conf["usure"]["plancher"] <= 1:
        problemes.append("Usure : le plancher est entre 0 et 1.")
    if conf["usure"]["demi_vie_tirages"] <= 0:
        problemes.append("Usure : la demi-vie doit être positive.")
    if conf["pitie"]["pas_pct"] > conf["pitie"]["max_pct"]:
        problemes.append("Pitié : le pas dépasse le maximum.")
    if conf["pitie"]["rarete_visee"] not in r["raretes"]["ordre"]:
        problemes.append("Pitié : la rareté visée doit être une rareté du jeu.")
    if conf["sans_ami_vers"] not in conf["reserves"]:
        problemes.append("Tirage : la réserve de repli sans ami doit être une réserve de tirage.")
    if r["maitrise"]["pre_maitrise_plafond"] not in r["maitrise"]["paliers"]:
        problemes.append("Pré-maîtrise : le plafond doit être un palier de maîtrise.")
    return problemes


def pseudo(r: dict) -> list[str]:
    """Longueurs cohérentes, caractères autorisés lisibles, pseudo par défaut lui-même valide."""
    from musytaste.pseudo import erreur  # import local : pseudo.py ne dépend pas de ce module

    conf, problemes = r["joueurs"]["pseudo"], []
    if not 1 <= conf["longueur_min"] <= conf["longueur_max"]:
        return ["Pseudo : la longueur minimale est au moins 1 et ne dépasse pas la longueur maximale."]
    try:
        re.compile(f"[{conf['caracteres_autorises']}]+")
    except re.error:
        return ["Pseudo : la liste des caractères autorisés n'est pas lisible (expression régulière)."]
    if raison := erreur(conf["par_defaut"], r):
        problemes.append(f"Pseudo par défaut refusé par ses propres règles : {raison}")
    return problemes


def cartes_resistantes(r: dict) -> list[str]:
    """Table des taps (section 4.5) : chaque rareté, même nombre de colonnes, 0 à 100 %, la dernière à 100 %."""
    from musytaste.resistance import erreurs_table  # import local : resistance dépend du catalogue

    return erreurs_table(r["ouverture"]["taps_pour_retourner"], r["raretes"]["ordre"])


def deblocages(r: dict) -> list[str]:
    """Table des déblocages (section 6.3) : chaque niveau requis est un entier entre 1 et le niveau maximum."""
    maximum = r["progression"]["niveau_max"]
    return [
        f"Déblocages : le niveau de « {fonction} » ({niveau}) doit être un entier entre 1 et le niveau maximum ({maximum})."
        for fonction, niveau in r["progression"]["deblocages"].items()
        if not isinstance(niveau, int) or isinstance(niveau, bool) or not 1 <= niveau <= maximum
    ]


def parcours(r: dict) -> list[str]:
    """Parcours d'arrivée : l'XP de tutoriel fait atteindre le niveau du booster horaire (le joueur n'a
    pas encore d'XP à ce moment), et le jeu de démo existe."""
    from musytaste.deblocages import niveau_requis  # imports locaux : ces modules ne dépendent pas de celui-ci
    from musytaste.progression import xp_pour_niveau

    prog, conf, problemes = r["progression"], r["parcours"], []
    niveau = niveau_requis("booster_quotidien", r)
    if not 1 <= niveau <= prog["niveau_max"]:
        return ["Parcours : le niveau du booster horaire est entre 1 et le niveau maximum."]
    if prog["xp"]["tutoriel"] < xp_pour_niveau(niveau, r):
        problemes.append(
            f"Parcours : l'XP de tutoriel ({prog['xp']['tutoriel']}) ne suffit pas pour atteindre le niveau "
            f"{niveau} du booster horaire ({xp_pour_niveau(niveau, r)} XP)."
        )
    par_rarete = conf["demo"]["cartes_par_rarete"]
    if list(par_rarete) != r["raretes"]["ordre"] or any(n < 0 for n in par_rarete.values()):
        problemes.append("Parcours : il faut un nombre de cartes de démo (0 ou plus) par rareté.")
    elif sum(par_rarete.values()) < max(1, len(conf["exemples_progression_pct"])):
        problemes.append("Parcours : le jeu de démo a moins de cartes que de cartes d'exemple.")
    if conf["demo"]["artistes"] < 1:
        problemes.append("Parcours : le jeu de démo a au moins un artiste.")
    if not all(0 < p <= 100 for p in conf["exemples_progression_pct"]):
        problemes.append("Parcours : la jauge d'une carte d'exemple est entre 1 et 100 %.")
    exemple = conf["carte_exemple"]
    if (exemple["categorie"] not in r["categories"] or exemple["rarete"] not in r["raretes"]["ordre"]
            or exemple["palier"] not in r["maitrise"]["paliers"] or not 0 <= exemple["part_vers_suivant_pct"] <= 100):
        problemes.append("Parcours : la carte annotée doit avoir une catégorie, une rareté et un palier du jeu.")
    return problemes


REGLES = (taux_a_100, cartes_des_boosters, statistiques_du_joueur, recharge_des_boosters_du_jour, reserves_de_tirage, maitrise, xp, vinyles,
          boosters_du_jour, boosters_d_ecoute, tirage, pseudo, deblocages, parcours, cartes_resistantes)


def incoherences(reglages: dict) -> list[str]:
    """Problèmes de cohérence de tous les réglages ; une structure abîmée est signalée, pas levée."""
    problemes = []
    for regle in REGLES:
        try:
            problemes += regle(reglages)
        except (KeyError, TypeError, ValueError, IndexError, AttributeError) as erreur:
            problemes.append(f"Réglages mal formés ({regle.__name__}) : {type(erreur).__name__} {erreur}.")
    return problemes
