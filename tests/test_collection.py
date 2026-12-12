"""Écran Collection : cartes possédées et cartes inconnues masquées (section 2.3 du document de conception)."""

import random
from dataclasses import fields
from datetime import datetime, timedelta, timezone

import pytest

from interface import carte_inconnue_html
from musytaste.catalogue import Carte, Entite, cartes, lot_depuis_ecoutes
from musytaste.collection import (
    MASQUE,
    TOUS,
    TOUTES,
    Compteurs,
    Phares,
    choix_valide,
    compter,
    filtrer,
    inconnues,
    liees_pour_joueur,
    masquer,
    options_palier,
    options_rarete,
    options_type,
    palier_des_points,
    palier_du_nom,
    paliers_atteints,
    phares_des_artistes,
    possedees,
    pourcentage,
)
from musytaste.ecoutes import AlbumSource, ArtisteSource, Ecoute, EcouteHistorique, MorceauSource
from musytaste.maitrise import Maitrise, calculer, plafond_pre_maitrise
from musytaste.reglages import charger

REGLAGES = charger()
DEBUT = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)

ARTISTE = ArtisteSource("sim:artist:secret", "Nom Secret Artiste")
ALBUM = AlbumSource("sim:album:secret", "Nom Secret Album", (ARTISTE,))
MORCEAU = MorceauSource("sim:track:secret", "Nom Secret Morceau", 200_000, (ARTISTE,))
NOMS_SECRETS = ("Nom Secret", "sim:", "secret")


def ecoutes(n: int) -> list[Ecoute]:
    return [Ecoute(MORCEAU, ALBUM, DEBUT + timedelta(minutes=5 * i), 150.0, "simulation", "haute") for i in range(n)]


def catalogue_et_maitrises(n_ecoutes: int, obtentions: dict | None = None):
    entites = lot_depuis_ecoutes(ecoutes(n_ecoutes), REGLAGES, random.Random(0))  # mêmes raretés à chaque appel
    historique = [EcouteHistorique.depuis(e) for e in ecoutes(n_ecoutes)]
    return cartes(entites, REGLAGES), calculer(historique, entites, obtentions or {}, REGLAGES)


def carte(id_: str, rarete: str = "commune", nom: str = "Nom") -> Carte:
    return Carte(id_, nom, "morceau", "Morceau", rarete, "Artiste", "Album")


def pre(points: int) -> Maitrise:
    return Maitrise(points, None, None, None, en_attente=points)


def test_carte_sans_points_absente_des_inconnues():
    du_jeu = [carte("morceau:a"), carte("morceau:b")]
    choisies = inconnues(du_jeu, {}, {"morceau:a": pre(3), "morceau:b": pre(0)}, REGLAGES, "x-")
    assert [i.carte_id for i in choisies] == ["morceau:a"]
    assert inconnues(du_jeu, {}, {}, REGLAGES, "x-") == []


def test_carte_possedee_jamais_dans_les_inconnues():
    du_jeu, maitrises = catalogue_et_maitrises(3)
    tout = {c.id: 1 for c in du_jeu}
    assert inconnues(du_jeu, tout, maitrises, REGLAGES, "x-") == []
    assert {c.id for c in possedees(du_jeu, tout, REGLAGES)} == set(tout)


def test_aucun_vrai_nom_dans_une_carte_masquee():
    du_jeu, maitrises = catalogue_et_maitrises(3)
    choisies = inconnues(du_jeu, {}, maitrises, REGLAGES, "inconnue-")
    assert {i.carte.categorie for i in choisies} == {"artiste", "album", "morceau"}
    for inconnue in choisies:
        masquee = inconnue.carte
        textes = [str(getattr(masquee, f.name)) for f in fields(masquee)] + [carte_inconnue_html(inconnue, REGLAGES)]
        for texte in textes:
            assert not any(secret in texte for secret in NOMS_SECRETS), texte
        assert masquee.nom == MASQUE
        assert "title=" not in carte_inconnue_html(inconnue, REGLAGES)  # pas d'info-bulle


def test_album_et_artiste_masques_seulement_s_ils_existent():
    masquee = masquer(carte("morceau:a"), "k")
    assert (masquee.nom, masquee.sous_titre, masquee.album) == (MASQUE, MASQUE, MASQUE)
    artiste = masquer(Carte("artiste:a", "Nom", "artiste", "Artiste", "rare"), "k")
    assert (artiste.sous_titre, artiste.album) == ("", "")


def test_rarete_et_categorie_conservees():
    originale = carte("morceau:a", "epique")
    masquee = masquer(originale, "k")
    assert (masquee.categorie, masquee.categorie_label, masquee.rarete) == ("morceau", "Morceau", "epique")
    assert masquee.id == "k" and masquee.tirages == 0


def test_passage_dans_possedees_a_l_obtention_avec_la_pre_maitrise():
    du_jeu, avant = catalogue_et_maitrises(30)
    morceau = next(c for c in du_jeu if c.categorie == "morceau")
    assert morceau.id in {i.carte_id for i in inconnues(du_jeu, {}, avant, REGLAGES, "x-")}

    obtenue_le = DEBUT + timedelta(days=1)  # après toutes les écoutes
    _, apres = catalogue_et_maitrises(30, {morceau.id: obtenue_le})
    exemplaires = {morceau.id: 1}
    assert morceau.id not in {i.carte_id for i in inconnues(du_jeu, exemplaires, apres, REGLAGES, "x-")}
    assert morceau in possedees(du_jeu, exemplaires, REGLAGES)
    plafond = plafond_pre_maitrise("morceau", morceau.rarete, REGLAGES)
    assert apres[morceau.id].obtenue
    assert apres[morceau.id].points == min(avant[morceau.id].en_attente, plafond)


def test_tri_par_points_puis_rarete_jamais_par_nom():
    du_jeu = [
        carte("morceau:a", "commune", "A"),
        carte("morceau:b", "legendaire", "B"),
        carte("morceau:c", "commune", "C"),
        carte("morceau:d", "rare", "D"),
    ]
    maitrises = {"morceau:a": pre(2), "morceau:b": pre(2), "morceau:c": pre(9), "morceau:d": pre(2)}
    ordre = [i.carte_id for i in inconnues(du_jeu, {}, maitrises, REGLAGES, "x-")]
    assert ordre == ["morceau:c", "morceau:b", "morceau:d", "morceau:a"]


def test_jauge_bornee_et_pleine_au_plafond():
    c = carte("morceau:a", "commune")
    plafond = plafond_pre_maitrise("morceau", "commune", REGLAGES)
    for points, attendu in ((1, 1 / plafond), (plafond, 1.0)):
        m = Maitrise(min(points, plafond), None, None, None, en_attente=points)
        assert inconnues([c], {}, {c.id: m}, REGLAGES, "x-")[0].progression == attendu
    au_dela = Maitrise(plafond, None, None, None, en_attente=plafond * 5)
    assert inconnues([c], {}, {c.id: au_dela}, REGLAGES, "x-")[0].progression == 1.0


def test_jauge_d_une_carte_inconnue_en_pourcentage_sans_nombre_de_points():
    c = carte("morceau:a")
    inconnue = inconnues([c], {}, {c.id: pre(1)}, REGLAGES, "x-")[0]  # 1 pt sur 20 : jauge au minimum
    code = carte_inconnue_html(inconnue, REGLAGES)
    # Largeur par dixièmes ; le texte est la part du plafond déjà atteinte, jamais un nombre de points.
    assert 'class="mt-jauge"' in code and "pts" not in code and "⏳" not in code
    assert "width:10%" in code and "5\u202f%" in code


def test_pourcentage_de_la_jauge():
    assert pourcentage(0) == 0
    assert pourcentage(0.001) == 1    # jamais 0 % dès le premier point
    assert pourcentage(0.456) == 46
    assert pourcentage(0.999) == 99   # 100 % seulement au plafond
    assert pourcentage(1.0) == 100


# --- Palier : couleur du nom et des points ---


def obtenue(palier: str, points: int = 0) -> Maitrise:
    paliers = REGLAGES["maitrise"]["paliers"]
    rang = paliers.index(palier)
    suivant = paliers[rang + 1] if rang + 1 < len(paliers) else None
    return Maitrise(points, palier, 999 if suivant else None, suivant)


def test_couleur_du_nom_selon_le_palier():
    assert palier_du_nom(None) is None                # sans palier
    assert palier_du_nom(pre(12)) is None             # pas encore obtenue, même avec des points
    for palier in REGLAGES["maitrise"]["paliers"]:
        assert palier_du_nom(obtenue(palier)) == palier


def test_couleur_des_points_celle_du_palier_suivant():
    paliers = REGLAGES["maitrise"]["paliers"]
    # Pas encore obtenue : vers Bronze (Vierge est donné à l'obtention).
    assert palier_des_points(None, REGLAGES) == paliers[1] == "bronze"
    assert palier_des_points(pre(12), REGLAGES) == "bronze"
    for rang, palier in enumerate(paliers[:-1]):
        assert palier_des_points(obtenue(palier), REGLAGES) == paliers[rang + 1]
    assert palier_des_points(obtenue(paliers[-1]), REGLAGES) == paliers[-1]  # maximum : Holo


def test_couleur_du_nom_et_des_points_sur_la_carte():
    from interface import GRIS_BLANC, carte_html

    paliers = REGLAGES["maitrise"]["paliers"]
    assert paliers[0] == GRIS_BLANC == "vierge"  # premier palier, gris-blanc
    c = carte("morceau:a")
    sans = carte_html(c, possedee=False)
    assert f'class="mt-nom mt-p-{GRIS_BLANC}"' in sans and "mt-jauge" not in sans  # pas obtenue : gris-blanc
    for rang, palier in enumerate(paliers):
        code = carte_html(c, maitrise=obtenue(palier, 15), progression=0.456, reglages=REGLAGES)
        vise = paliers[min(rang + 1, len(paliers) - 1)]
        assert f'class="mt-nom mt-p-{palier}"' in code
        assert f'<b class="mt-p-{vise}">46 %</b>' in code and "pts" not in code  # pourcentage, pas de points
    assert ">100 %<" in carte_html(c, maitrise=obtenue(paliers[-1], 12_345), progression=1, reglages=REGLAGES)


def test_cles_opaques_uniques():
    du_jeu, maitrises = catalogue_et_maitrises(3)
    cles = [i.carte.id for i in inconnues(du_jeu, {}, maitrises, REGLAGES, "inconnue-artiste-")]
    assert len(set(cles)) == len(cles)
    assert all(cle.startswith("inconnue-artiste-") for cle in cles)


def test_cartes_liees_non_possedees_masquees_apres_celles_du_joueur():
    a_lui, autre_sans_points, autre_avec_points = carte("morceau:a"), carte("morceau:b"), carte("morceau:c")
    miennes, masquees = liees_pour_joueur(
        [autre_sans_points, a_lui, autre_avec_points], {"morceau:a": 1}, {"morceau:c": pre(4)}, REGLAGES, "liee-"
    )
    assert miennes == [a_lui]
    assert [m.carte_id for m in masquees] == ["morceau:c", "morceau:b"]
    assert all(m.carte.nom == MASQUE for m in masquees)
    assert [m.progression > 0 for m in masquees] == [True, False]


def test_carte_absente_de_la_collection_avec_pre_maitrise_reste_inconnue_meme_si_une_autre_l_est():
    # Garde-fou : obtenir une carte ne fait pas basculer une autre carte inconnue.
    du_jeu = [carte("morceau:a"), carte("morceau:b")]
    maitrises = {"morceau:a": pre(1), "morceau:b": pre(1)}
    restantes = inconnues(du_jeu, {"morceau:a": 1}, maitrises, REGLAGES, "x-")
    assert [i.carte_id for i in restantes] == ["morceau:b"]
    assert possedees(du_jeu, {"morceau:a": 1}, REGLAGES) == [du_jeu[0]]


def test_jauge_de_maitrise_d_une_carte_possedee():
    from musytaste.collection import progression_maitrise

    assert progression_maitrise(None) == 0.0
    assert progression_maitrise(pre(5)) == 0.0  # pas encore obtenue : c'est la pré-maîtrise qui compte
    assert progression_maitrise(Maitrise(10, "argent", 40, "or")) == 0.25
    assert progression_maitrise(Maitrise(500, "holo", None, None)) == 1.0  # dernier palier


def test_meme_jauge_pour_une_carte_possedee_et_une_carte_a_obtenir():
    from interface import carte_html, jauge_html

    c = carte("morceau:a")
    possedee = carte_html(c, maitrise=Maitrise(10, "argent", 20, "or"), progression=0.5, reglages=REGLAGES)
    a_obtenir = carte_inconnue_html(inconnues([c], {}, {c.id: pre(10)}, REGLAGES, "x-")[0], REGLAGES)
    assert jauge_html(0.5, "50 %", "or") in possedee  # vers le palier suivant, dans sa couleur
    assert jauge_html(0.5, "50\u202f%", "bronze") in a_obtenir  # part du plafond (10 pts sur 20)


# --- Filtres Type et Rareté (écran Collection) ---


def cartes_variees() -> list[Carte]:
    """Une carte de chaque type pour chaque rareté, plus un deuxième album épique."""
    cartes_du_jeu = [
        Carte(f"{categorie}:{rarete}", f"{categorie} {rarete}", categorie, categorie.title(), rarete, "", "")
        for categorie in ("artiste", "album", "morceau")
        for rarete in REGLAGES["raretes"]["ordre"]
    ]
    return cartes_du_jeu + [Carte("album:epique-2", "album 2", "album", "Album", "epique", "", "")]


def test_filtres_tous_et_toutes_gardent_tout_le_catalogue():
    du_jeu = cartes_variees()
    assert filtrer(du_jeu, TOUS, TOUTES, REGLAGES) == du_jeu


@pytest.mark.parametrize("type_carte", ["artiste", "album", "morceau"])
def test_filtre_type_seul(type_carte):
    choisies = filtrer(cartes_variees(), type_carte, TOUTES, REGLAGES)
    assert choisies and all(c.categorie == type_carte for c in choisies)
    assert len(choisies) == sum(c.categorie == type_carte for c in cartes_variees())


def test_filtre_rarete_seul():
    choisies = filtrer(cartes_variees(), TOUS, "epique", REGLAGES)
    assert {c.categorie for c in choisies} == {"artiste", "album", "morceau"}
    assert all(c.rarete == "epique" for c in choisies)


def test_filtres_type_et_rarete_se_combinent():
    choisies = filtrer(cartes_variees(), "album", "epique", REGLAGES)
    assert [c.id for c in choisies] == ["album:epique", "album:epique-2"]


def test_filtres_sans_resultat():
    assert filtrer([carte("morceau:a", "commune")], "artiste", "commune", REGLAGES) == []
    assert filtrer([carte("morceau:a", "commune")], "morceau", "legendaire", REGLAGES) == []


def test_filtre_inconnu_refuse():
    with pytest.raises(ValueError):
        filtrer(cartes_variees(), "label", TOUTES, REGLAGES)
    with pytest.raises(ValueError):
        filtrer(cartes_variees(), TOUS, "mythique", REGLAGES)
    with pytest.raises(ValueError):
        filtrer(cartes_variees(), TOUS, TOUTES, REGLAGES, "diamant", {})


def test_options_des_filtres():
    assert options_type() == [TOUS, "artiste", "album", "morceau"]
    assert options_rarete(REGLAGES) == [TOUTES, *REGLAGES["raretes"]["ordre"]]
    assert options_palier(REGLAGES) == [TOUS, *REGLAGES["maitrise"]["paliers"]]


def test_compteurs_suivent_les_filtres():
    du_jeu = cartes_variees()
    a_moi = {"album:epique": 1, "album:commune": 3, "morceau:epique": 1, "carte:hors-catalogue": 1}
    assert compter(du_jeu, a_moi, TOUS, TOUTES, REGLAGES) == Compteurs(3, len(du_jeu))
    assert compter(du_jeu, a_moi, "album", TOUTES, REGLAGES) == Compteurs(2, len(REGLAGES["raretes"]["ordre"]) + 1)
    assert compter(du_jeu, a_moi, "album", "epique", REGLAGES) == Compteurs(1, 2)
    assert compter(du_jeu, a_moi, TOUS, "epique", REGLAGES) == Compteurs(2, 4)
    assert compter(du_jeu, a_moi, "artiste", "epique", REGLAGES) == Compteurs(0, 1)


def test_compteurs_par_type_et_par_rarete_font_le_total():
    du_jeu = cartes_variees()
    a_moi = {c.id: 1 for c in du_jeu[::2]}
    tout = compter(du_jeu, a_moi, TOUS, TOUTES, REGLAGES)
    for options, filtre in ((options_type()[1:], lambda o: (o, TOUTES)), (options_rarete(REGLAGES)[1:], lambda o: (TOUS, o))):
        parts = [compter(du_jeu, a_moi, *filtre(o), REGLAGES) for o in options]
        assert sum(p.possedees for p in parts) == tout.possedees
        assert sum(p.total for p in parts) == tout.total
        assert all(p.possedees <= p.total for p in parts)


# --- Filtre Palier (troisième ligne de boutons de « Ma collection ») ---

PALIERS = REGLAGES["maitrise"]["paliers"]


def au_palier(palier: str) -> Maitrise:
    return Maitrise(1, palier, None, None)


def collection_avec_paliers() -> tuple[list[Carte], dict[str, int], dict[str, str]]:
    """Catalogue varié ; le joueur possède une carte sur deux, chacune à un palier (tour à tour), sauf
    « album:commune », possédée sans aucun point (pas de maîtrise calculée : premier palier)."""
    du_jeu = cartes_variees()
    a_moi = {c.id: 1 for c in du_jeu[::2]} | {"album:commune": 2}
    maitrises = {carte_id: au_palier(PALIERS[i % len(PALIERS)]) for i, carte_id in enumerate(a_moi)}
    del maitrises["album:commune"]
    maitrises["morceau:epique"] = pre(5)  # non possédée, avec des points : n'a pas de palier
    return du_jeu, a_moi, paliers_atteints(a_moi, maitrises, REGLAGES)


def test_paliers_atteints_des_cartes_possedees_seulement():
    du_jeu, a_moi, paliers = collection_avec_paliers()
    assert set(paliers) == set(a_moi)  # une carte non possédée n'a pas de palier
    assert paliers["album:commune"] == PALIERS[0]  # possédée sans point : Vierge
    assert "morceau:epique" not in paliers


@pytest.mark.parametrize("palier", PALIERS)
def test_filtre_palier_seul(palier):
    du_jeu, a_moi, paliers = collection_avec_paliers()
    choisies = filtrer(du_jeu, TOUS, TOUTES, REGLAGES, palier, paliers)
    assert [c.id for c in choisies] == [c.id for c in du_jeu if paliers.get(c.id) == palier]
    assert all(c.id in a_moi for c in choisies)  # jamais une carte non possédée


def test_filtre_palier_ne_garde_aucune_carte_non_possedee():
    du_jeu, _, _ = collection_avec_paliers()
    for palier in PALIERS:
        assert filtrer(du_jeu, TOUS, TOUTES, REGLAGES, palier, {}) == []
        assert filtrer(du_jeu, TOUS, TOUTES, REGLAGES, palier) == []


def test_trois_filtres_combines():
    """Album + Épique + Or : les albums épiques au palier Or, et rien d'autre."""
    du_jeu = cartes_variees()
    paliers = {"album:epique": "or", "album:epique-2": "argent", "morceau:epique": "or", "album:rare": "or"}
    assert [c.id for c in filtrer(du_jeu, "album", "epique", REGLAGES, "or", paliers)] == ["album:epique"]
    assert [c.id for c in filtrer(du_jeu, "album", "epique", REGLAGES, "argent", paliers)] == ["album:epique-2"]
    assert filtrer(du_jeu, "artiste", "epique", REGLAGES, "or", paliers) == []


def test_tous_sur_chaque_ligne_ne_filtre_rien():
    """« Tous » sur une ligne : le résultat des deux autres lignes seules."""
    du_jeu, _, paliers = collection_avec_paliers()
    assert filtrer(du_jeu, TOUS, TOUTES, REGLAGES, TOUS, paliers) == du_jeu
    assert filtrer(du_jeu, TOUS, "epique", REGLAGES, "or", paliers) == [
        c for c in du_jeu if c.rarete == "epique" and paliers.get(c.id) == "or"
    ]
    assert filtrer(du_jeu, "album", TOUTES, REGLAGES, "or", paliers) == [
        c for c in du_jeu if c.categorie == "album" and paliers.get(c.id) == "or"
    ]
    assert filtrer(du_jeu, "album", "epique", REGLAGES, TOUS, paliers) == filtrer(du_jeu, "album", "epique", REGLAGES)


def test_compteurs_suivent_le_filtre_palier():
    du_jeu, a_moi, paliers = collection_avec_paliers()
    tout = compter(du_jeu, a_moi, TOUS, TOUTES, REGLAGES)
    assert compter(du_jeu, a_moi, TOUS, TOUTES, REGLAGES, TOUS, paliers) == tout
    for type_carte in options_type():
        for rarete in options_rarete(REGLAGES):
            sans_palier = compter(du_jeu, a_moi, type_carte, rarete, REGLAGES)
            parts = [compter(du_jeu, a_moi, type_carte, rarete, REGLAGES, p, paliers) for p in PALIERS]
            # Chaque carte possédée est à un seul palier : les paliers font le total des possédées.
            assert sum(p.possedees for p in parts) == sans_palier.possedees
            # Seules les cartes possédées ont un palier : avec un palier choisi, X / Y donne X = Y.
            assert all(p.possedees == p.total for p in parts)


def test_un_seul_choix_par_ligne():
    for options in (options_type(), options_rarete(REGLAGES), options_palier(REGLAGES)):
        assert choix_valide(options[0], options) == options[0]  # « Tous » par défaut
        assert all(choix_valide(o, options) == o for o in options)
        assert choix_valide("disparu", options) == options[0]   # valeur invalide : retour à « Tous »
        assert choix_valide(options[1:], options) == options[0]  # jamais plusieurs choix à la fois


# --- Album et morceau phares d'un artiste ---


def entite(categorie: str, id_: str, nom: str, rarete: str = "commune", artistes=("a1",), album_id=None) -> Entite:
    return Entite(categorie, id_, nom, rarete, artistes=artistes if categorie != "artiste" else (), album_id=album_id)


def phares_de(entites, points: dict[str, int], possedees_ids=None) -> dict:
    possedees_ids = set(points) if possedees_ids is None else possedees_ids
    exemplaires = {i: 1 for i in possedees_ids}
    maitrises = {i: Maitrise(p, "bronze", 99, "argent") if i in possedees_ids else pre(p) for i, p in points.items()}
    return phares_des_artistes(entites, exemplaires, maitrises, REGLAGES)


def test_phares_cas_normal():
    entites = [
        entite("artiste", "a1", "Artiste"),
        entite("album", "al1", "Petit album"), entite("album", "al2", "Grand album"),
        entite("morceau", "m1", "Tube", album_id="al2"), entite("morceau", "m2", "Face B", album_id="al2"),
    ]
    phares = phares_de(entites, {"album:al1": 2, "album:al2": 7, "morceau:m1": 9, "morceau:m2": 3})
    assert phares == {"artiste:a1": Phares("Grand album", "Tube")}


def test_phares_egalite_rarete_puis_nom():
    entites = [
        entite("album", "al1", "Zèbre", "commune"), entite("album", "al2", "Ours", "rare"),
        entite("morceau", "m1", "banane"), entite("morceau", "m2", "Abricot"),
    ]
    phares = phares_de(entites, {"album:al1": 5, "album:al2": 5, "morceau:m1": 4, "morceau:m2": 4})
    # Albums à égalité : le plus rare ; morceaux à égalité et même rareté : ordre alphabétique, sans casse.
    assert phares["artiste:a1"] == Phares("Ours", "Abricot")


def test_phares_sans_point_ligne_absente():
    entites = [entite("album", "al1", "Album"), entite("morceau", "m1", "Morceau", album_id="al1")]
    # Cartes obtenues dans un booster sans avoir été écoutées : 0 point, pas de phare.
    assert phares_de(entites, {"album:al1": 0, "morceau:m1": 0}) == {}
    assert phares_de(entites, {"album:al1": 0, "morceau:m1": 2}) == {"artiste:a1": Phares(None, "Morceau")}


def test_phares_artiste_sans_album():
    entites = [entite("artiste", "a1", "Artiste"), entite("morceau", "m1", "Single")]
    assert phares_de(entites, {"morceau:m1": 3}) == {"artiste:a1": Phares(None, "Single")}


def test_phares_featuring_compte_pour_l_artiste_invite():
    entites = [entite("morceau", "m1", "Duo", artistes=("a1", "a2"))]
    phares = phares_de(entites, {"morceau:m1": 3})
    assert phares["artiste:a1"] == phares["artiste:a2"] == Phares(None, "Duo")


def test_phares_ignorent_les_cartes_non_possedees():
    # Pré-maîtrise d'une carte non possédée : son nom est masqué ailleurs, il ne doit pas apparaître ici.
    entites = [entite("album", "al1", "Nom Secret Album"), entite("morceau", "m1", "Morceau connu")]
    phares = phares_de(entites, {"album:al1": 50, "morceau:m1": 1}, possedees_ids={"morceau:m1"})
    assert phares == {"artiste:a1": Phares(None, "Morceau connu")}


def test_phares_affiches_sur_la_carte_artiste_et_tronques():
    from interface import STYLE, carte_html

    artiste = Carte("artiste:a1", "Artiste", "artiste", "Artiste", "commune")
    code = carte_html(artiste, phares=Phares("Un album au nom très très long", "Tube"))
    assert code.index("mt-nom") < code.index("mt-phare-album") < code.index("mt-phare-morceau")
    assert "Un album au nom très très long" in code
    # Une ligne chacun, puis « … » (style des liens) ; ils restent visibles sur une carte étroite.
    assert ".mt-lien { font-size: 0.68rem; opacity: 0.8; max-width: 100%; white-space: nowrap; overflow: hidden; " \
           "text-overflow: ellipsis; }" in STYLE
    assert "mt-phare" not in STYLE.split("@container (max-width: 719px)")[1].split("}")[0]
    assert "mt-phare" not in carte_html(artiste)  # aucun phare : aucune ligne


def test_phares_un_seul_calcul_pour_toute_la_grille():
    # Une seule passe sur le catalogue : le calcul ne lit que ses arguments, sans accès à la base.
    entites = [entite("artiste", f"a{i}", f"A{i}") for i in range(200)]
    entites += [entite("morceau", f"m{i}", f"M{i}", artistes=(f"a{i}",)) for i in range(200)]
    phares = phares_de(entites, {f"morceau:m{i}": i + 1 for i in range(200)})
    assert len(phares) == 200 and phares["artiste:a42"] == Phares(None, "M42")


def test_carte_inconnue_ne_devoile_rien():
    from interface import GRIS_BLANC

    du_jeu, maitrises = catalogue_et_maitrises(30)
    for inconnue in inconnues(du_jeu, {}, maitrises, REGLAGES, "x-"):
        code = carte_inconnue_html(inconnue, REGLAGES)
        assert f'class="mt-nom mt-p-{GRIS_BLANC}"><span class="mt-texte">{MASQUE}<' in code  # nom masqué, gris-blanc
        assert "mt-phare" not in code and "pts" not in code             # ni phares, ni nombre de points
        assert not any(secret in code for secret in NOMS_SECRETS)


# --- Onglet « Mon catalogue » de « Ma collection » ---


def test_mon_catalogue_cartes_creees_par_le_joueur():
    from musytaste.collection import creees_par

    entites = [
        Entite("artiste", "sim:a", "A", "commune", cree_par="moi"),
        Entite("album", "sim:b", "B", "rare", cree_par="autre"),
        Entite("morceau", "sim:c", "C", "epique", cree_par="moi"),
        Entite("artiste", "sim:d", "D", "commune"),
    ]
    assert creees_par(entites, "moi") == {"artiste:sim:a", "morceau:sim:c"}
    assert creees_par(entites, None) == set()


def test_onglets_creations_ecoutes_bac():
    from musytaste.collection import ONGLETS, dans_l_onglet

    a, b, c, d = (Carte(f"artiste:sim:{x}", x.upper(), "artiste", "Artiste", "commune") for x in "abcd")
    mes_cartes = [a, b, c, d]
    creees, ecoutees = {"artiste:sim:a"}, {"artiste:sim:a", "artiste:sim:b"}
    ids = {o: [x.id for x in dans_l_onglet(mes_cartes, o, creees, ecoutees)] for o in ONGLETS}
    assert ids["toutes"] == [x.id for x in mes_cartes]
    assert ids["creations"] == ["artiste:sim:a"]
    assert ids["ecoutes"] == ["artiste:sim:a", "artiste:sim:b"]  # créations comprises
    assert ids["bac"] == ["artiste:sim:c", "artiste:sim:d"]
    # Une carte créée compte comme écoutée, même si l'historique ne l'a pas (gardée hors du « Bac »).
    assert [x.id for x in dans_l_onglet([a], "ecoutes", creees, set())] == ["artiste:sim:a"]
    assert dans_l_onglet([a], "bac", creees, set()) == []
    with pytest.raises(ValueError):
        dans_l_onglet(mes_cartes, "inconnu", creees, ecoutees)
