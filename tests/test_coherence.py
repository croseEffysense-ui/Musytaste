"""Règles de cohérence des réglages (musytaste.coherence) : reglages.json les respecte toutes,
et chacune refuse une valeur fautive avec une raison lisible."""

import copy

import pytest

from musytaste import coherence
from musytaste.reglages import charger

REGLAGES = charger()


def modifie(**chemins) -> dict:
    """Copie des réglages avec des valeurs changées : clé « a__b__c » pour le chemin a.b.c."""
    reglages = copy.deepcopy(REGLAGES)
    for chemin, valeur in chemins.items():
        *parents, cle = chemin.split("__")
        noeud = reglages
        for p in parents:
            noeud = noeud[int(p)] if isinstance(noeud, list) else noeud[p]
        noeud[cle] = valeur
    return reglages


@pytest.mark.parametrize("regle", coherence.REGLES, ids=lambda r: r.__name__)
def test_reglages_json_respecte_chaque_regle(regle):
    assert regle(REGLAGES) == []


def test_aucune_incoherence_dans_reglages_json():
    assert coherence.incoherences(REGLAGES) == []


@pytest.mark.parametrize("reglages,attendu", [
    (modifie(raretes__taux_standard__commune=61), "Taux standard : les taux totalisent 99 %"),
    (modifie(boosters__catalogue_commun__garanties__1__taux={"rare": 50, "epique": 49}), "garantie 2"),
    (modifie(boosters__catalogue_commun__garanties__0__taux={"mythique": 100}), "rareté inconnue"),
    (modifie(catalogue__rarete_creation__morceau__rare=20), "Rareté à la création (morceau)"),
])
def test_taux_a_100(reglages, attendu):
    assert any(attendu in p for p in coherence.taux_a_100(reglages))


def test_taux_decimaux_acceptes():
    taux = {"commune": 62.5, "peu_commune": 24.5, "rare": 9, "epique": 3.5, "legendaire": 0.5}
    assert coherence.taux_a_100(modifie(raretes__taux_standard=taux)) == []


def test_assez_de_cartes_pour_les_garanties():
    """À chaque palier, un booster a au moins une carte par garantie (et au moins une carte)."""
    assert coherence.cartes_des_boosters(REGLAGES) == []
    trop_peu = modifie(progression__statistiques__cartes_par_booster__catalogue_commun={"1": 1, "10": 9})
    assert "catalogue_commun" in coherence.cartes_des_boosters(trop_peu)[0]
    assert coherence.cartes_des_boosters(modifie(boosters__demo__cartes=1))
    assert coherence.cartes_des_boosters(modifie(boosters__ecoute__garanties=[],
                                                 progression__statistiques__cartes_par_booster__ecoute={"1": 0}))
    # Un booster sans statistique « cartes par booster » est signalé.
    sans = copy.deepcopy(REGLAGES)
    del sans["progression"]["statistiques"]["cartes_par_booster"]["ecoute"]
    assert "ecoute" in coherence.cartes_des_boosters(sans)[0]


def test_ecoute_ami_reste_superieur_a_decouverte():
    reserves = {"ton_ecoute": 45, "affinite": 25, "ecoute_ami": 15, "decouverte": 15}
    problemes = coherence.reserves_de_tirage(modifie(tirage__reserves=reserves))
    assert any("Écoute ami" in p and "supérieure" in p for p in problemes)


def test_reserves_a_100():
    assert "totalisent 101 %" in coherence.reserves_de_tirage(modifie(tirage__reserves__ton_ecoute=46))[0]


def test_multiplicateurs_de_maitrise():
    assert coherence.maitrise(modifie(maitrise__multiplicateur_rarete__rare=1.25))  # pas strictement croissant
    assert coherence.maitrise(modifie(maitrise__multiplicateur_rarete__commune=1.1))  # ne commence pas à 1


def test_seuils_de_maitrise():
    assert "un seuil par palier" in coherence.maitrise(modifie(maitrise__seuils__artiste=[0, 10, 50]))[0]
    assert "augmentent" in coherence.maitrise(modifie(maitrise__seuils__morceau=[0, 5, 20, 20, 50, 100]))[0]
    assert "commencent à 0" in coherence.maitrise(modifie(maitrise__seuils__morceau=[1, 5, 10, 20, 50, 100]))[0]


def test_reglages_d_xp():
    assert coherence.xp(modifie(progression__xp__booster_ecoute_max_par_jour=5))
    assert coherence.xp(modifie(progression__xp__set_complete_min=2000))
    assert coherence.xp(modifie(progression__niveau_max=0))


def test_doublon_rapporte_moins_que_la_fabrication():
    assert "commune" in coherence.vinyles(modifie(raretes__vinyles_doublon__commune=40))[0]
    assert coherence.vinyles(modifie(vinyles__bonus_booster__catalogue_commun__probabilite_pct=120))


def test_un_booster_rapporte_toujours_au_moins_1_vinyle():
    assert coherence.vinyles(REGLAGES) == []
    assert "minimum" in coherence.vinyles(modifie(vinyles__bonus_booster__mon_catalogue__minimum=0))[0]


def test_chaque_type_de_booster_a_son_bonus():
    reglages = copy.deepcopy(REGLAGES)
    reglages["boosters"]["evenement"] = copy.deepcopy(reglages["boosters"]["ecoute"])
    assert "evenement" in coherence.vinyles(reglages)[0]


def test_booster_d_ecoute_a_ses_statistiques_et_ses_sources():
    assert coherence.boosters_d_ecoute(REGLAGES) == []
    sans = copy.deepcopy(REGLAGES)
    del sans["progression"]["statistiques"]["boosters_par_jour"]["ecoute"]
    assert "boosters_par_jour.ecoute" in coherence.boosters_d_ecoute(sans)[0]
    assert "historique" in coherence.boosters_d_ecoute(
        modifie(anti_triche__confiance__historique__compte_pour_booster_ecoute=0))[0]


def test_xp_des_boosters_d_ecoute_sous_le_plafond_du_niveau_1():
    """Section 6.1 : les boosters d'écoute qui rapportent de l'XP ne dépassent pas ceux gagnés par jour au niveau 1."""
    plafond = REGLAGES["progression"]["statistiques"]["boosters_par_jour"]["ecoute"]["1"]
    assert coherence.xp(modifie(progression__xp__booster_ecoute_max_par_jour=plafond)) == []
    assert "boosters_par_jour.ecoute" in coherence.xp(modifie(progression__xp__booster_ecoute_max_par_jour=plafond + 1))[0]


def test_tirage_usure_et_pitie():
    assert coherence.tirage(modifie(tirage__usure__plancher=1.5))
    assert coherence.tirage(modifie(tirage__pitie__pas_pct=3))
    assert coherence.tirage(modifie(tirage__pitie__rarete_visee="mythique"))
    assert coherence.tirage(modifie(maitrise__pre_maitrise_plafond="diamant"))


def test_pseudo():
    assert coherence.pseudo(modifie(joueurs__pseudo__longueur_min=30))
    assert "lisible" in coherence.pseudo(modifie(joueurs__pseudo__caracteres_autorises="z-a"))[0]
    assert "Pseudo par défaut" in coherence.pseudo(modifie(joueurs__pseudo__par_defaut="Jo"))[0]


def test_structure_abimee_signalee_sans_lever():
    reglages = copy.deepcopy(REGLAGES)
    del reglages["tirage"]["reserves"]
    assert any("mal formés" in p for p in coherence.incoherences(reglages))
