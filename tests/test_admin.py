"""Réglages modifiés par l'administrateur : fusion avec reglages.json, formulaires générés,
validation, accès réservé, historique, et les deux dépôts."""

import copy
import inspect
from datetime import datetime, timezone

import pytest

from musytaste import admin
from musytaste.admin import DEFAUT, AccesRefuse, Modification, ReglagesRefuses
from musytaste.depot import DepotIndisponible, DepotMemoire, DepotSupabase
from musytaste.reglages import appliquer, charger, effectifs

REGLAGES = charger()
MAINTENANT = datetime(2026, 12, 12, 9, 0, tzinfo=timezone.utc)
ADMIN = "joueur-admin"
CHAMPS = {c.chemin: c for c in admin.champs(REGLAGES)}


def depot_admin() -> DepotMemoire:
    depot = DepotMemoire()
    depot.administrateur = ADMIN
    return depot


def enregistrer(depot, brouillon: dict, joueur: str = ADMIN, admin_id: str = ADMIN):
    return admin.enregistrer(depot, joueur, admin_id, brouillon, REGLAGES, MAINTENANT)


# --- Fusion et chargement ---


def test_charger_reste_le_fichier_seul_et_toujours_le_meme():
    assert charger() is charger()  # mis en cache : les tests et simulations lisent reglages.json seul
    assert charger()["progression"]["statistiques"]["cartes_par_booster"]["catalogue_commun"]["1"] == 8


def test_appliquer_ecrit_au_chemin_sans_toucher_aux_valeurs_par_defaut():
    reglages, ignores = appliquer(REGLAGES, {"tirage.pitie.pas_pct": 1, "maitrise.seuils.morceau": [0, 4, 15, 40, 90]})
    assert reglages["tirage"]["pitie"]["pas_pct"] == 1
    assert reglages["maitrise"]["seuils"]["morceau"] == [0, 4, 15, 40, 90]
    assert ignores == []
    assert REGLAGES["tirage"]["pitie"]["pas_pct"] == 0.5  # le fichier chargé n'est pas modifié


def test_appliquer_ignore_un_chemin_inconnu():
    reglages, ignores = appliquer(REGLAGES, {"tirage.inconnu": 3, "absent.tout.court": 1})
    assert ignores == ["tirage.inconnu", "absent.tout.court"]
    assert "inconnu" not in reglages["tirage"]


def test_effectifs_sans_modification_rend_le_fichier():
    assert effectifs(DepotMemoire()) == (REGLAGES, None)


def test_effectifs_applique_les_valeurs_modifiees():
    depot = depot_admin()
    enregistrer(depot, {"boosters.catalogue_commun.filet_legendaire_apres": 30})
    reglages, alerte = effectifs(depot)
    assert reglages["boosters"]["catalogue_commun"]["filet_legendaire_apres"] == 30 and alerte is None


def test_effectifs_retombe_sur_le_fichier_si_la_base_est_injoignable():
    class Panne(DepotMemoire):
        def reglages_modifies(self):
            raise ConnectionError("Supabase injoignable")

    reglages, alerte = effectifs(Panne())
    assert reglages == REGLAGES and "illisibles" in alerte
    assert effectifs(DepotIndisponible(erreur=ConnectionError()))[0] == REGLAGES


def test_effectifs_retombe_sur_le_fichier_si_les_valeurs_sont_incoherentes():
    depot = DepotMemoire()
    depot._reglages = {"tirage.reserves.decouverte": 30}  # écrit sans passer par la validation
    reglages, alerte = effectifs(depot)
    assert reglages == REGLAGES and "Écoute ami" in alerte


def test_effectifs_ignore_un_reglage_disparu_du_fichier():
    depot = DepotMemoire()
    depot._reglages = {"boosters.quotidien.ancien_reglage": 4, "tirage.pitie.max_pct": 3}
    reglages, alerte = effectifs(depot)
    assert reglages["tirage"]["pitie"]["max_pct"] == 3 and "ancien_reglage" in alerte


# --- Formulaires générés à partir des réglages ---


def test_les_chiffres_du_jeu_sont_modifiables():
    for chemin in ("boosters.mon_catalogue.cartes_min", "boosters.catalogue_commun.garanties", "boosters.demo.cartes",
                   "progression.statistiques.cartes_par_booster.catalogue_commun", "progression.statistiques.recharge.ecoute",
                   "progression.statistiques.reserve.ecoute", "progression.statistiques.echanges_par_jour",
                   "progression.statistiques.liste_souhaits_max",
                   "raretes.taux_standard.legendaire", "tirage.reserves.ecoute_ami", "tirage.usure.plancher",
                   "tirage.pitie.max_pct", "maitrise.seuils.artiste", "maitrise.points.morceau_par_ecoute",
                   "progression.xp.booster_quotidien", "progression.xp.nouvelle_carte.rare",
                   "progression.xp.palier_maitrise.holo", "vinyles.bonus_booster.ecoute.montants.50",
                   "raretes.cout_fabrication.epique", "anti_triche.ecoute_valide_secondes"):
        assert chemin in CHAMPS, chemin


def test_identifiants_textes_et_simulations_exclus():
    for chemin in ("raretes.ordre", "maitrise.paliers", "progression.paliers", "temps.fuseau_horaire",
                   "categories.morceau.label", "tirage.regle", "progression.simulation.jours_max",
                   "vinyles.simulation.jours", "vinyles.bonus_booster.explication", "anti_triche.confiance.haute.sources"):
        assert chemin not in CHAMPS, chemin


def test_genre_type_et_bornes():
    assert CHAMPS["boosters.mon_catalogue.cartes_min"].genre == "nombre" and not CHAMPS["boosters.mon_catalogue.cartes_min"].decimal
    assert CHAMPS["raretes.taux_standard.commune"].decimal  # taux : décimaux même si la valeur par défaut est entière
    assert CHAMPS["raretes.taux_standard.commune"].max == 100
    assert CHAMPS["vinyles.bonus_booster.catalogue_commun.probabilite_pct"].max == 100  # tout « _pct » plafonné à 100
    assert CHAMPS["tirage.usure.plancher"].max == 1
    assert CHAMPS["echanges.meme_rarete"].genre == "booleen"
    assert CHAMPS["tirage.pitie.rarete_visee"].choix == tuple(REGLAGES["raretes"]["ordre"])
    assert CHAMPS["maitrise.seuils.artiste"].elements == ("Vierge", "Bronze", "Argent", "Or", "Platine", "Holo")
    assert CHAMPS["boosters.catalogue_commun.garanties"].genre == "garanties"
    statistique = CHAMPS["progression.statistiques.cartes_par_booster.catalogue_commun"]
    assert statistique.genre == "paliers" and statistique.min == 1 and statistique.max == 12
    assert statistique.section == "Statistiques du joueur"
    assert not CHAMPS["boosters.demo.cartes"].lecture_seule  # nombre fixe de la démo, modifiable
    assert all(c.min is not None and c.min >= 0 for c in CHAMPS.values() if c.genre in ("nombre", "liste"))


def test_libelles_lisibles_et_groupes():
    champ = CHAMPS["progression.xp.nouvelle_carte.legendaire"]
    assert champ.section == "XP et niveaux"
    assert champ.groupe == "Gains d'XP › XP par nouvelle carte" and champ.libelle == "Légendaire"
    assert CHAMPS["progression.statistiques.boosters_par_jour.ecoute"].libelle == "Booster d'écoute"
    assert all("_" not in c.libelle for c in CHAMPS.values()), [c.libelle for c in CHAMPS.values() if "_" in c.libelle]


def test_chaque_reglage_a_une_section_connue():
    assert [c.chemin for c in CHAMPS.values() if c.section == admin.SECTION_AUTRES] == []
    titres = [t for t, _ in admin.sections(list(CHAMPS.values()))]
    for theme in ("Boosters", "Taux de rareté et garanties", "Réserves de tirage", "Compteur de tirages et pitié",
                  "Maîtrise", "XP et niveaux", "Vinyles et doublons", "Garde-fous"):
        assert theme in titres


def test_un_nouveau_parametre_apparait_sans_changer_le_code():
    reglages = copy.deepcopy(REGLAGES)
    reglages["boosters"]["catalogue_commun"]["pause_minutes"] = 5
    reglages["saisons"] = {"bonus_xp_pct": 10}
    champs = {c.chemin: c for c in admin.champs(reglages)}
    # Sans section dans config/reglages_admin.json : « Autres », modifiable tout de suite.
    assert champs["boosters.catalogue_commun.pause_minutes"].section == admin.SECTION_AUTRES
    assert champs["boosters.catalogue_commun.pause_minutes"].groupe == "Booster « Catalogue commun »"
    assert champs["saisons.bonus_xp_pct"].section == admin.SECTION_AUTRES
    assert champs["saisons.bonus_xp_pct"].libelle == "Bonus xp pct" and champs["saisons.bonus_xp_pct"].max == 100


def test_motifs():
    assert admin.correspond("boosters.*.cartes", "boosters.catalogue_commun.cartes")
    assert not admin.correspond("boosters.*.cartes", "boosters.catalogue_commun.emplacements")
    assert admin.correspond("**.explication", "vinyles.bonus_booster.explication")
    assert admin.correspond("maitrise.**", "maitrise") and admin.correspond("tirage.poids_*", "tirage.poids_souhait_ami")


# --- Validation ---


@pytest.mark.parametrize("chemin,valeur,raison", [
    ("boosters.mon_catalogue.cartes_min", -1, "sous le minimum"),
    ("boosters.mon_catalogue.cartes_min", 1.5, "entier"),
    ("boosters.catalogue_commun.stickers", 7, "dépasse le maximum"),
    ("boosters.mon_catalogue.cartes_min", True, "nombre"),
    ("boosters.mon_catalogue.cartes_min", "2", "nombre"),
    ("vinyles.bonus_booster.catalogue_commun.probabilite_pct", 120, "dépasse le maximum"),
    # Un booster rapporte toujours des Vinyles : ni minimum ni doublon à 0, pas de demi-Vinyle.
    ("vinyles.bonus_booster.mon_catalogue.minimum", 0, "sous le minimum"),
    ("raretes.vinyles_doublon.commune", 0, "plus de 0"),
    ("raretes.vinyles_doublon.commune", 2.5, "entier"),
    ("echanges.meme_rarete", 1, "oui ou non"),
    ("tirage.pitie.rarete_visee", "mythique", "choix possible"),
    ("maitrise.seuils.morceau", [0, 5, 20], "6 valeurs"),
    ("maitrise.seuils.morceau", [0, 5, 10, 20, 50, 100.5], "entier"),
    ("boosters.catalogue_commun.garanties", [{"taux": "standard"}] * 13, "au plus 12"),
    ("boosters.catalogue_commun.garanties", [{"taux": {"rare": 120}}], "entre 0 et 100"),
    # Statistiques du joueur : niveaux de 1 au maximum, valeurs positives, entières, sans baisse.
    ("progression.statistiques.echanges_par_jour", {"1": 3, "60": 4}, "pas un niveau entre 1 et 50"),
    ("progression.statistiques.echanges_par_jour", {"1": 0}, "sous le minimum"),
    ("progression.statistiques.echanges_par_jour", {"1": 2.5}, "entier"),
    ("progression.statistiques.echanges_par_jour", {"5": 3}, "valeur au niveau 1"),
    ("progression.statistiques.echanges_par_jour", {"1": 4, "10": 3}, "ne baisse jamais"),
    ("progression.statistiques.recharge.ecoute", {"1": 45, "10": 60}, "ne remonte jamais"),
    ("progression.statistiques.cartes_par_booster.catalogue_commun", {"1": 13}, "dépasse le maximum"),
    ("progression.statistiques.liste_souhaits_max", {}, "au moins un palier"),
    ("tirage.inconnu", 3, "pas un réglage modifiable"),
    ("raretes.ordre", ["a"], "pas un réglage modifiable"),
])
def test_valeur_refusee_avec_sa_raison(chemin, valeur, raison):
    raisons = admin.valider(REGLAGES, {chemin: valeur})
    assert any(raison in r for r in raisons), raisons


def test_taux_qui_ne_totalisent_plus_100_refuses():
    raisons = admin.valider(REGLAGES, {"raretes.taux_standard.commune": 60})
    assert raisons == ["Taux standard : les taux totalisent 98 % au lieu de 100 %."]
    assert admin.valider(REGLAGES, {"raretes.taux_standard.commune": 60, "raretes.taux_standard.peu_commune": 27}) == []


def test_ecoute_ami_reste_superieure_a_decouverte():
    raisons = admin.valider(REGLAGES, {"tirage.reserves.ecoute_ami": 12, "tirage.reserves.decouverte": 18})
    assert any("Écoute ami" in r for r in raisons)


def test_garantie_ajoutee_refusee_si_le_booster_n_a_pas_assez_de_cartes():
    garanties = REGLAGES["boosters"]["mon_catalogue"]["garanties"] * 3  # 6 garanties pour 5 cartes au niveau 1
    assert any("mon_catalogue" in r for r in admin.valider(REGLAGES, {"boosters.mon_catalogue.garanties": garanties}))
    assert admin.valider(REGLAGES, {"boosters.mon_catalogue.garanties": garanties,
                                    "progression.statistiques.cartes_par_booster.mon_catalogue": {"1": 6, "25": 7}}) == []


def test_statistique_modifiee_acceptee():
    assert admin.valider(REGLAGES, {"progression.statistiques.echanges_par_jour": {"1": 2, "5": 3, "50": 6}}) == []


# --- Brouillon, accès et historique ---


def test_seul_l_administrateur_enregistre():
    depot = depot_admin()
    with pytest.raises(AccesRefuse):
        enregistrer(depot, {"tirage.pitie.max_pct": 3}, joueur="autre-joueur")
    with pytest.raises(AccesRefuse):
        enregistrer(depot, {"tirage.pitie.max_pct": 3}, joueur=ADMIN, admin_id="")  # secret vide : personne
    with pytest.raises(AccesRefuse):
        enregistrer(depot, {"tirage.pitie.max_pct": 3}, joueur=None, admin_id=None)
    assert depot.reglages_modifies() == {} and depot.historique_reglages(10) == []


def test_le_depot_refuse_aussi_un_autre_joueur():
    # Comme la fonction SQL : même si la logique était contournée, la base refuse.
    depot = depot_admin()
    with pytest.raises(AccesRefuse):
        depot.modifier_reglages("autre-joueur", [Modification("tirage.pitie.max_pct", 2, 3)], MAINTENANT)
    with pytest.raises(AccesRefuse):
        DepotMemoire().modifier_reglages(ADMIN, [Modification("tirage.pitie.max_pct", 2, 3)], MAINTENANT)


def test_valeur_refusee_rien_n_est_enregistre():
    depot = depot_admin()
    with pytest.raises(ReglagesRefuses) as refus:
        enregistrer(depot, {"tirage.pitie.max_pct": 3, "raretes.taux_standard.commune": 70})
    assert "totalisent" in refus.value.raisons[0]
    assert depot.reglages_modifies() == {} and depot.historique_reglages(10) == []


def test_historique_ancienne_et_nouvelle_valeur_auteur_date():
    depot = depot_admin()
    enregistrer(depot, {"progression.xp.booster_quotidien": 60})
    faites = enregistrer(depot, {"progression.xp.booster_quotidien": 75})
    assert faites == [Modification("progression.xp.booster_quotidien", 60, 75)]
    derniere, premiere = depot.historique_reglages(10)
    assert (derniere.ancienne, derniere.nouvelle, derniere.auteur, derniere.moment) == (60, 75, ADMIN, MAINTENANT)
    assert (premiere.ancienne, premiere.nouvelle) == (50, 60)
    assert depot.historique_reglages(1) == [derniere]


def test_brouillon_sans_changement_n_ecrit_rien():
    depot = depot_admin()
    assert enregistrer(depot, {"progression.xp.booster_quotidien": 50, "tirage.pitie.max_pct": DEFAUT}) == []
    assert depot.historique_reglages(10) == []


def test_retour_par_defaut_d_un_parametre():
    depot = depot_admin()
    enregistrer(depot, {"tirage.pitie.max_pct": 3, "tirage.pitie.pas_pct": 1})
    faites = enregistrer(depot, {"tirage.pitie.max_pct": DEFAUT})
    assert faites == [Modification("tirage.pitie.max_pct", 3, 2, retour_au_defaut=True)]
    assert depot.reglages_modifies() == {"tirage.pitie.pas_pct": 1}
    enregistrer(depot, {"tirage.pitie.pas_pct": 0.5})  # valeur du fichier saisie à la main : même effet
    assert depot.reglages_modifies() == {}
    assert depot.historique_reglages(1)[0].retour_au_defaut


def test_retour_par_defaut_d_une_section_ou_de_tout():
    depot = depot_admin()
    enregistrer(depot, {"tirage.pitie.max_pct": 3, "progression.xp.booster_quotidien": 60})
    section = {c.chemin: DEFAUT for c in CHAMPS.values()
               if c.section == "Compteur de tirages et pitié" and c.chemin in depot.reglages_modifies()}
    enregistrer(depot, section)
    assert depot.reglages_modifies() == {"progression.xp.booster_quotidien": 60}
    enregistrer(depot, {chemin: DEFAUT for chemin in depot.reglages_modifies()})
    assert depot.reglages_modifies() == {} and effectifs(depot) == (REGLAGES, None)


def test_un_reglage_disparu_peut_etre_efface():
    depot = depot_admin()
    depot._reglages = {"boosters.quotidien.ancien_reglage": 4}
    enregistrer(depot, {"boosters.quotidien.ancien_reglage": DEFAUT})
    assert depot.reglages_modifies() == {}


def test_garantie_et_statistique_modifiees_changent_le_booster():
    import random

    from musytaste.booster import tirer_booster
    from musytaste.catalogue import Carte

    depot = depot_admin()
    garanties = REGLAGES["boosters"]["catalogue_commun"]["garanties"] + [{"taux": {"legendaire": 100}}]
    enregistrer(depot, {"boosters.catalogue_commun.garanties": garanties,
                        "progression.statistiques.cartes_par_booster.catalogue_commun": {"1": 9, "30": 11}})
    reglages, _ = effectifs(depot)
    catalogue = [Carte(f"t:{r}", r, "morceau", "Morceau", r) for r in REGLAGES["raretes"]["ordre"]]
    tirees = tirer_booster("catalogue_commun", catalogue, reglages, random.Random(1), niveau=1)
    assert len(tirees) == 9 and tirees[-1].rarete == "legendaire"
    assert len(tirer_booster("catalogue_commun", catalogue, reglages, random.Random(1), niveau=30)) == 11


# --- Les deux dépôts ---


def test_les_deux_depots_ont_la_meme_interface():
    publiques = lambda cls: {  # noqa: E731
        n: inspect.signature(f) for n, f in inspect.getmembers(cls, inspect.isfunction) if not n.startswith("_")
    }
    memoire, supabase = publiques(DepotMemoire), publiques(DepotSupabase)
    for nom in ("reglages_modifies", "modifier_reglages", "historique_reglages"):
        assert memoire[nom] == supabase[nom], nom


class Reponse:
    def __init__(self, data):
        self.data = data


class FauxClient:
    """Enregistre les appels ; `erreur` est levée par rpc()."""

    def __init__(self, lignes=(), erreur=None):
        self.lignes, self.erreur, self.appels = list(lignes), erreur, []

    def rpc(self, nom, parametres):
        self.appels.append((nom, parametres))
        if self.erreur:
            raise self.erreur
        return self

    def table(self, nom):
        self.appels.append(("table", nom))
        return self

    def select(self, *a, **k):
        return self

    order = limit = range = eq = select

    def execute(self):
        return Reponse(self.lignes)


def test_supabase_ecrit_par_la_fonction_sql():
    client = FauxClient()
    DepotSupabase(client).modifier_reglages(
        ADMIN, [Modification("tirage.pitie.max_pct", 2, 3), Modification("tirage.pitie.pas_pct", 1, 0.5, True)], MAINTENANT
    )
    nom, parametres = client.appels[0]
    assert nom == "modifier_reglages" and parametres["p_auteur"] == ADMIN
    assert parametres["p_modifs"] == [
        {"chemin": "tirage.pitie.max_pct", "ancienne": 2, "nouvelle": 3, "retour_au_defaut": False},
        {"chemin": "tirage.pitie.pas_pct", "ancienne": 1, "nouvelle": 0.5, "retour_au_defaut": True},
    ]


def test_supabase_traduit_le_refus_de_la_base():
    erreur = Exception("{'code': '42501', 'message': \"Musytaste : ce joueur n'est pas l'administrateur des réglages.\"}")
    with pytest.raises(AccesRefuse):
        DepotSupabase(FauxClient(erreur=erreur)).modifier_reglages(
            "autre", [Modification("tirage.pitie.max_pct", 2, 3)], MAINTENANT
        )


def test_supabase_lit_les_valeurs_et_l_historique():
    lignes = [{"chemin": "tirage.pitie.max_pct", "valeur": 3}]
    assert DepotSupabase(FauxClient(lignes)).reglages_modifies() == {"tirage.pitie.max_pct": 3}
    historique = [{"chemin": "tirage.pitie.max_pct", "ancienne_valeur": 2, "nouvelle_valeur": 3,
                   "retour_au_defaut": False, "auteur": ADMIN, "modifie_le": "2026-12-12T09:00:00+00:00"}]
    assert DepotSupabase(FauxClient(historique)).historique_reglages(5) == [
        Modification("tirage.pitie.max_pct", 2, 3, False, ADMIN, MAINTENANT)
    ]


def test_outils_de_test_reserves_a_l_administrateur_s_il_est_designe():
    from musytaste.admin import outils_de_test_visibles

    assert not outils_de_test_visibles(False, "admin", "admin")  # jamais hors de l'aperçu
    assert outils_de_test_visibles(True, "admin", " admin ")
    assert not outils_de_test_visibles(True, "autre-joueur", "admin")
    assert not outils_de_test_visibles(True, None, "admin")  # visiteur non connecté
    for personne in (None, ""):  # aucun administrateur désigné : tout visiteur de l'aperçu
        assert outils_de_test_visibles(True, "autre-joueur", personne)
        assert outils_de_test_visibles(True, None, personne)
