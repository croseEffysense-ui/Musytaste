"""Récapitulatif d'absence (section 2.3 du document de conception) : `musytaste.recapitulatif`, sa mémorisation
en base (un seul onglet l'affiche, rien ne se perd) et la fenêtre de l'app."""

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from streamlit.testing.v1 import AppTest

from interface import carte_inconnue_html, recapitulatif_html
from musytaste import jeu, progression
from musytaste.catalogue import Entite, id_carte
from musytaste.collection import MASQUE
from musytaste.depot import DepotMemoire, DepotSupabase
from musytaste.ecoutes import EcouteHistorique
from musytaste.progression import GainXP
from musytaste.recapitulatif import (
    RETOUR, BoostersPrets, Periode, calculer, carte_de_la_cle, fenetre, gain_affiche, plus_marquantes, tuile_masquee,
)
from musytaste.maitrise import palier_de
from musytaste.reglages import charger

REGLAGES = charger()
INTERVALLE = REGLAGES["catalogue"]["import_intervalle_minutes"]
RACINE = Path(__file__).resolve().parent.parent
MOI, AUTRE = "joueur-moi", "joueur-autre"
DEBUT = datetime(2026, 12, 10, 20, 0, tzinfo=timezone.utc)   # dernière visite
BORNE = datetime(2026, 12, 11, 8, 0, tzinfo=timezone.utc)    # retour
PERIODE = Periode(DEBUT, BORNE)
AVANT = DEBUT - timedelta(days=2)
PENDANT = DEBUT + timedelta(hours=3)
DUREE_MS = 200_000


def artiste(nom: str, rarete: str = "commune", cree_par: str = AUTRE, cree_le: datetime = AVANT) -> Entite:
    return Entite("artiste", f"sim:artist:{nom}", f"Artiste {nom}", rarete, cree_par=cree_par, cree_le=cree_le)


def morceau(nom: str, artiste_id: str, rarete: str = "commune", cree_par: str = AUTRE, cree_le: datetime = AVANT) -> Entite:
    return Entite("morceau", f"sim:track:{nom}", f"Titre secret {nom}", rarete, artistes=(f"sim:artist:{artiste_id}",),
                  duree_ms=DUREE_MS, cree_par=cree_par, cree_le=cree_le)


def ecoutes(nom: str, n: int, importee_le: datetime, ecoutee_le: datetime | None = None) -> list[EcouteHistorique]:
    """n écoutes valides du morceau `nom`, plus de la moitié du morceau, importées à `importee_le`."""
    depart = ecoutee_le or importee_le - timedelta(hours=1)
    return [EcouteHistorique(f"sim:track:{nom}", depart + timedelta(minutes=5 * i), 150.0, "simulation", "haute",
                             importee_le=importee_le) for i in range(n)]


ARTISTE = id_carte("artiste", "sim:artist:a")
ARTISTE_D = id_carte("artiste", "sim:artist:d")


def catalogue_de_base() -> list[Entite]:
    return [artiste("a"), morceau("a", "a"), artiste("d"), morceau("d", "d")]


def recap(historique, obtentions, entites=None, journal=(), **options):
    return calculer(PERIODE, MOI, historique, entites or catalogue_de_base(), obtentions, list(journal), REGLAGES,
                    **options)


# --- Cartes créées ---


def test_cartes_creees_possedees_ou_non():
    entites = catalogue_de_base() + [
        morceau("2", "a", "epique", MOI, PENDANT),        # créée et obtenue aussitôt
        artiste("b", "rare", MOI, PENDANT),                # créées, pas encore obtenues : résumées par type et rareté
        artiste("c", "rare", MOI, PENDANT),
        morceau("3", "a", "commune", MOI, PENDANT),
        artiste("e", "rare", AUTRE, PENDANT),              # créée par un autre joueur
        artiste("f", "rare", MOI, AVANT),                  # créée avant la dernière visite
    ]
    r = recap(ecoutes("2", 1, PENDANT), {id_carte("morceau", "sim:track:2"): PENDANT}, entites)
    assert r.creees_possedees == (id_carte("morceau", "sim:track:2"),)
    assert [(g.categorie, g.rarete, g.nombre) for g in r.creees_masquees] == [("artiste", "rare", 2), ("morceau", "commune", 1)]
    assert r.cartes_creees == 4 and r.activite


def test_carte_creee_resumee_sans_rien_devoiler():
    entites = catalogue_de_base() + [artiste("b", "rare", MOI, PENDANT), artiste("c", "rare", MOI, PENDANT)]
    r = recap(ecoutes("a", 1, PENDANT), {}, entites)
    tuile = tuile_masquee(r.creees_masquees[0], 0, REGLAGES)
    code = carte_inconnue_html(tuile, REGLAGES, r.creees_masquees[0].nombre)
    assert "×2" in code and MASQUE in code
    page = recapitulatif_html(r, [code], [], BORNE)
    for secret in ("Artiste b", "Artiste c", "sim:artist:b", "sim:artist:c", "sim:"):
        assert secret not in code and secret not in page


# --- Cartes écoutées : progression gagnée ---


def test_pourcentage_gagne_vers_le_palier_suivant():
    # Artiste commun : Bronze à 5 points. 3 points à la dernière visite (60 %), 4 au retour (80 %).
    historique = ecoutes("a", 3, AVANT) + ecoutes("a", 1, PENDANT)
    r = recap(historique, {ARTISTE: AVANT})
    carte = next(p for p in r.progressees if p.carte_id == ARTISTE)
    assert (carte.avant.points, carte.apres.points) == (3, 4)
    assert carte.gain_pct == 20 and carte.paliers_gagnes == 0


def test_gain_minimum_d_un_pourcent_et_dernier_palier():
    avant, apres = palier_de("artiste", "commune", 200, REGLAGES), palier_de("artiste", "commune", 201, REGLAGES)
    assert gain_affiche(avant, apres) == 1  # 40 % → 40 % sur la jauge, mais un point gagné
    holo = palier_de("artiste", "commune", 600, REGLAGES)
    assert gain_affiche(holo, palier_de("artiste", "commune", 601, REGLAGES)) is None  # jauge déjà pleine


def test_changement_de_palier_en_tete_sans_pourcentage():
    historique = (ecoutes("a", 3, AVANT) + ecoutes("a", 1, PENDANT)       # a : 3 → 4, même palier
                  + ecoutes("d", 4, AVANT) + ecoutes("d", 8, PENDANT))    # d : 4 → 12, Bronze puis Argent
    morceau_a, morceau_d = id_carte("morceau", "sim:track:a"), id_carte("morceau", "sim:track:d")
    r = recap(historique, {ARTISTE: AVANT, ARTISTE_D: AVANT, morceau_a: AVANT, morceau_d: AVANT})
    premiere = r.progressees[0]
    assert premiere.carte_id in (ARTISTE_D, morceau_d)
    assert premiere.paliers_gagnes == 2 and premiere.gain_pct is None
    assert premiere.avant.palier == "vierge" and premiere.apres.palier == "argent"
    assert r.progressees[-1].paliers_gagnes == 0


def test_ecoute_importee_en_retard_compte_dans_la_periode():
    """C'est la date d'import qui compte : une écoute d'avant la dernière visite, importée après, fait progresser."""
    en_retard = ecoutes("a", 2, PENDANT, ecoutee_le=AVANT)
    r = recap(ecoutes("a", 1, AVANT) + en_retard, {ARTISTE: AVANT - timedelta(days=1)})
    assert r.ecoutes_importees == 2
    assert next(p for p in r.progressees if p.carte_id == ARTISTE).apres.points == 3


def test_carte_obtenue_pendant_l_absence_n_est_pas_une_carte_ecoutee():
    r = recap(ecoutes("a", 2, PENDANT), {ARTISTE: PENDANT})
    assert all(p.carte_id != ARTISTE for p in r.progressees)


def test_ecoutes_importees_apres_la_borne_attendent_le_recapitulatif_suivant():
    r = recap(ecoutes("a", 1, AVANT) + ecoutes("a", 2, BORNE + timedelta(minutes=1)), {ARTISTE: AVANT})
    assert r.ecoutes_importees == 0 and not r.progressees and not r.activite


def test_cartes_inconnues_qui_progressent_comptees_seulement():
    r = recap(ecoutes("a", 1, AVANT) + ecoutes("a", 1, PENDANT), {})
    assert r.inconnues_qui_progressent == 2  # artiste a et son morceau, sans rien d'autre
    assert not r.progressees and not r.creees_masquees


def test_plus_marquantes_avec_une_limite():
    assert plus_marquantes(list(range(11)), 8) == (list(range(8)), 3)
    assert plus_marquantes([1, 2], 8) == ([1, 2], 0)


# --- XP hors ligne ---


def test_xp_hors_ligne_par_source():
    journal = [
        (GainXP("palier_maitrise", f"palier:{ARTISTE_D}:bronze", 10), PENDANT),
        (GainXP("nouvelle_carte", "carte:morceau:sim:track:2", 60), PENDANT),
        (GainXP("booster_quotidien", "booster_quotidien:2026-12-11", 50), PENDANT),  # pas hors ligne
        (GainXP("apercu", "apercu:1", 500), PENDANT),
        (GainXP("palier_maitrise", f"palier:{ARTISTE_D}:vierge", 5), AVANT),             # avant la dernière visite
        (GainXP("palier_maitrise", "palier:artiste:sim:artist:z:bronze", 10), PENDANT),  # carte hors du récapitulatif
    ]
    entites = catalogue_de_base() + [morceau("2", "a", "epique", MOI, PENDANT)]
    historique = ecoutes("d", 4, AVANT) + ecoutes("d", 2, PENDANT) + ecoutes("2", 1, PENDANT)
    r = recap(historique, {ARTISTE_D: AVANT, id_carte("morceau", "sim:track:2"): PENDANT}, entites, journal)
    assert r.xp == {"palier_maitrise": 10, "nouvelle_carte": 60} and r.xp_totale == 70
    assert carte_de_la_cle(GainXP("palier_maitrise", "palier:album:sim:album:1:or", 1)) == "album:sim:album:1"


# --- Quelle fenêtre ---


def test_aucune_fenetre_si_rien_ne_s_est_passe():
    rien = recap(ecoutes("a", 3, AVANT), {ARTISTE: AVANT})
    assert not rien.activite and fenetre(rien, INTERVALLE) is None
    prets = BoostersPrets(1, 2, BORNE + timedelta(hours=2), nouveaux=False)
    assert fenetre(recap([], {}, boosters=prets), INTERVALLE) is None  # déjà prêts à la dernière visite


def test_fenetre_reduite_pour_un_booster_devenu_pret():
    prets = BoostersPrets(1, 2, BORNE + timedelta(hours=2), nouveaux=True)
    r = recap([], {}, boosters=prets)
    assert fenetre(r, INTERVALLE) == "reduite"
    page = recapitulatif_html(r, [], [], BORNE, complete=False)
    assert "1 booster horaire prêt" in page and "Prochaine recharge dans 2 h" in page


def test_import_echoue_ou_suspendu():
    message = "Import de vos écoutes suspendu"
    seul = recap([], {}, probleme_import=message)
    assert fenetre(seul, INTERVALLE) == "reduite" and message in recapitulatif_html(seul, [], [], BORNE, complete=False)
    rechargement = calculer(Periode(BORNE - timedelta(minutes=1), BORNE), MOI, [], [], {}, [], REGLAGES,
                            probleme_import=message)
    assert fenetre(rechargement, INTERVALLE) is None  # simple rechargement : pas répété
    avec_activite = recap(ecoutes("a", 1, PENDANT), {}, probleme_import=message)
    assert fenetre(avec_activite, INTERVALLE) == "complete"
    assert message in recapitulatif_html(avec_activite, [], [], BORNE)


ABSENCE = REGLAGES["catalogue"]["recapitulatif_absence_minutes"]


def test_fenetre_du_retour_sans_rien_de_nouveau():
    """Après au moins `recapitulatif_absence_minutes`, la fenêtre s'ouvre même sans rien de nouveau ; pas après
    un simple rechargement."""
    prets = BoostersPrets(1, 2, BORNE + timedelta(hours=2), nouveaux=False)
    rien = recap(ecoutes("a", 3, AVANT), {ARTISTE: AVANT}, boosters=prets)
    assert fenetre(rien, INTERVALLE, ABSENCE) == RETOUR
    rechargement = calculer(Periode(BORNE - timedelta(minutes=ABSENCE - 1), BORNE), MOI, [], [], {}, [], REGLAGES,
                            boosters=prets)
    assert fenetre(rechargement, INTERVALLE, ABSENCE) is None
    juste = calculer(Periode(BORNE - timedelta(minutes=ABSENCE), BORNE), MOI, [], [], {}, [], REGLAGES, boosters=prets)
    assert fenetre(juste, INTERVALLE, ABSENCE) == RETOUR
    page = recapitulatif_html(rien, [], [], BORNE, complete=False, retour=True)
    assert "Rien de nouveau depuis votre dernière visite" in page and "1 booster horaire prêt" in page
    # Quelque chose de neuf passe avant.
    assert fenetre(recap(ecoutes("a", 1, PENDANT), {}), INTERVALLE, ABSENCE) == "complete"


# --- Mémorisation en base : un seul onglet, rien ne se perd ---


def test_premier_passage_pose_le_repere_sans_rien_montrer():
    depot = DepotMemoire()
    assert depot.prendre_recapitulatif(MOI, "a", DEBUT, DEBUT, 600) is None
    assert depot.prendre_recapitulatif(MOI, "a", BORNE, BORNE, 600) == DEBUT


def test_pas_de_double_affichage_entre_deux_onglets():
    depot = DepotMemoire()
    depot.prendre_recapitulatif(MOI, "x", DEBUT, DEBUT, 600)
    assert depot.prendre_recapitulatif(MOI, "onglet-1", BORNE, BORNE, 600) == DEBUT
    assert depot.prendre_recapitulatif(MOI, "onglet-2", BORNE, BORNE + timedelta(seconds=5), 600) is None
    assert depot.clore_recapitulatif(MOI, "onglet-1")
    plus_tard = BORNE + timedelta(minutes=1)
    assert depot.prendre_recapitulatif(MOI, "onglet-2", plus_tard, plus_tard, 600) == BORNE  # la suite seulement


def test_recapitulatif_jamais_ferme_revient_sans_rien_perdre():
    depot = DepotMemoire()
    depot.prendre_recapitulatif(MOI, "x", DEBUT, DEBUT, 600)
    assert depot.prendre_recapitulatif(MOI, "onglet-1", BORNE, BORNE, 600) == DEBUT  # onglet quitté sans fermer
    plus_tard = BORNE + timedelta(minutes=11)
    assert depot.prendre_recapitulatif(MOI, "onglet-2", plus_tard, plus_tard, 600) == DEBUT  # même début
    assert not depot.clore_recapitulatif(MOI, "onglet-1")  # repris par l'autre onglet
    assert depot.clore_recapitulatif(MOI, "onglet-2")


def test_import_pendant_la_visite_avance_le_repere_sauf_recapitulatif_reserve():
    depot = DepotMemoire()
    depot.prendre_recapitulatif(MOI, "x", DEBUT, DEBUT, 600)
    depot.prendre_recapitulatif(MOI, "onglet-1", BORNE, BORNE, 600)
    depot.avancer_recapitulatif(MOI, BORNE + timedelta(hours=1))  # réservé : la période est gardée
    depot.clore_recapitulatif(MOI, "onglet-1")
    depot.avancer_recapitulatif(MOI, BORNE + timedelta(hours=2))
    assert depot.prendre_recapitulatif(MOI, "o", BORNE, BORNE, 600) == BORNE + timedelta(hours=2)


def test_date_d_import_gardee_avec_les_ecoutes():
    depot = DepotMemoire()
    depot.enregistrer_ecoutes(MOI, ecoutes("a", 1, AVANT), PENDANT)
    assert depot.historique(MOI)[0].importee_le == PENDANT
    assert depot.historique(MOI) == ecoutes("a", 1, AVANT)  # la date d'import n'entre pas dans les comparaisons


def test_boosters_en_attente():
    depot = DepotMemoire()
    joueur = depot.joueur_par_spotify("sp-recap", "Camille")
    assert jeu.boosters_en_attente(depot, joueur, BORNE, REGLAGES) is None  # boosters horaires pas encore débloqués
    depot.gagner_xp(joueur, [progression.gain_apercu(REGLAGES["progression"]["xp"]["tutoriel"])], BORNE)
    prets = jeu.boosters_en_attente(depot, joueur, BORNE, REGLAGES, depuis=BORNE - timedelta(days=2))
    assert prets.horaires == prets.reserve and prets.nouveaux and prets.prochain > BORNE
    assert not jeu.boosters_en_attente(depot, joueur, BORNE, REGLAGES, depuis=BORNE).nouveaux


# --- Dépôt Supabase et migration ---


class FauxClient:
    def __init__(self, reponse=None):
        self.rpcs, self.lignes, self.reponse = [], [], reponse

    def rpc(self, nom, parametres):
        self.rpcs.append((nom, parametres))
        return self

    def table(self, nom):
        return self

    def upsert(self, lignes, **options):
        self.lignes = lignes
        return self

    def execute(self):
        return type("Reponse", (), {"data": self.reponse})()


def test_recapitulatif_dans_supabase():
    client = FauxClient(DEBUT.isoformat())
    assert DepotSupabase(client).prendre_recapitulatif(MOI, "j", BORNE, BORNE, 600) == DEBUT
    nom, parametres = client.rpcs[0]
    assert nom == "prendre_recapitulatif" and parametres["p_jeton"] == "j" and parametres["p_bail_s"] == 600
    assert DepotSupabase(FauxClient(None)).prendre_recapitulatif(MOI, "j", BORNE, BORNE, 600) is None
    assert DepotSupabase(FauxClient(True)).clore_recapitulatif(MOI, "j") is True
    client = FauxClient()
    DepotSupabase(client).avancer_recapitulatif(MOI, BORNE)
    assert client.rpcs == [("avancer_recapitulatif", {"p_joueur": MOI, "p_moment": BORNE.isoformat()})]
    client = FauxClient([{}])
    DepotSupabase(client).enregistrer_ecoutes(MOI, ecoutes("a", 1, AVANT), PENDANT)
    assert client.lignes[0]["importee_le"] == PENDANT.isoformat()


def test_migration_recapitulatif():
    migration = (RACINE / "supabase" / "migrations" / "20261226090000_recapitulatif_absence.sql").read_text(encoding="utf-8")
    schema = (RACINE / "supabase" / "schema.sql").read_text(encoding="utf-8")
    code = re.sub(r"--.*", "", migration)
    assert code.strip().startswith("begin;") and code.strip().endswith("commit;")
    assert "raise exception" in code and "for update" in code
    for interdit in ("truncate", "drop ", "delete from"):
        assert interdit not in code.lower(), interdit
    bloc = migration[migration.index("alter table joueurs add column if not exists recap_vu_jusqu_au"):migration.index("\ncommit;")]
    assert bloc.strip() in schema  # même bloc dans le schéma complet
    for fonction in ("prendre_recapitulatif", "clore_recapitulatif", "avancer_recapitulatif"):
        assert f"create or replace function {fonction}(" in code and "to service_role" in code


# --- Dans l'app ---


def fenetre_ouverte(app: AppTest) -> str | None:
    corps = [m.value for m in app.markdown if "mt-recap-defile" in m.value]
    return corps[0] if corps else None


def outils(app: AppTest) -> AppTest:
    app.segmented_control(key="onglet").set_value("admin").run()
    return app


def absence(app: AppTest) -> AppTest:
    next(b for b in outils(app).button if b.label == "🛠️ Simuler une absence").click().run()
    assert not app.exception
    return app


def test_aucune_fenetre_au_retour_si_rien_ne_s_est_passe():
    from test_app import joueur_connecte

    app = joueur_connecte(mode_apercu=True)
    assert fenetre_ouverte(app) is None  # premier passage : le repère est posé
    retour = AppTest.from_file("../app.py")
    retour.session_state["joueur_id"] = app.session_state["joueur_id"]
    retour.run()
    assert not retour.exception and fenetre_ouverte(retour) is None


def test_retour_apres_une_absence_puis_gain_de_niveau():
    from test_app import joueur_connecte
    from test_montee_niveau import fenetre as fenetre_niveau, niveau_du_joueur

    app = absence(joueur_connecte(mode_apercu=True))
    corps = fenetre_ouverte(app)
    assert corps is not None and "écoutes importées" in corps
    # Montée de niveau pendant que le récapitulatif est ouvert : elle attend sa fermeture.
    depart = niveau_du_joueur(app)
    next(n for n in app.number_input if n.label == "XP à ajouter").set_value(depart.xp_manquante).run()
    next(b for b in app.button if b.label == "🛠️ Ajouter l'XP").click().run()
    assert fenetre_ouverte(app) is not None and fenetre_niveau(app) is None
    next(b for b in app.button if b.key == "recap_fermer").click().run()
    assert not app.exception
    assert fenetre_ouverte(app) is None
    assert f"Niv. {depart.niveau} → " in fenetre_niveau(app)


def test_un_seul_onglet_affiche_le_recapitulatif():
    from test_app import joueur_connecte

    app = absence(joueur_connecte(mode_apercu=True))
    assert fenetre_ouverte(app) is not None
    autre = AppTest.from_file("../app.py")
    autre.session_state["joueur_id"] = app.session_state["joueur_id"]
    autre.run()
    assert not autre.exception and fenetre_ouverte(autre) is None  # déjà affiché dans le premier onglet
    next(b for b in app.button if b.key == "recap_fermer").click().run()
    encore = AppTest.from_file("../app.py")
    encore.session_state["joueur_id"] = app.session_state["joueur_id"]
    encore.run()
    assert fenetre_ouverte(encore) is None  # vu : plus jamais montré


def test_aucune_carte_inconnue_devoilee_dans_la_fenetre():
    """Les créations pas encore obtenues n'apparaissent que masquées : « ??? », type et rareté."""
    from test_app import joueur_connecte

    app = joueur_connecte(mode_apercu=True)
    joueur = app.session_state["joueur_id"]
    # Un autre joueur n'a pas encore créé ces cartes : l'absence de ce joueur les crée.
    import streamlit as st

    st.cache_resource.clear()
    app = AppTest.from_file("../app.py")
    app.secrets["MODE_APERCU"] = "true"
    app.session_state["joueur_id"] = joueur
    corps = fenetre_ouverte(absence(app.run()))
    recap = app.session_state["recap"][2]
    assert recap.creees_masquees, "l'absence doit créer des cartes que le joueur n'a pas"
    tuiles = corps.split('class="mt-carte mt-inconnue"')[1:]
    assert len(tuiles) == min(len(recap.creees_masquees), 8 - len(recap.creees_possedees[:8]))
    for tuile in tuiles:
        nom = re.search(r'class="mt-nom[^"]*">(.*?)</div>', tuile).group(1)
        assert MASQUE in nom and "sim:" not in tuile


def test_onglet_reste_ouvert_compte_comme_une_nouvelle_visite(monkeypatch):
    """Navigateur du téléphone : revenir sur l'onglet après l'absence minimum rouvre le récapitulatif."""
    from test_app import joueur_connecte

    app = joueur_connecte(mode_apercu=True)
    assert fenetre_ouverte(app) is None  # premier passage : le repère est posé
    app.run()
    assert fenetre_ouverte(app) is None  # action juste après : rien

    # Le joueur revient après l'absence minimum : sa dernière action et sa dernière visite reculent d'autant.
    recul = timedelta(minutes=ABSENCE + 1)
    vrai = DepotMemoire.prendre_recapitulatif

    def prendre(self, joueur_id, *args):
        ligne = self._recaps.get(joueur_id)
        if ligne and ligne["vu"] is not None:
            ligne["vu"] -= recul
        return vrai(self, joueur_id, *args)

    monkeypatch.setattr(DepotMemoire, "prendre_recapitulatif", prendre)
    app.session_state["derniere_action"] = datetime.now(timezone.utc) - recul
    app.run()
    assert not app.exception
    corps = fenetre_ouverte(app)
    assert corps is not None and "Rien de nouveau depuis votre dernière visite" in corps
