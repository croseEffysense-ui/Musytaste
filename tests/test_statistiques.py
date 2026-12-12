"""Statistiques de collection de l'écran Compte, sur un jeu de données fictif connu."""

from musytaste.catalogue import Carte
from musytaste.maitrise import Maitrise
from musytaste.reglages import charger
from musytaste.statistiques import Compte, completion, statistiques_collection

REGLAGES = charger()


def carte(carte_id: str, rarete: str) -> Carte:
    categorie = carte_id.split(":", 1)[0]
    return Carte(carte_id, carte_id, categorie, categorie, rarete)


def obtenue(palier: str) -> Maitrise:
    return Maitrise(0, palier, None, None)


# Catalogue public fictif : 2 artistes, 2 albums, 3 morceaux.
CATALOGUE = [
    carte("artiste:a1", "commune"),
    carte("artiste:a2", "rare"),
    carte("album:b1", "commune"),
    carte("album:b2", "epique"),
    carte("morceau:m1", "commune"),
    carte("morceau:m2", "legendaire"),
    carte("morceau:m3", "peu_commune"),
]
# Le joueur possède a1, b1 (3 exemplaires), m1 (2) et m2 ; « morceau:hors » n'est plus dans le catalogue.
EXEMPLAIRES = {"artiste:a1": 1, "album:b1": 3, "morceau:m1": 2, "morceau:m2": 1, "morceau:hors": 4}
MAITRISES = {
    "artiste:a1": obtenue("vierge"),
    "album:b1": obtenue("or"),
    "morceau:m1": obtenue("bronze"),
    # m2 : pas de maîtrise calculée, donc premier palier ; m3 : pré-maîtrise d'une carte non possédée.
    "morceau:m3": Maitrise(4, None, None, None, en_attente=4),
}
ECOUTEES = {"artiste:a1", "album:b2", "morceau:m1", "morceau:m3"}
CREEES = {"artiste:a1", "morceau:m3", "album:hors_catalogue"}


def stats():
    return statistiques_collection(CATALOGUE, EXEMPLAIRES, MAITRISES, ECOUTEES, CREEES, REGLAGES)


def test_completion():
    assert completion(1, 4) == 0.25
    assert completion(0, 3) == 0
    assert completion(0, 0) is None  # pas de division par zéro


def test_cartes_possedees_et_completion_du_catalogue_public():
    assert stats().possedees == Compte(4, 7)  # la carte hors catalogue n'est pas comptée
    assert stats().possedees.completion == 4 / 7


def test_cartes_ecoutees_possedees_ou_non():
    # 4 cartes écoutées, dont 2 possédées (a1, m1) : « Mon catalogue » complété à moitié.
    assert stats().ecoutees == Compte(2, 4)
    assert stats().ecoutees.completion == 0.5


def test_cartes_creees_du_catalogue_possedees_ou_non():
    assert stats().creees == 2  # a1 (possédée) et m3 (non possédée) ; l'album hors catalogue ne compte pas


def test_tableau_croise_rarete_type():
    croise = stats().par_rarete_type
    assert len(croise) == len(REGLAGES["raretes"]["ordre"]) * 3
    assert croise[("commune", "artiste")] == Compte(1, 1)
    assert croise[("commune", "album")] == Compte(1, 1)
    assert croise[("commune", "morceau")] == Compte(1, 1)
    assert croise[("rare", "artiste")] == Compte(0, 1)
    assert croise[("legendaire", "morceau")] == Compte(1, 1)
    assert croise[("epique", "artiste")] == Compte(0, 0)
    assert croise[("epique", "artiste")].completion is None


def test_totaux_par_rarete_et_par_type():
    s = stats()
    assert s.par_rarete == {
        "commune": Compte(3, 3), "peu_commune": Compte(0, 1), "rare": Compte(0, 1),
        "epique": Compte(0, 1), "legendaire": Compte(1, 1),
    }
    assert s.par_type == {"artiste": Compte(1, 2), "album": Compte(1, 2), "morceau": Compte(2, 3)}
    assert s.par_type["artiste"].completion == 0.5


def test_cartes_par_palier_de_maitrise():
    assert stats().par_palier == {"vierge": 2, "bronze": 1, "argent": 0, "or": 1, "platine": 0, "holo": 0}
    assert list(stats().par_palier) == REGLAGES["maitrise"]["paliers"]  # dans l'ordre des paliers


def test_cartes_en_double_et_copies_en_stock():
    assert stats().en_double == 2  # b1 et m1 ; la carte hors catalogue n'est pas comptée
    assert stats().copies_en_stock == 3  # 2 copies de b1 + 1 de m1


def test_catalogue_vide_sans_division_par_zero():
    vide = statistiques_collection([], {}, {}, set(), set(), REGLAGES)
    assert vide.possedees == Compte(0, 0) and vide.possedees.completion is None
    assert vide.ecoutees.completion is None
    assert all(c.completion is None for c in vide.par_rarete_type.values())
    assert all(c.completion is None for c in (*vide.par_rarete.values(), *vide.par_type.values()))
    assert vide.creees == vide.en_double == vide.copies_en_stock == 0
    assert set(vide.par_palier.values()) == {0}
