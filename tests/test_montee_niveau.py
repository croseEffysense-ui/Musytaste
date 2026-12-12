"""Fenêtre « Gain de niveau » (section 6.3 du document de conception) : contenu (`musytaste.montee_niveau`,
`interface.montee_niveau_html`), une seule annonce par montée de niveau (`joueurs.niveau_annonce`), annonce
différée pendant un booster ; et plus aucun « booster du jour » / « quotidien » dans les textes affichés."""

import ast
import json
import re
from pathlib import Path

from streamlit.testing.v1 import AppTest

from interface import montee_niveau_html
from musytaste import admin, deblocages, montee_niveau, progression
from musytaste.depot import DepotMemoire, DepotSupabase
from musytaste.montee_niveau import StatChangee, annonce, annonce_en_attente, booster_termine, niveau_a_noter_sans_annonce
from musytaste.reglages import charger
from musytaste.stats_joueur import stat_joueur
from test_app import retournees  # noqa: F401 — fixture : cartes que le faux composant déclare retournées

REGLAGES = charger()
PRESENTATION = admin.charger_presentation()
STATS = PRESENTATION["statistiques"]
NOMS = PRESENTATION["noms"]
RACINE = Path(__file__).resolve().parent.parent
DEBLOCAGES = REGLAGES["progression"]["deblocages"]


def stats(a) -> dict[str, StatChangee]:
    return {s.cle: s for g in a.groupes for s in g.stats}


# --- Contenu ---


def test_passage_d_un_niveau():
    a = annonce(9, 10, REGLAGES, STATS)
    assert (a.avant, a.apres) == (9, 10)
    assert stats(a)["reserve.boosters_du_jour"] == StatChangee("reserve.boosters_du_jour", 1, 2, False)
    assert stats(a)["cartes_par_booster.mon_catalogue"] == StatChangee("cartes_par_booster.mon_catalogue", 5, 6, False)
    assert a.prochain == 15


def test_plusieurs_niveaux_d_un_coup_valeurs_cumulees():
    a = annonce(9, 25, REGLAGES, STATS)
    s = stats(a)
    # Liste de souhaits : 10 → 15 au niveau 10, puis → 20 au niveau 25 : une seule ligne, du départ à l'arrivée.
    assert s["liste_souhaits_max"] == StatChangee("liste_souhaits_max", 10, 20, False)
    for cle, stat in s.items():
        assert (stat.avant, stat.apres) == (stat_joueur(cle, 9, REGLAGES), stat_joueur(cle, 25, REGLAGES))
    assert list(a.deblocages) == deblocages.nouveaux_deblocages(9, 25, REGLAGES)


def test_statistiques_changees_et_inchangees_separees():
    a = annonce(9, 10, REGLAGES, STATS)
    changees = set(stats(a))
    for cle in (c for g in STATS["groupes"] for c in g["cles"]):
        change = stat_joueur(cle, 9, REGLAGES) != stat_joueur(cle, 10, REGLAGES)
        assert (cle in changees) == change, cle
    assert "recharge.boosters_du_jour" not in changees  # 24 h aux deux niveaux : rien n'en est dit
    # Un niveau qui ne change aucune statistique : pas de section « Statistiques » du tout.
    assert annonce(5, 6, REGLAGES, STATS).groupes == ()


def test_regroupement_par_theme_dans_l_ordre_de_l_onglet_niveau():
    a = annonce(9, 25, REGLAGES, STATS)
    ordre = [g["titre"] for g in STATS["groupes"]]
    assert [g.titre for g in a.groupes] == [t for t in ordre if t in {g.titre for g in a.groupes}]
    for groupe in a.groupes:
        cles = next(g["cles"] for g in STATS["groupes"] if g["titre"] == groupe.titre)
        assert all(s.cle in cles for s in groupe.stats)


def test_statistique_debloquee_par_ce_niveau():
    a = annonce(DEBLOCAGES["echanges"] - 1, DEBLOCAGES["echanges"], REGLAGES, STATS)
    assert stats(a)["echanges_par_jour"].debloquee
    # Encore verrouillée à l'arrivée : rien n'en est dit (l'onglet « Niveau » la montre « 🔒 »).
    assert "echanges_par_jour" not in stats(annonce(1, DEBLOCAGES["echanges"] - 1, REGLAGES, STATS))


def test_fonctionnalites_debloquees_listees():
    seuil = DEBLOCAGES["echanges"]
    assert [d.fonction for d in annonce(seuil - 1, seuil, REGLAGES, STATS).deblocages] == [
        f for f, n in DEBLOCAGES.items() if n == seuil]
    assert annonce(9, 10, REGLAGES, STATS).deblocages and not annonce(10, 11, REGLAGES, STATS).deblocages


def test_html_de_la_fenetre():
    corps = montee_niveau_html(annonce(9, 10, REGLAGES, STATS), NOMS, STATS["libelles"])
    assert "Niv. 9 → 10" in corps
    assert "🔓 Débloqué" in corps and NOMS["fabrication_commune"] in corps
    assert f'{STATS["libelles"]["reserve.boosters_du_jour"]["long"]}</span><span class="mt-stat-valeur">1 → 2' in corps
    assert "10 cartes → 15 cartes" in corps  # unité de la présentation
    # Nouveautés et statistiques défilent ensemble ; le titre et le bouton « Fermer » restent hors de ce bloc.
    defile = corps[corps.index('class="mt-montee-defile"'):corps.index('class="mt-montee-prochain"')]
    assert "Débloqué" in defile and "1 → 2" in defile and "Niv. 9" not in defile
    assert "Prochaine amélioration au niveau 15" in corps
    seuil = DEBLOCAGES["echanges"]
    assert "🔒 → 3" in montee_niveau_html(annonce(seuil - 1, seuil, REGLAGES, STATS), NOMS, STATS["libelles"])


def test_html_sans_nouveaute_ni_statistique():
    corps = montee_niveau_html(annonce(10, 11, REGLAGES, STATS), NOMS, STATS["libelles"])
    assert "Niv. 10 → 11" in corps
    assert "Débloqué" not in corps and "Statistiques" not in corps
    assert "ne changent pas" not in corps  # rien n'est dit des statistiques inchangées


# --- Moment de l'annonce ---


def test_annonce_en_attente():
    assert annonce_en_attente(6, 5, booster_en_cours=False) == (5, 6)
    assert annonce_en_attente(7, 5, booster_en_cours=False) == (5, 7)  # une seule fenêtre « 5 → 7 »
    assert annonce_en_attente(5, 5, booster_en_cours=False) is None
    assert annonce_en_attente(4, 5, booster_en_cours=False) is None  # baisse : rien
    assert annonce_en_attente(6, None, booster_en_cours=False) is None  # joueur d'avant la fenêtre


def test_annonce_differee_pendant_un_booster():
    assert annonce_en_attente(6, 5, booster_en_cours=True) is None
    assert not booster_termine(7, {0, 1, 2})
    assert not booster_termine(7, set(range(6)))  # la carte des Vinyles reste face cachée
    assert booster_termine(7, set(range(7)))  # avance rapide comprise
    assert annonce_en_attente(6, 5, booster_en_cours=not booster_termine(7, set(range(7)))) == (5, 6)


def test_niveau_a_noter_sans_annonce():
    assert niveau_a_noter_sans_annonce(12, None) == 12  # pas d'annonce rétroactive
    assert niveau_a_noter_sans_annonce(3, 8) == 3  # niveau baissé (outil d'aperçu)
    assert niveau_a_noter_sans_annonce(8, 8) is None and niveau_a_noter_sans_annonce(9, 8) is None


def test_une_seule_annonce_par_montee_de_niveau_meme_apres_un_rechargement():
    depot = DepotMemoire()
    joueur = depot.joueur_par_spotify("sp-camille", "Camille")
    assert depot.niveau_annonce(joueur) == 1  # nouveau joueur : tout est annoncé
    assert depot.niveau_annonce("joueur-d-avant") is None
    niveau = 3
    assert annonce_en_attente(niveau, depot.niveau_annonce(joueur), False) == (1, 3)
    # App fermée sans fermer la fenêtre : rien n'est noté, elle revient à la visite suivante.
    assert annonce_en_attente(niveau, depot.niveau_annonce(joueur), False) == (1, 3)
    depot.noter_niveau_annonce(joueur, 3)  # fenêtre fermée
    assert annonce_en_attente(niveau, depot.niveau_annonce(joueur), False) is None  # rechargement : rien


# --- Dépôt Supabase et migration ---


class FauxClient:
    def __init__(self, lignes):
        self.lignes, self.mises_a_jour = lignes, []

    def table(self, nom):
        client = self

        class Requete:
            def select(self, colonnes):
                return self

            def update(self, valeurs):
                client.mises_a_jour.append((nom, valeurs))
                return self

            def eq(self, *args):
                return self

            def limit(self, n):
                return self

            def execute(self):
                return type("Reponse", (), {"data": client.lignes})()

        return Requete()


def test_niveau_annonce_dans_supabase():
    assert DepotSupabase(FauxClient([{"niveau_annonce": 4}])).niveau_annonce("j") == 4
    assert DepotSupabase(FauxClient([{"niveau_annonce": None}])).niveau_annonce("j") is None
    assert DepotSupabase(FauxClient([])).niveau_annonce("j") is None
    client = FauxClient([])
    DepotSupabase(client).noter_niveau_annonce("j", 6)
    assert client.mises_a_jour == [("joueurs", {"niveau_annonce": 6})]


def test_migration_niveau_annonce():
    migration = (RACINE / "supabase" / "migrations" / "20261225090000_niveau_annonce.sql").read_text(encoding="utf-8")
    schema = (RACINE / "supabase" / "schema.sql").read_text(encoding="utf-8")
    code = re.sub(r"--.*", "", migration)
    assert code.strip().startswith("begin;") and code.strip().endswith("commit;")
    for texte in (code, schema):
        # Sans valeur par défaut d'abord (null pour les joueurs inscrits), puis 1 pour les nouveaux.
        ajout = "alter table joueurs add column if not exists niveau_annonce int check (niveau_annonce >= 1);"
        defaut = "alter table joueurs alter column niveau_annonce set default 1;"
        assert ajout in texte and defaut in texte and texte.index(ajout) < texte.index(defaut)
    for interdit in ("truncate", "drop ", "delete from", "update "):
        assert interdit not in code.lower(), interdit


# --- Dans l'app ---


def fenetre(app: AppTest) -> str | None:
    """Le corps de la fenêtre « Gain de niveau », si elle est ouverte."""
    corps = [h.proto.body for h in app.get("html") if 'class="mt-montee"' in h.proto.body]
    return corps[0] if corps else None


def ajouter_xp(app: AppTest, montant: int) -> AppTest:
    app.segmented_control(key="onglet").set_value("admin").run()  # outils de test de l'aperçu
    next(n for n in app.number_input if n.label == "XP à ajouter").set_value(montant).run()
    next(b for b in app.button if b.label == "🛠️ Ajouter l'XP").click().run()
    assert not app.exception
    return app


def niveau_du_joueur(app: AppTest) -> progression.EtatNiveau:
    from test_app import bandeau

    return progression.etat_niveau(bandeau(app)["xp"], REGLAGES)


def test_fenetre_une_seule_fois_meme_apres_un_rechargement():
    from test_app import joueur_connecte

    app = joueur_connecte(mode_apercu=True)
    assert fenetre(app) is None  # premier affichage : rien d'annoncé rétroactivement
    depart = niveau_du_joueur(app)
    ajouter_xp(app, depart.xp_manquante)
    assert f"Niv. {depart.niveau} → {depart.niveau + 1}" in fenetre(app)
    assert not app.toast  # l'ancien bandeau de notification a disparu
    joueur = app.session_state["joueur_id"]
    # Page rechargée sans fermer la fenêtre : elle revient.
    recharge = AppTest.from_file("../app.py")
    recharge.session_state["joueur_id"] = joueur
    recharge.run()
    assert f"Niv. {depart.niveau} → {depart.niveau + 1}" in fenetre(recharge)
    next(b for b in recharge.button if b.label == "Fermer").click().run()
    assert fenetre(recharge) is None
    recharge.run()
    assert fenetre(recharge) is None
    encore = AppTest.from_file("../app.py")
    encore.session_state["joueur_id"] = joueur
    encore.run()
    assert fenetre(encore) is None  # fermée : plus jamais annoncée


def test_fenetre_differee_jusqu_a_la_derniere_carte_du_booster(retournees):
    from test_app import joueur_connecte, ouvrir

    app = joueur_connecte(mode_apercu=True)
    depart = niveau_du_joueur(app)
    ajouter_xp(app, depart.xp_manquante - 1)  # le booster horaire fera monter de niveau à son ouverture
    assert fenetre(app) is None
    app.segmented_control(key="onglet").set_value("collection").run()
    ouvrir(app)
    booster = app.session_state["booster"]
    assert niveau_du_joueur(app).niveau > depart.niveau
    assert fenetre(app) is None  # cartes encore face cachée : la fenêtre attend
    retournees.extend(range(len(booster)))
    app.run()
    assert fenetre(app) is None  # la carte des Vinyles reste à retourner
    retournees.append(len(booster))
    app.run()
    assert not app.exception
    assert f"Niv. {depart.niveau} → " in fenetre(app)


# --- « Booster horaire » : plus de « booster du jour » ni de « quotidien » dans les textes affichés ---

MOTIF = re.compile(r"(?i)\bdu jour\b|\bquotidien")
# Textes sans rapport avec le booster horaire.
AUTORISES = {"Mission quotidienne", "Bonus de doublon hors plafond quotidien"}
INTERNE = re.compile(r"[\w.:<>-]+")  # clé ou valeur interne (« quotidien:<jour> », « booster_quotidien »)


def chaines_du_code(chemin: Path) -> list[str]:
    """Les chaînes d'un fichier Python (messages, libellés, HTML, JS), sans les docstrings."""
    arbre = ast.parse(chemin.read_text(encoding="utf-8"))
    docstrings = {
        id(n.body[0].value) for n in ast.walk(arbre)
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        and n.body and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)
    }
    return [n.value for n in ast.walk(arbre)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings]


def chaines_du_json(valeur) -> list[str]:
    if isinstance(valeur, dict):
        return [c for v in valeur.values() for c in chaines_du_json(v)]
    if isinstance(valeur, list):
        return [c for v in valeur for c in chaines_du_json(v)]
    return [valeur] if isinstance(valeur, str) else []


def test_plus_de_booster_du_jour_dans_les_textes_affiches():
    fichiers = [RACINE / "app.py", RACINE / "interface.py", *RACINE.glob("ecran_*.py"), *RACINE.glob("composant_*.py"),
                *(RACINE / "musytaste").glob("*.py")]
    textes = [(f.name, c) for f in fichiers for c in chaines_du_code(f)]
    for nom in ("reglages_admin.json", "reglages.json"):
        textes += [(nom, c) for c in chaines_du_json(json.loads((RACINE / "config" / nom).read_text(encoding="utf-8")))]
    trouves = [(f, ligne.strip()) for f, texte in textes for ligne in texte.splitlines()
               if MOTIF.search(ligne) and ligne.strip() not in AUTORISES and not INTERNE.fullmatch(ligne.strip())]
    assert trouves == []
    assert any("booster horaire" in c.lower() for _, c in textes)  # le test lit bien les textes
