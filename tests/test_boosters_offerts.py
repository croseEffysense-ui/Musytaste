"""Boosters offerts par l'administrateur à tous les joueurs (section 4.1 du document de conception) :
un booster du jour de plus, qui ne consomme pas le booster du jour ni ne change son compte à rebours."""

import random
import re
import uuid
from datetime import timedelta
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from musytaste import jeu, parcours
from musytaste.admin import AccesRefuse
from musytaste.depot import DepotMemoire, DepotSupabase
from musytaste.suppression import JoueurInconnu
from musytaste.jeu import CATALOGUE_COMMUN, MON_CATALOGUE, BoosterDejaOuvert, CatalogueTropPetit, ouvrir_booster_quotidien
from joueurs_de_test import cartes_attendues
from test_boosters_du_jour import MAINTENANT, REGLAGES, ecoutes_de_chaque_rarete, joueur_avec_ecoutes

ADMIN = "admin-1"
RACINE = Path(__file__).resolve().parent.parent
MIGRATION = (RACINE / "supabase/migrations/20261217090000_boosters_offerts.sql").read_text(encoding="utf-8")
SCHEMA = (RACINE / "supabase/schema.sql").read_text(encoding="utf-8")


def avec_admin(depot: DepotMemoire) -> DepotMemoire:
    depot.administrateur = ADMIN
    return depot


def ouvrir(depot, joueur, catalogue, type_booster=CATALOGUE_COMMUN, offert=None, moment=MAINTENANT):
    return ouvrir_booster_quotidien(depot, joueur, catalogue, REGLAGES, random.Random(1), moment,
                                    type_booster=type_booster, offert=offert)


# --- Seul l'administrateur offre ---


@pytest.mark.parametrize("joueur, admin_id", [("autre", ADMIN), (ADMIN, None), (None, ADMIN)])
def test_seul_l_administrateur_offre(joueur, admin_id):
    depot, _, _ = joueur_avec_ecoutes([])
    with pytest.raises(AccesRefuse):
        jeu.offrir_booster_a_tous(avec_admin(depot), joueur, admin_id, MAINTENANT)
    assert depot._offerts == []


def test_la_base_refuse_un_autre_administrateur():
    """Le secret ADMIN_JOUEUR_ID ne suffit pas : la base vérifie sa propre table `administrateur`."""
    depot, _, _ = joueur_avec_ecoutes([])
    depot.administrateur = "vrai-admin"
    with pytest.raises(AccesRefuse):
        jeu.offrir_booster_a_tous(depot, ADMIN, ADMIN, MAINTENANT)


def test_un_booster_offert_a_chaque_joueur_inscrit():
    depot, joueur, _ = joueur_avec_ecoutes([])
    autre = depot.joueur_par_spotify("sp2", "Autre")
    assert jeu.offrir_booster_a_tous(avec_admin(depot), ADMIN, ADMIN, MAINTENANT) == 3  # avec le créateur
    assert len(depot.boosters_offerts(joueur)) == len(depot.boosters_offerts(autre)) == 1
    nouveau = depot.joueur_par_spotify("sp3", "Arrivé après")
    assert depot.boosters_offerts(nouveau) == []  # inscrit après le don : rien


# --- Ouverture sans toucher au booster du jour ---


@pytest.mark.parametrize("type_offert", jeu.TYPES_QUOTIDIENS)
def test_booster_offert_apres_le_booster_du_jour_sans_changer_le_compte_a_rebours(type_offert):
    depot, joueur, catalogue = joueur_avec_ecoutes(ecoutes_de_chaque_rarete())
    ouvrir(depot, joueur, catalogue, MON_CATALOGUE)
    jeu.offrir_booster_a_tous(avec_admin(depot), ADMIN, ADMIN, MAINTENANT)
    [offert] = depot.boosters_offerts(joueur)
    plus_tard = MAINTENANT + timedelta(hours=2)
    ouvert = ouvrir(depot, joueur, catalogue, type_offert, offert, plus_tard)
    assert len(ouvert) == cartes_attendues(depot, joueur, type_offert, REGLAGES)
    assert depot.boosters_offerts(joueur) == []
    # Le booster du jour reste celui choisi, le suivant arrive toujours à minuit.
    assert jeu.choix_du_jour(depot, joueur, plus_tard, REGLAGES) == MON_CATALOGUE
    assert not jeu.booster_quotidien_disponible(depot, joueur, plus_tard, REGLAGES)
    assert jeu.booster_quotidien_disponible(depot, joueur, MAINTENANT + timedelta(days=1), REGLAGES)
    # Pas d'XP de booster du jour en plus (les cartes donnent la leur quand on les retourne).
    assert [g.source for g, _ in depot.journal_xp(joueur)].count("booster_quotidien") == 1


def test_booster_offert_avant_le_booster_du_jour_le_laisse_disponible():
    depot, joueur, catalogue = joueur_avec_ecoutes(ecoutes_de_chaque_rarete())
    jeu.offrir_booster_a_tous(avec_admin(depot), ADMIN, ADMIN, MAINTENANT)
    ouvrir(depot, joueur, catalogue, CATALOGUE_COMMUN, depot.boosters_offerts(joueur)[0])
    assert jeu.choix_du_jour(depot, joueur, MAINTENANT, REGLAGES) is None
    ouvrir(depot, joueur, catalogue, MON_CATALOGUE)
    assert jeu.choix_du_jour(depot, joueur, MAINTENANT, REGLAGES) == MON_CATALOGUE


def test_booster_offert_ouvert_une_seule_fois():
    depot, joueur, catalogue = joueur_avec_ecoutes(ecoutes_de_chaque_rarete())
    jeu.offrir_booster_a_tous(avec_admin(depot), ADMIN, ADMIN, MAINTENANT)
    [offert] = depot.boosters_offerts(joueur)
    ouvrir(depot, joueur, catalogue, offert=offert)
    with pytest.raises(BoosterDejaOuvert):
        ouvrir(depot, joueur, catalogue, offert=offert)


def test_booster_offert_a_un_autre_joueur_refuse():
    depot, joueur, catalogue = joueur_avec_ecoutes(ecoutes_de_chaque_rarete())
    jeu.offrir_booster_a_tous(avec_admin(depot), ADMIN, ADMIN, MAINTENANT)
    autre = depot.joueur_par_spotify("createur", None)
    with pytest.raises(BoosterDejaOuvert):
        ouvrir(depot, joueur, catalogue, offert=depot.boosters_offerts(autre)[0])


def test_deux_dons_deux_boosters_et_ils_restent_le_lendemain():
    depot, joueur, catalogue = joueur_avec_ecoutes(ecoutes_de_chaque_rarete())
    for _ in range(2):
        jeu.offrir_booster_a_tous(avec_admin(depot), ADMIN, ADMIN, MAINTENANT)
    premier, second = depot.boosters_offerts(joueur)
    lendemain = MAINTENANT + timedelta(days=1)
    ouvrir(depot, joueur, catalogue, offert=premier, moment=lendemain)
    assert depot.boosters_offerts(joueur) == [second]
    ouvrir(depot, joueur, catalogue, offert=second, moment=lendemain)
    assert depot.boosters_offerts(joueur) == []


def test_mon_catalogue_offert_demande_toujours_assez_de_cartes_ecoutees():
    depot, joueur, catalogue = joueur_avec_ecoutes([])
    jeu.offrir_booster_a_tous(avec_admin(depot), ADMIN, ADMIN, MAINTENANT)
    [offert] = depot.boosters_offerts(joueur)
    with pytest.raises(CatalogueTropPetit):
        ouvrir(depot, joueur, catalogue, MON_CATALOGUE, offert)
    assert depot.boosters_offerts(joueur) == [offert]  # rien n'est perdu
    ouvrir(depot, joueur, catalogue, CATALOGUE_COMMUN, offert)


def test_historique_des_dons_avec_les_ouvertures():
    depot, joueur, catalogue = joueur_avec_ecoutes(ecoutes_de_chaque_rarete())
    jeu.offrir_booster_a_tous(avec_admin(depot), ADMIN, ADMIN, MAINTENANT)
    jeu.offrir_booster_a_tous(depot, ADMIN, ADMIN, MAINTENANT + timedelta(hours=1))
    ouvrir(depot, joueur, catalogue, offert=depot.boosters_offerts(joueur)[0])
    recent, ancien = depot.offres(10)
    assert (recent.offert_le, recent.joueurs, recent.ouverts) == (MAINTENANT + timedelta(hours=1), 2, 0)
    assert (ancien.offert_le, ancien.joueurs, ancien.ouverts) == (MAINTENANT, 2, 1)
    assert depot.offres(1) == [recent]


# --- Supabase ---


class Reponse:
    def __init__(self, data):
        self.data = data


class Client:
    """Faux client Supabase : retient les appels de fonction, refuse comme la base un autre administrateur."""

    def __init__(self, refuser=False):
        self.rpcs, self.refuser = [], refuser

    def rpc(self, nom, parametres):
        self.rpcs.append((nom, parametres))
        client = self

        class Appel:
            def execute(self):
                if client.refuser:
                    raise RuntimeError("Musytaste : ce joueur n'est pas l'administrateur des réglages.")
                return Reponse(4)

        return Appel()


def test_supabase_offre_par_sa_fonction_et_traduit_le_refus():
    client = Client()
    assert DepotSupabase(client).offrir_booster_a_tous(ADMIN, MAINTENANT) == 4
    assert client.rpcs == [("offrir_booster_a_tous", {"p_admin": ADMIN, "p_moment": MAINTENANT.isoformat()})]
    with pytest.raises(AccesRefuse):
        DepotSupabase(Client(refuser=True)).offrir_booster_a_tous(ADMIN, MAINTENANT)


def test_migration_et_schema():
    for texte in (MIGRATION, SCHEMA):
        assert "create table if not exists boosters_offerts (" in texte
        assert "function offrir_booster_a_tous(p_admin uuid, p_moment timestamptz)" in texte
        assert "security definer" in texte
        assert "from administrateur where joueur_id = p_admin" in texte
        assert "revoke execute on function offrir_booster_a_tous(uuid, timestamptz) from public, anon, authenticated;" in texte
        assert "grant select on boosters_offerts to service_role;" in texte
    assert "delete from" not in MIGRATION and "drop table" not in MIGRATION


# --- Écrans ---


@pytest.fixture
def base(monkeypatch) -> list:
    """Le dépôt en mémoire de l'app (rempli au premier affichage)."""
    st.cache_resource.clear()
    st.cache_data.clear()
    crees, vrai = [], DepotMemoire.__init__

    def init(self):
        vrai(self)
        crees.append(self)

    monkeypatch.setattr(DepotMemoire, "__init__", init)
    return crees


def admin_app() -> AppTest:
    app = AppTest.from_file("../app.py")
    app.secrets["ADMIN_JOUEUR_ID"] = ADMIN
    app.session_state["joueur_id"] = ADMIN
    app.session_state["ecran"] = "admin"
    return app.run()


def section(app: AppTest):
    return next(e for e in app.expander if e.label == "Offrir un booster à tous")


def test_ecran_admin_offre_apres_confirmation(base):
    app = admin_app()
    depot = base[0]
    depot.joueur_par_spotify("sp1", "Un joueur")
    next(b for b in section(app).button if b.label.startswith("🎁 Offrir")).click().run()
    next(b for b in section(app).button if b.label == "Annuler").click().run()
    assert depot._offerts == []  # annulé : rien
    next(b for b in section(app).button if b.label.startswith("🎁 Offrir")).click().run()
    next(b for b in section(app).button if b.label == "Confirmer").click().run()
    assert not app.exception
    assert len(depot._offerts) == 1
    assert any("Booster offert à 1 joueur." in s.value for s in app.success)
    assert any("offert à 1 joueur · ouvert par 0" in c.value for c in section(app).caption)


def test_un_joueur_ne_voit_pas_le_bouton_d_offre(base):
    app = AppTest.from_file("../app.py")
    app.secrets["ADMIN_JOUEUR_ID"] = ADMIN
    app.session_state["joueur_id"] = "autre-joueur"
    app.session_state["ecran"] = "admin"
    app.run()
    assert not any(e.label == "Offrir un booster à tous" for e in app.expander)


def test_le_joueur_ouvre_son_booster_offert_apres_celui_du_jour(base):
    from test_app import BOUTON_OUVRIR, booster, expander, ouvrir as ouvrir_dans_l_app, remplir_catalogue

    remplir_catalogue()
    depot = base[0]
    app = AppTest.from_file("../app.py")
    joueur = depot.joueur_par_spotify(f"sp-{uuid.uuid4()}", "Joueur")
    depot._etapes[joueur] = parcours.TERMINE  # parcours d'arrivée fini : la section Boosters est visible
    app.session_state["joueur_id"] = joueur
    app.run()
    ouvrir_dans_l_app(app)  # booster du jour
    depot.administrateur = ADMIN
    jeu.offrir_booster_a_tous(depot, ADMIN, ADMIN, MAINTENANT)
    app.run()
    assert expander(app, "Boosters").label == "Boosters (1)"
    bouton = next(b for b in app.button if b.label == "🎁 Ouvrir un booster offert (1)")
    bouton.click().run()
    assert booster(app)["etat"] == "choix"
    assert any("Booster offert" in m.value for m in app.markdown)
    ouvrir_dans_l_app(app, CATALOGUE_COMMUN)
    assert not app.exception
    assert depot.boosters_offerts(joueur) == []
    assert len(app.session_state["booster"]) == cartes_attendues(depot, joueur, CATALOGUE_COMMUN, REGLAGES)
    app.session_state["booster"] = None
    app.run()
    assert expander(app, "Boosters").label == "Boosters (0)"
    assert booster(app)["etat"] == "vide"  # compte à rebours du booster du jour, inchangé
    assert not any(b.label == BOUTON_OUVRIR for b in app.button)


# --- Booster offert à un seul joueur (section « Joueurs » de l'onglet Administrateur) ---

MIGRATION_UN = (RACINE / "supabase/migrations/20261221090000_booster_offert_a_un_joueur.sql").read_text(encoding="utf-8")


def test_booster_offert_a_un_seul_joueur_qui_l_ouvre_quand_il_veut():
    depot, joueur, catalogue = joueur_avec_ecoutes(ecoutes_de_chaque_rarete())
    autre = depot.joueur_par_spotify("sp2", "Autre")
    ouvrir(depot, joueur, catalogue)  # booster du jour déjà ouvert
    don = jeu.offrir_booster(avec_admin(depot), ADMIN, joueur, ADMIN, MAINTENANT)
    assert depot.boosters_offerts(joueur) == [don] and depot.boosters_offerts(autre) == []
    ouvert = ouvrir(depot, joueur, catalogue, offert=don, moment=MAINTENANT + timedelta(hours=1))
    assert len(ouvert) == cartes_attendues(depot, joueur, CATALOGUE_COMMUN, REGLAGES)
    assert depot.boosters_offerts(joueur) == []
    with pytest.raises(BoosterDejaOuvert):
        ouvrir(depot, joueur, catalogue, offert=don)


@pytest.mark.parametrize("joueur, admin_id", [("autre", ADMIN), (ADMIN, None), (None, ADMIN)])
def test_seul_l_administrateur_offre_a_un_joueur(joueur, admin_id):
    depot, cible, _ = joueur_avec_ecoutes([])
    with pytest.raises(AccesRefuse):
        jeu.offrir_booster(avec_admin(depot), joueur, cible, admin_id, MAINTENANT)
    depot.administrateur = "vrai-admin"  # le secret ne suffit pas : la base vérifie sa table
    with pytest.raises(AccesRefuse):
        jeu.offrir_booster(depot, ADMIN, cible, ADMIN, MAINTENANT)
    assert depot._offerts == []


def test_pas_de_booster_pour_un_joueur_inconnu():
    depot, _, _ = joueur_avec_ecoutes([])
    with pytest.raises(JoueurInconnu):
        jeu.offrir_booster(avec_admin(depot), ADMIN, "joueur-supprime", ADMIN, MAINTENANT)
    assert depot._offerts == []


def test_supabase_offre_a_un_joueur_par_sa_fonction():
    class Client:
        def __init__(self, erreur=None):
            self.appels, self.erreur = [], erreur

        def rpc(self, nom, parametres):
            self.appels.append((nom, parametres))
            client = self

            class Requete:
                def execute(self):
                    if client.erreur:
                        raise client.erreur
                    return type("Reponse", (), {"data": 7})()

            return Requete()

    client = Client()
    assert DepotSupabase(client).offrir_booster(ADMIN, "j1", MAINTENANT) == 7
    assert client.appels == [("offrir_booster", {"p_admin": ADMIN, "p_joueur": "j1", "p_moment": MAINTENANT.isoformat()})]
    with pytest.raises(AccesRefuse):
        DepotSupabase(Client(Exception("Musytaste : ce joueur n'est pas l'administrateur des réglages."))).offrir_booster(
            ADMIN, "j1", MAINTENANT)
    with pytest.raises(JoueurInconnu):
        DepotSupabase(Client(Exception("Musytaste : joueur inconnu."))).offrir_booster(ADMIN, "j1", MAINTENANT)


def test_migration_et_schema_du_don_a_un_joueur():
    debut, fin = "-- Booster offert à un seul joueur", "-- Fin du bloc du booster offert à un joueur."
    extrait = lambda t: t[t.index(debut):t.index(fin) + len(fin)]  # noqa: E731
    assert extrait(SCHEMA) == extrait(MIGRATION_UN)
    fonction = extrait(SCHEMA)
    assert "security definer" in fonction and "from administrateur where joueur_id = p_admin" in fonction
    assert "revoke execute on function offrir_booster(uuid, uuid, timestamptz) from public, anon, authenticated;" in fonction
    code = re.sub(r"--.*", "", MIGRATION_UN).lower()
    assert code.strip().startswith("begin;") and code.strip().endswith("commit;")
    assert "raise exception 'migration 20261217090000" in code  # garde-fou
    for interdit in ("truncate", "delete from", "drop "):
        assert interdit not in code, interdit
