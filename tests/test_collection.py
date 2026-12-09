"""Écran Collection : cartes possédées et cartes inconnues masquées (section 2.3 du document de conception)."""

import random
from dataclasses import fields
from datetime import datetime, timedelta, timezone

from interface import carte_inconnue_html
from musytaste.catalogue import Carte, cartes, lot_depuis_ecoutes
from musytaste.collection import MASQUE, inconnues, liees_pour_joueur, masquer, possedees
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
        textes = [str(getattr(masquee, f.name)) for f in fields(masquee)] + [carte_inconnue_html(inconnue)]
        for texte in textes:
            assert not any(secret in texte for secret in NOMS_SECRETS), texte
        assert masquee.nom == MASQUE
        assert "title=" not in carte_inconnue_html(inconnue)  # pas d'info-bulle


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


def test_jauge_sans_chiffre_de_points():
    c = carte("morceau:a")
    inconnue = inconnues([c], {}, {c.id: pre(1)}, REGLAGES, "x-")[0]  # 1 pt sur 20 : jauge au minimum
    code = carte_inconnue_html(inconnue)
    # Largeur par dixièmes, et aucun texte de points (« 3 pts », « ⏳ ») sur la carte.
    assert 'class="mt-jauge"' in code and "pts" not in code and "⏳" not in code
    assert "width:10%" in code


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
    possedee = carte_html(c, progression=0.5)
    a_obtenir = carte_inconnue_html(inconnues([c], {}, {c.id: pre(10)}, REGLAGES, "x-")[0])
    jauge = jauge_html(0.5, "#7d8590")
    assert jauge and jauge in possedee
    assert 'class="mt-jauge"' in a_obtenir
    assert "pts" not in possedee  # une progression, jamais un nombre de points
