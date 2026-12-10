"""Parcours d'arrivée (section 6.5 du document de conception) : machine à états, demandes de compte,
XP de tutoriel, booster de démo, migration, et le parcours complet joué dans l'app.

Adresses e-mail fictives seulement (domaine réservé .test)."""

import copy
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from interface import carte_annotee_html
from musytaste import coherence, demandes, demo, jeu, parcours, progression
from musytaste.admin import AccesRefuse
from musytaste.booster import tirer_booster
from musytaste.depot import DepotMemoire, DepotSupabase
from musytaste.reglages import charger
from test_app import BOUTON_OUVRIR, BOUTON_SIMULER, booster, cartes_affichees, composants, expander, ouvrir

REGLAGES = charger()
MAINTENANT = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
ADRESSE = "camille@exemple.test"
RACINE = Path(__file__).resolve().parent.parent
MIGRATION = (RACINE / "supabase" / "migrations" / "20261215090000_parcours_arrivee.sql").read_text(encoding="utf-8")
SCHEMA = (RACINE / "supabase" / "schema.sql").read_text(encoding="utf-8")
SPOTIFY = {"client_id": "abc", "redirect_uri": "http://127.0.0.1:8501"}
ADMIN = "joueur-admin"

V, A, C2, C3, F = (parcours.VISITEUR, parcours.DEMANDE_EN_ATTENTE, parcours.COMPTE_VALIDE,
                   parcours.CARTE_EXPLIQUEE, parcours.TERMINE)


# --- Machine à états ---


@pytest.mark.parametrize("etape,evenement,attendue", [
    (V, parcours.DEMANDE_ENVOYEE, A),
    (A, parcours.DEMANDE_REFUSEE, V),
    (A, parcours.COMPTE_CREE, C2),
    (C2, parcours.FENETRE_FERMEE, C3),
    (C3, parcours.BOOSTER_OUVERT, F),
])
def test_chaque_transition(etape, evenement, attendue):
    assert parcours.avancer(etape, evenement) == attendue


@pytest.mark.parametrize("etape", parcours.ETAPES)
@pytest.mark.parametrize("evenement", [parcours.DEMANDE_ENVOYEE, parcours.DEMANDE_REFUSEE, parcours.COMPTE_CREE,
                                       parcours.FENETRE_FERMEE, parcours.BOOSTER_OUVERT, "inconnu"])
def test_un_evenement_hors_de_son_etape_ne_change_rien(etape, evenement):
    if (etape, evenement) not in parcours.TRANSITIONS:
        assert parcours.avancer(etape, evenement) == etape


def test_un_joueur_ne_recule_jamais():
    # Seul le refus d'une demande ramène en arrière, et seulement avant la création du compte.
    for (depart, _), arrivee in parcours.TRANSITIONS.items():
        if parcours.rang(arrivee) < parcours.rang(depart):
            assert depart == A and arrivee == V
    for etape in parcours.ETAPES_JOUEUR:
        for evenement in (parcours.DEMANDE_REFUSEE, parcours.DEMANDE_ENVOYEE, parcours.COMPTE_CREE):
            assert parcours.avancer(etape, evenement) == etape
    assert parcours.plus_avancee(F, C2) == F and parcours.plus_avancee(C2, C3) == C3


def test_etape_inconnue_refusee():
    with pytest.raises(parcours.EtapeInconnue):
        parcours.rang("milieu")


@pytest.mark.parametrize("statut,etape", [
    (None, V), (parcours.EN_ATTENTE, A), (parcours.VALIDEE, A), (parcours.REFUSEE, V),
])
def test_etape_du_visiteur_d_apres_sa_demande(statut, etape):
    assert parcours.etape_visiteur(statut) == etape


NIVEAU_BOOSTER = REGLAGES["progression"]["niveau_booster_quotidien"]
# (étape, niveau) → éléments visibles ; les autres sont cachés.
VISIBLES = {
    (V, 1): {"demo", "creer_un_compte"},
    (A, 1): {"demo", "demande_en_cours"},
    (C2, 1): {"bandeau", "navigation", "a_obtenir", "exemples", "tutoriel"},
    (C3, NIVEAU_BOOSTER - 1): {"bandeau", "navigation", "a_obtenir", "aides"},
    (C3, NIVEAU_BOOSTER): {"bandeau", "navigation", "a_obtenir", "aides", "boosters"},
    (F, 1): {"bandeau", "navigation", "a_obtenir", "aides", "boosters", "ma_collection"},
}


@pytest.mark.parametrize("etape,niveau", VISIBLES)
def test_elements_visibles_a_chaque_etape(etape, niveau):
    v = parcours.visibles(etape, niveau, REGLAGES)
    assert {nom for nom, oui in vars(v).items() if oui} == VISIBLES[(etape, niveau)]


def test_un_element_debloque_ne_disparait_pas_en_avancant():
    ordre = [(V, 1), (A, 1), (C2, 1), (C3, NIVEAU_BOOSTER), (F, NIVEAU_BOOSTER)]
    joueur = {"bandeau", "navigation", "a_obtenir", "aides", "boosters", "ma_collection"}
    for (e1, n1), (e2, n2) in zip(ordre, ordre[1:]):
        avant = {k for k, oui in vars(parcours.visibles(e1, n1, REGLAGES)).items() if oui} & joueur
        apres = {k for k, oui in vars(parcours.visibles(e2, n2, REGLAGES)).items() if oui}
        assert avant <= apres, (e1, e2)


# --- Réglages ---


def test_xp_de_tutoriel_fait_passer_au_niveau_du_booster():
    xp = REGLAGES["progression"]["xp"]["tutoriel"]
    assert progression.etat_niveau(0, REGLAGES).niveau < NIVEAU_BOOSTER
    assert progression.etat_niveau(xp, REGLAGES).niveau >= NIVEAU_BOOSTER
    assert coherence.parcours(REGLAGES) == []


@pytest.mark.parametrize("modif,attendu", [
    (lambda r: r["progression"]["xp"].update(tutoriel=1), "ne suffit pas"),
    (lambda r: r["progression"].update(niveau_booster_quotidien=3), "ne suffit pas"),
    (lambda r: r["progression"].update(niveau_booster_quotidien=0), "entre 1 et le niveau maximum"),
    (lambda r: r["progression"]["paliers"][0]["debloque"].append("booster_quotidien"), "table des paliers"),
    (lambda r: r["parcours"]["demo"]["cartes_par_rarete"].pop("rare"), "par rareté"),
    (lambda r: r["parcours"].update(exemples_progression_pct=[0]), "entre 1 et 100"),
    (lambda r: r["parcours"]["carte_exemple"].update(palier="diamant"), "carte annotée"),
])
def test_regle_de_coherence_du_parcours(modif, attendu):
    reglages = copy.deepcopy(REGLAGES)
    modif(reglages)
    assert any(attendu in p for p in coherence.parcours(reglages))


def test_reglages_du_parcours_dans_l_ecran_d_administration():
    from musytaste import admin

    chemins = {c.chemin: c.section for c in admin.champs(REGLAGES)}
    assert chemins["progression.niveau_booster_quotidien"] == "Parcours d'arrivée"
    assert chemins["progression.xp.tutoriel"] == "Parcours d'arrivée"


# --- Booster de démo et cartes d'exemple ---


def test_jeu_de_demo_fictif_et_stable():
    cartes = demo.jeu_de_demo(REGLAGES)
    assert cartes == demo.jeu_de_demo(REGLAGES)  # toujours le même
    assert len(cartes) == sum(REGLAGES["parcours"]["demo"]["cartes_par_rarete"].values())
    assert {c.rarete for c in cartes} == set(REGLAGES["raretes"]["ordre"])
    assert all(demo.est_exemple(c.id) for c in cartes)
    assert not any(demo.est_exemple(i) for i in ("artiste:spotify:artist:x", "morceau:sim:track:1"))


def test_booster_de_demo_sans_aucun_effet_en_base():
    import random

    cartes = demo.jeu_de_demo(REGLAGES)
    for graine in range(200):  # « à l'infini » : chaque ouverture est un tirage pur
        tirees = tirer_booster("demo", cartes, REGLAGES, random.Random(graine))
        assert len(tirees) == len(REGLAGES["boosters"]["demo"]["emplacements"])
        assert all(t in cartes and t.tirages == 0 for t in tirees)  # tirage pur : aucun dépôt en jeu


def test_cartes_d_exemple_masquees():
    exemples = demo.exemples_a_obtenir(REGLAGES)
    assert len(exemples) == len(REGLAGES["parcours"]["exemples_progression_pct"])
    for e in exemples:
        assert e.carte.nom == "???" and ":" not in e.carte.id and demo.est_exemple(e.carte_id)


def test_carte_annotee_complete():
    exemple = demo.carte_exemple(REGLAGES)
    code = carte_annotee_html(exemple.carte, exemple.maitrise, exemple.progression, REGLAGES)
    assert exemple.maitrise.palier == REGLAGES["parcours"]["carte_exemple"]["palier"]
    for texte in (exemple.carte.nom, exemple.carte.album, exemple.carte.sous_titre, "Contour et couleur",
                  "Couleur du nom", "Jauge de maîtrise", 'class="mt-jauge"', "Album lié", "Artiste lié"):
        assert texte in code, texte
    # Plus de médaille : le palier se lit dans la couleur du nom, les points dans la jauge.
    assert f'class="mt-nom mt-p-{exemple.maitrise.palier}"' in code
    assert " %</b>" in code and "pts</b>" not in code and "mt-badge-palier" not in code
    assert len(re.findall(r'class="mt-num[ "]', code)) == 16  # 8 numéros sur la carte, 8 dans la légende


# --- Demandes de compte ---


def depot_avec_admin() -> DepotMemoire:
    depot = DepotMemoire()
    depot.administrateur = ADMIN
    return depot


@pytest.mark.parametrize("texte", ["", "   ", "pas-une-adresse", "a@b", "a b@c.test", "x" * 250 + "@c.test"])
def test_adresse_refusee(texte):
    with pytest.raises(demandes.AdresseInvalide):
        demandes.envoyer(DepotMemoire(), texte, MAINTENANT)


def test_demande_en_attente_avec_adresse_nettoyee():
    depot = DepotMemoire()
    jeton, demande = demandes.envoyer(depot, "  Camille@Exemple.TEST ", MAINTENANT)
    assert demande.statut == parcours.EN_ATTENTE
    assert depot.demandes_en_attente()[0].email == ADRESSE
    assert demandes.du_visiteur(depot, jeton).id == demande.id
    assert demandes.du_visiteur(depot, jeton).email is None  # le visiteur ne relit jamais l'adresse
    assert demandes.du_visiteur(depot, "autre") is None and demandes.du_visiteur(depot, None) is None


def test_meme_adresse_retrouve_sa_demande_sur_un_autre_appareil():
    depot = DepotMemoire()
    premier, demande = demandes.envoyer(depot, ADRESSE, MAINTENANT)
    second, encore = demandes.envoyer(depot, ADRESSE, MAINTENANT)
    assert encore.id == demande.id and len(depot.demandes_en_attente()) == 1
    assert demandes.du_visiteur(depot, second).id == demande.id
    assert demandes.du_visiteur(depot, premier) is None


def test_seul_l_administrateur_valide_ou_refuse():
    depot = depot_avec_admin()
    _, demande = demandes.envoyer(depot, ADRESSE, MAINTENANT)
    for joueur, admin_id in (("autre", ADMIN), (None, ADMIN), (ADMIN, ""), ("autre", "autre")):
        with pytest.raises(AccesRefuse):
            if admin_id == "autre":  # l'app croit à tort que c'est l'administrateur : la base refuse
                depot.traiter_demande(joueur, demande.id, parcours.VALIDEE, MAINTENANT)
            else:
                demandes.traiter(depot, joueur, admin_id, demande.id, parcours.VALIDEE, MAINTENANT)
    assert depot.demandes_en_attente()[0].statut == parcours.EN_ATTENTE
    demandes.traiter(depot, ADMIN, ADMIN, demande.id, parcours.VALIDEE, MAINTENANT)
    assert depot.demandes_en_attente() == []


def test_refus_efface_l_adresse():
    depot = depot_avec_admin()
    jeton, demande = demandes.envoyer(depot, ADRESSE, MAINTENANT)
    demandes.traiter(depot, ADMIN, ADMIN, demande.id, parcours.REFUSEE, MAINTENANT)
    assert depot._demandes[0]["email"] is None
    assert demandes.du_visiteur(depot, jeton).statut == parcours.REFUSEE
    # Une nouvelle demande est possible avec la même adresse.
    assert demandes.envoyer(depot, ADRESSE, MAINTENANT)[1].id != demande.id


def test_un_joueur_en_attente_ne_peut_pas_jouer():
    depot = depot_avec_admin()
    jeton, demande = demandes.envoyer(depot, ADRESSE, MAINTENANT)
    for vue in (None, demandes.du_visiteur(depot, jeton)):
        with pytest.raises(jeu.CompteNonValide):
            jeu.joueur_depuis_spotify(depot, "sp-camille", "Camille", vue)
    assert depot.joueur_existant("sp-camille") is None and depot._joueurs == {}
    demandes.traiter(depot, ADMIN, ADMIN, demande.id, parcours.REFUSEE, MAINTENANT)
    with pytest.raises(jeu.CompteNonValide, match="refusée"):
        jeu.joueur_depuis_spotify(depot, "sp-camille", "Camille", demandes.du_visiteur(depot, jeton))


def test_compte_cree_avec_une_demande_validee_qui_ne_sert_qu_une_fois():
    depot = depot_avec_admin()
    jeton, demande = demandes.envoyer(depot, ADRESSE, MAINTENANT)
    demandes.traiter(depot, ADMIN, ADMIN, demande.id, parcours.VALIDEE, MAINTENANT)
    joueur = jeu.joueur_depuis_spotify(depot, "sp-camille", "Camille", demandes.du_visiteur(depot, jeton))
    assert depot.etape_parcours(joueur) == C2
    assert depot._demandes[0]["joueur_id"] == joueur and depot._demandes[0]["email"] is None  # RGPD
    with pytest.raises(jeu.CompteNonValide):  # même demande, autre compte Spotify
        jeu.joueur_depuis_spotify(depot, "sp-autre", "Autre", demandes.du_visiteur(depot, jeton))
    # Le joueur se reconnecte, même sans demande : il est retrouvé, pas renvoyé au début.
    depot.fixer_etape_parcours(joueur, F)
    assert jeu.joueur_depuis_spotify(depot, "sp-camille", "Camille", None) == joueur
    assert depot.etape_parcours(joueur) == F


def test_les_joueurs_existants_ne_sont_pas_renvoyes_au_debut():
    depot = DepotMemoire()
    assert depot.etape_parcours("joueur-inscrit-avant") == F  # pas de fiche : joueur d'avant le parcours
    ancien = depot.joueur_par_spotify("sp-ancien", "Ancien")
    depot.fixer_etape_parcours(ancien, F)
    assert jeu.joueur_depuis_spotify(depot, "sp-ancien", "Ancien", None) == ancien
    assert depot.etape_parcours(ancien) == F


# --- XP de tutoriel et premier booster ---


def test_xp_de_tutoriel_donnee_une_seule_fois():
    depot = DepotMemoire()
    joueur = depot.joueur_par_spotify("sp", "Camille")
    xp = REGLAGES["progression"]["xp"]["tutoriel"]
    assert jeu.terminer_tutoriel(depot, joueur, REGLAGES, MAINTENANT) == (0, xp)
    assert depot.etape_parcours(joueur) == C3
    for _ in range(3):  # fenêtre rouverte, page rechargée, double appui
        assert jeu.terminer_tutoriel(depot, joueur, REGLAGES, MAINTENANT) == (xp, xp)
    assert [g.cle for g, _ in depot.journal_xp(joueur)] == [progression.CLE_TUTORIEL]


def test_premier_booster_termine_le_parcours():
    depot = DepotMemoire()
    joueur = depot.joueur_par_spotify("sp", "Camille")
    assert jeu.avancer_parcours(depot, joueur, parcours.BOOSTER_OUVERT) == C2  # trop tôt : rien
    jeu.terminer_tutoriel(depot, joueur, REGLAGES, MAINTENANT)
    assert jeu.avancer_parcours(depot, joueur, parcours.BOOSTER_OUVERT) == F
    assert jeu.avancer_parcours(depot, joueur, parcours.BOOSTER_OUVERT) == F


def test_outil_d_apercu_place_ou_reinitialise_sans_redonner_l_xp():
    depot = DepotMemoire()
    joueur = depot.joueur_par_spotify("sp", "Camille")
    jeu.placer_dans_le_parcours(depot, joueur, F, REGLAGES, MAINTENANT)
    xp = depot.xp_joueur(joueur)
    assert depot.etape_parcours(joueur) == F and xp == REGLAGES["progression"]["xp"]["tutoriel"]
    jeu.placer_dans_le_parcours(depot, joueur, C2, REGLAGES, MAINTENANT)
    assert depot.etape_parcours(joueur) == C2
    jeu.placer_dans_le_parcours(depot, joueur, C3, REGLAGES, MAINTENANT)
    assert depot.xp_joueur(joueur) == xp
    with pytest.raises(parcours.EtapeInconnue):
        depot.fixer_etape_parcours(joueur, V)  # un joueur n'est jamais un visiteur


# --- Supabase (faux client) ---


class Enregistreur:
    """Note les requêtes envoyées : (table, [(méthode, arguments)]), et les appels de fonctions SQL."""

    def __init__(self, donnees=None):
        self.requetes, self.rpcs, self.donnees = [], [], donnees or []

    def table(self, nom):
        appels, client = [], self
        self.requetes.append((nom, appels))

        class Requete:
            def __getattr__(self, methode):
                def appel(*args, **options):
                    appels.append((methode, args))
                    return self
                return appel

            def execute(self):
                return type("Reponse", (), {"data": client.donnees})()

        return Requete()

    def rpc(self, nom, parametres):
        self.rpcs.append((nom, parametres))
        if nom == "traiter_demande_compte" and parametres["p_admin"] != ADMIN:
            raise Exception("Musytaste : ce joueur n'est pas l'administrateur des réglages.")
        return self.table(None)


def test_supabase_etape_et_demandes():
    ligne = {"id": 1, "statut": "en_attente", "cree_le": MAINTENANT.isoformat(), "joueur_id": None,
             "email": ADRESSE, "etape_parcours": "carte_expliquee"}
    client = Enregistreur([ligne])
    depot = DepotSupabase(client)
    assert depot.etape_parcours("j") == C3
    depot.fixer_etape_parcours("j", F)
    assert ("update", ({"etape_parcours": F},)) in client.requetes[-1][1]
    assert depot.demande_par_empreinte("e").email is None  # jamais lue pour le visiteur
    assert ("select", ("id, statut, cree_le, joueur_id",)) in client.requetes[-1][1]
    assert depot.demandes_en_attente()[0].email == ADRESSE
    depot.traiter_demande(ADMIN, 1, parcours.VALIDEE, MAINTENANT)
    assert client.rpcs[-1][0] == "traiter_demande_compte"
    with pytest.raises(AccesRefuse):
        depot.traiter_demande("autre", 1, parcours.VALIDEE, MAINTENANT)
    depot.lier_demande(1, "j")
    assert ("update", ({"joueur_id": "j", "email": None},)) in client.requetes[-1][1]


def test_supabase_meme_interface_que_la_memoire():
    import inspect

    for nom in ("joueur_existant", "etape_parcours", "fixer_etape_parcours", "creer_demande",
                "demande_par_empreinte", "demandes_en_attente", "traiter_demande", "lier_demande"):
        assert inspect.signature(getattr(DepotMemoire, nom)) == inspect.signature(getattr(DepotSupabase, nom)), nom


# --- Migration ---


def sans_commentaires(texte: str) -> str:
    return re.sub(r"--.*", "", texte)


def test_migration_en_une_transaction_sans_perte():
    code = sans_commentaires(MIGRATION)
    assert code.strip().startswith("begin;") and code.strip().endswith("commit;")
    assert "raise exception 'Migration" in code  # garde-fou
    for interdit in ("truncate", "delete from", "drop table", "drop column"):
        assert interdit not in code.lower(), interdit


def test_migration_place_les_joueurs_existants_a_la_fin():
    code = sans_commentaires(MIGRATION)
    ajout = code.index("alter table joueurs add column if not exists etape_parcours text not null default 'termine'")
    defaut = code.index("alter table joueurs alter column etape_parcours set default 'compte_valide'")
    assert ajout < defaut  # les lignes existantes reçoivent « termine », les nouvelles « compte_valide »
    for etape in parcours.ETAPES_JOUEUR:
        assert f"'{etape}'" in code


def test_seule_la_fonction_change_le_statut_et_elle_verifie_l_administrateur():
    for texte in (MIGRATION, SCHEMA):
        code = sans_commentaires(texte)
        assert "revoke all on demandes_compte from public, anon, authenticated, service_role;" in code
        assert "grant update (empreinte, email, joueur_id) on demandes_compte to service_role;" in code
        assert "statut" not in re.search(r"grant insert \(([^)]*)\)", code).group(1)
        assert "security definer" in code
        assert "if not exists (select 1 from administrateur where joueur_id = p_admin) then" in code
        assert "email = case when p_statut = 'refusee' then null else email end" in code  # RGPD
        assert "joueur_id uuid references joueurs(id) on delete cascade" in code  # supprimée avec le compte
        assert "'tutoriel'" in code


def test_bloc_du_parcours_identique_dans_le_schema_et_la_migration():
    debut, fin = "-- Parcours d'arrivée : étape atteinte", "'tutoriel', 'apercu'));"
    extrait = lambda t: t[t.index(debut):t.index(fin, t.index(debut))]  # noqa: E731
    assert extrait(SCHEMA) == extrait(MIGRATION)


# --- Le parcours dans l'app ---


@pytest.fixture(autouse=True)
def base_neuve():
    st.cache_resource.clear()
    st.cache_data.clear()


@pytest.fixture
def base(monkeypatch) -> list:
    """Le dépôt en mémoire de l'app, pour vérifier ce qui est écrit (rempli au premier affichage)."""
    crees, vrai = [], DepotMemoire.__init__

    def init(self):
        vrai(self)
        crees.append(self)

    monkeypatch.setattr(DepotMemoire, "__init__", init)
    return crees


def etat(depot: DepotMemoire) -> dict:
    return {k: copy.deepcopy(v) for k, v in vars(depot).items() if not isinstance(v, type(threading.Lock()))}


def app_visiteur(**secrets) -> AppTest:
    app = AppTest.from_file("../app.py")
    for cle, valeur in secrets.items():
        app.secrets[cle] = valeur
    return app.run()


def test_visiteur_booster_de_demo_a_l_infini_sans_rien_ecrire(base):
    app = app_visiteur()
    avant = etat(base[0])
    for _ in range(5):
        ouvrir(app)
        assert len(booster(app)["cartes"]) == len(REGLAGES["boosters"]["demo"]["emplacements"])
        assert all(c.id.split(":", 1)[1].startswith("demo:") for c in app.session_state["booster"])
        next(b for b in app.button if b.label == "Nouveau booster (démo)").click().run()
    assert etat(base[0]) == avant  # ni joueur, ni booster, ni XP, ni Vinyles, ni compteur de tirages
    assert "joueur_id" not in app.session_state


def envoyer_demande(app: AppTest, adresse: str, depot: DepotMemoire) -> AppTest:
    """Demande déjà en base (envoyée avant le retrait du formulaire), rattachée à ce visiteur."""
    jeton, _ = demandes.envoyer(depot, adresse, datetime.now(timezone.utc))
    app.session_state["demande_jeton"] = jeton
    app.run()
    assert not app.exception
    return app


def test_plus_de_formulaire_de_demande(base):
    app = app_visiteur()
    next(b for b in app.button if b.label == "Créer un compte").click().run()
    assert not app.exception
    assert not app.text_input  # plus de champ e-mail
    assert not any(b.label == "Envoyer la demande" for b in app.button)
    assert "Retrouver mon e-mail Spotify" in [b.proto.label for b in app.get("link_button")]  # le lien reste
    assert not any("Elle ne sert qu'à valider" in c.value for c in app.caption)
    assert not base[0].demandes_en_attente()


def test_demande_existante_reste_en_attente(base, monkeypatch):
    app = envoyer_demande(app_visiteur(), ADRESSE, base[0])
    assert [d.email for d in base[0].demandes_en_attente()] == [ADRESSE]
    assert any("Demande de compte envoyée" in i.value for i in app.info)
    assert not any(b.label == "Créer un compte" for b in app.button)
    assert booster(app)["titre"] == "Booster démo"  # la démo reste disponible
    assert ADRESSE not in app_texte(app)  # l'adresse n'est jamais réaffichée au visiteur


def app_texte(app: AppTest) -> str:
    from test_app import textes_de_la_page

    return textes_de_la_page(app)


def admin_app() -> AppTest:
    app = AppTest.from_file("../app.py")
    app.secrets["ADMIN_JOUEUR_ID"] = ADMIN
    app.session_state["joueur_id"] = ADMIN
    app.session_state["ecran"] = "admin"
    return app.run()


def test_administrateur_voit_les_demandes_et_valide(base):
    envoyer_demande(app_visiteur(), ADRESSE, base[0])
    app = admin_app()
    section = expander(app, "Demandes de compte")
    assert ADRESSE in section.markdown[0].value
    assert any("User Management" in c.value for c in section.caption)  # rappel : l'ajouter chez Spotify
    next(b for b in section.button if b.label == "Valider").click().run()
    assert not app.exception
    assert base[0].demandes_en_attente() == []
    assert base[0]._demandes[0]["statut"] == parcours.VALIDEE


def test_un_autre_joueur_ne_voit_pas_les_demandes(base):
    envoyer_demande(app_visiteur(), ADRESSE, base[0])
    app = AppTest.from_file("../app.py")
    app.secrets["ADMIN_JOUEUR_ID"] = ADMIN
    app.session_state["joueur_id"] = "autre-joueur"
    app.session_state["ecran"] = "admin"
    app.run()
    assert ADRESSE not in app_texte(app)
    assert not any(e.label.startswith("Demandes de compte") for e in app.expander)


def simuler_spotify(monkeypatch, spotify_id: str) -> None:
    from musytaste import spotify

    monkeypatch.setattr(spotify, "echanger_code", lambda *a: {"access_token": "t", "refresh_token": "r"})
    monkeypatch.setattr(spotify, "profil", lambda jeton: {"id": spotify_id, "display_name": "Camille"})
    monkeypatch.setattr(spotify, "ecoutes_au_format_commun", lambda jeton, reglages: [])
    monkeypatch.setattr(spotify, "ecoutes_recentes", lambda jeton: [])


def retour_de_spotify(url: str) -> AppTest:
    app = AppTest.from_file("../app.py")
    app.secrets["spotify"] = SPOTIFY
    app.query_params["code"] = "un-code"
    app.query_params["state"] = parse_qs(urlparse(url).query)["state"][0]
    return app.run()


def lien(app: AppTest, libelle: str) -> str:
    return next(b.proto.url for b in app.get("link_button") if b.proto.label == libelle)


def test_spotify_sans_demande_validee_ne_cree_pas_de_joueur(base, monkeypatch):
    simuler_spotify(monkeypatch, "sp-camille")
    app = envoyer_demande(app_visiteur(spotify=SPOTIFY), ADRESSE, base[0])  # en attente
    retour = retour_de_spotify(lien(app, "Déjà un compte ? Se connecter avec Spotify"))
    assert not retour.exception
    assert "joueur_id" not in retour.session_state and base[0]._joueurs == {}
    assert any("Aucune demande" in w.value for w in retour.warning)


def test_parcours_complet(base, monkeypatch):
    """Étapes 0 à 4 : demande, validation, compte, carte touchée, fenêtre fermée, premier booster."""
    import composant_grille

    simuler_spotify(monkeypatch, "sp-camille")
    vrai = composant_grille.grille_cliquable

    def grille_cliquable(cartes_html, cle, classe="mt-grille"):
        vrai(cartes_html, cle, classe)
        if cle in ("grille_inconnues", "grille_exemples") and st.session_state.pop("_test_toucher", False):
            return cartes_html[0][0]
        return None

    monkeypatch.setattr(composant_grille, "grille_cliquable", grille_cliquable)

    # Un autre joueur (fictif) a déjà rempli le catalogue ; Camille, elle, n'a encore aucune écoute.
    remplir = AppTest.from_file("../app.py")
    remplir.secrets["MODE_APERCU"] = "true"
    remplir.run()
    next(b for b in remplir.button if b.label == BOUTON_SIMULER).click().run()

    # Étapes 0 et 1 : demande envoyée, puis validée par l'administrateur.
    visiteur = envoyer_demande(app_visiteur(spotify=SPOTIFY), ADRESSE, base[0])
    jeton = visiteur.session_state["demande_jeton"]
    next(b for b in expander(admin_app(), "Demandes de compte").button if b.label == "Valider").click().run()
    visiteur.run()
    assert any("accès est validé" in s.value for s in visiteur.success)

    # Étape 2 : le retour de Spotify crée le compte et ouvre l'écran Compte.
    app = retour_de_spotify(lien(visiteur, "Relier mon compte Spotify"))
    assert not app.exception
    joueur = app.session_state["joueur_id"]
    assert base[0].etape_parcours(joueur) == C2 and base[0]._demandes[0]["email"] is None
    assert app.session_state["ecran"] == "compte"
    assert any("Bienvenue" in i.value for i in app.info)
    app.segmented_control(key="onglet").set_value("collection").run()
    titres = [e.label for e in app.expander]
    assert titres == ["À obtenir (0)"]  # ni Boosters, ni Ma collection, ni Aides
    assert len(cartes_affichees(app)) == len(REGLAGES["parcours"]["exemples_progression_pct"])  # exemples

    # Étape 3 : une carte touchée s'affiche en grand avec la fenêtre explicative ; la fermer donne l'XP.
    app.session_state["_test_toucher"] = True
    app.run()
    assert not app.exception
    assert any("Carte d'exemple" in c.value for c in app.caption)
    assert any(b.label == "J'ai compris" for b in app.button)
    assert base[0].xp_joueur(joueur) == 0
    next(b for b in app.button if b.label == "J'ai compris").click().run()
    xp = REGLAGES["progression"]["xp"]["tutoriel"]
    assert base[0].xp_joueur(joueur) == xp and base[0].etape_parcours(joueur) == C3
    assert any("boosters du jour sont débloqués" in s.value for s in app.success)
    bandeau = composants(app, "musytaste_bandeau")[0]
    assert bandeau["gain"]["montant"] == xp and bandeau["niveau"] == NIVEAU_BOOSTER  # « +N XP » animé
    assert [e.label for e in app.expander][0].startswith("Boosters (1)")
    assert not any(e.label.startswith("Ma collection") for e in app.expander)
    app.run()  # rechargée : rien de plus
    assert base[0].xp_joueur(joueur) == xp

    # Étape 4 : le premier booster dévoile « Ma collection » ; tout reste après reconnexion.
    ouvrir(app)
    assert base[0].etape_parcours(joueur) == F
    assert any(e.label.startswith("Ma collection") for e in app.expander)
    assert jeton and base[0]._demandes[0]["joueur_id"] == joueur

    retour = AppTest.from_file("../app.py")
    retour.session_state["joueur_id"] = joueur  # autre appareil, reconnu par le cookie de session
    retour.run()
    assert any(e.label.startswith("Ma collection") for e in retour.expander)


def test_a_obtenir_avec_les_ecoutes_puis_fenetre_rouverte_sans_xp(base, monkeypatch):
    import composant_grille

    vrai = composant_grille.grille_cliquable

    def grille_cliquable(cartes_html, cle, classe="mt-grille"):
        vrai(cartes_html, cle, classe)
        if cle == "grille_inconnues" and st.session_state.pop("_test_toucher", False):
            return cartes_html[0][0]
        return None

    monkeypatch.setattr(composant_grille, "grille_cliquable", grille_cliquable)
    app = AppTest.from_file("../app.py")
    app.secrets["MODE_APERCU"] = "true"
    app.run()
    next(b for b in app.button if b.label == "🛠️ Nouveau joueur fictif, au début du parcours").click().run()
    joueur = app.session_state["joueur_id"]
    assert base[0].etape_parcours(joueur) == C2 and app.session_state["ecran"] == "compte"
    app.segmented_control(key="onglet").set_value("collection").run()
    inconnues = cartes_affichees(expander(app, "À obtenir"))
    assert inconnues and all("mt-inconnue" in c for c in inconnues)  # ses vraies cartes, pas d'exemples
    assert not any(e.label.startswith(("Boosters", "Ma collection")) for e in app.expander)
    app.session_state["_test_toucher"] = True
    app.run()
    assert any("Pas encore dans votre collection" in c.value for c in app.caption)
    next(b for b in app.button if b.label == "J'ai compris").click().run()
    xp = base[0].xp_joueur(joueur)

    # Outil d'aperçu : remis au début, il peut rouvrir la fenêtre, sans regagner l'XP.
    next(b for b in app.button if b.label == "🛠️ Réinitialiser le parcours").click().run()
    assert base[0].etape_parcours(joueur) == C2
    app.segmented_control(key="onglet").set_value("collection").run()
    app.session_state["_test_toucher"] = True
    app.run()
    next(b for b in app.button if b.label == "J'ai compris").click().run()
    assert base[0].xp_joueur(joueur) == xp and base[0].etape_parcours(joueur) == C3


def test_outil_de_parcours_cache_hors_apercu():
    app = AppTest.from_file("../app.py")
    app.session_state["joueur_id"] = f"joueur-{uuid.uuid4()}"
    app.run()
    assert not any("parcours" in b.label for b in app.button)
    app.secrets["MODE_APERCU"] = "true"
    app.run()
    assert any(b.label == "🛠️ Réinitialiser le parcours" for b in app.button)
    assert app.selectbox(key=f"apercu_etape_{F}").options


def test_bouton_ouvrir_absent_avant_le_tutoriel(base):
    app = AppTest.from_file("../app.py")
    app.secrets["MODE_APERCU"] = "true"
    app.run()
    next(b for b in app.button if b.label == BOUTON_SIMULER).click().run()  # catalogue rempli
    next(b for b in app.button if b.label == "🛠️ Nouveau joueur fictif, au début du parcours").click().run()
    app.segmented_control(key="onglet").set_value("collection").run()
    assert not any(b.label == BOUTON_OUVRIR for b in app.button)  # booster quotidien pas encore débloqué
