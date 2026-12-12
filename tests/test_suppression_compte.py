"""Suppression d'un compte joueur (section 7.3 du document de conception) : un test par règle.

Joueurs et catalogue fictifs, dans DepotMemoire (même interface que DepotSupabase) ; la fonction SQL est
vérifiée par lecture de la migration et du schéma.
"""

import copy
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from musytaste import jeu, sessions
from musytaste.admin import AccesRefuse, Modification
from musytaste.catalogue import Entite
from musytaste.depot import BoosterEnCours, DepotMemoire, DepotSupabase
from musytaste.ecoutes import EcouteHistorique
from musytaste.progression import GainXP
from musytaste.reglages import charger
from musytaste.suppression import (
    CarteRetiree,
    CompteAdministrateur,
    ConfirmationIncorrecte,
    JoueurInconnu,
    cartes_a_retirer,
    confirmation_valide,
)
from musytaste.vinyles import MouvementVinyles

REGLAGES = charger()
UTC = timezone.utc
MAINTENANT = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
AVANT = MAINTENANT - timedelta(days=3)
RACINE = Path(__file__).resolve().parent.parent
SCHEMA = (RACINE / "supabase" / "schema.sql").read_text(encoding="utf-8")
MIGRATION = (RACINE / "supabase" / "migrations" / "20261220090000_suppression_compte.sql").read_text(encoding="utf-8")
SANS_COMMENTAIRES = lambda t: re.sub(r"--.*", "", t)  # noqa: E731

# Données fictives du joueur supprimé, faciles à retrouver si elles restaient quelque part.
SPOTIFY_ALICE, NOM_ALICE, PSEUDO_ALICE = "sp-alice-fictive", "Alice Fictive", "AliceZ"


def artiste(id_: str) -> Entite:
    return Entite("artiste", id_, f"Artiste {id_}", "commune")


def album(id_: str, *artistes: str) -> Entite:
    return Entite("album", id_, f"Album {id_}", "commune", artistes=artistes)


def morceau(id_: str, album_id: str, *artistes: str) -> Entite:
    return Entite("morceau", id_, f"Morceau {id_}", "commune", artistes=artistes, album_id=album_id, duree_ms=200_000)


def ecoute(morceau_id: str, moment: datetime = AVANT) -> EcouteHistorique:
    return EcouteHistorique(morceau_id, moment, 180, "simulation", "haute")


class Partie:
    """Alice (le compte à supprimer), Bob et leurs cartes. Alice a une session ouverte."""

    def __init__(self):
        self.depot = DepotMemoire()
        self.alice = self.depot.joueur_par_spotify(SPOTIFY_ALICE, NOM_ALICE)
        self.bob = self.depot.joueur_par_spotify("sp-bob", "Bob")
        self.depot.definir_pseudo(self.alice, PSEUDO_ALICE)
        self.depot.definir_pseudo(self.bob, "Bob")
        self.jeton = sessions.ouvrir_session(self.depot, self.alice, MAINTENANT)
        self.jeton_bob = sessions.ouvrir_session(self.depot, self.bob, MAINTENANT)

    def cree(self, joueur: str, *entites: Entite) -> None:
        self.depot.enregistrer_lot(list(entites), joueur, AVANT)

    def possede(self, joueur: str, carte_id: str) -> None:
        self.depot.ajouter_carte(joueur, carte_id, 6, AVANT)

    def supprimer_alice(self, confirmation: str = PSEUDO_ALICE):
        return jeu.supprimer_mon_compte(self.depot, self.alice, self.jeton, confirmation, None, MAINTENANT)

    def catalogue(self) -> dict[str, Entite]:
        return {e.carte_id: e for e in self.depot.entites_catalogue()}


def etat(depot: DepotMemoire) -> dict:
    """Tout l'état du dépôt (sauf ses verrous), pour comparer avant et après."""
    return copy.deepcopy({k: v for k, v in vars(depot).items() if k not in DepotMemoire._HORS_ETAT})


# --- Règle 1 : cartes créées par le joueur supprimé ---


def test_carte_creee_et_possedee_seulement_par_le_joueur_est_supprimee():
    p = Partie()
    p.cree(p.alice, artiste("a1"), album("al1", "a1"), morceau("m1", "al1", "a1"))
    for carte in ("artiste:a1", "album:al1", "morceau:m1"):
        p.possede(p.alice, carte)
    p.depot.enregistrer_ecoutes(p.alice, [ecoute("m1")])
    bilan = p.supprimer_alice()
    assert p.catalogue() == {}
    assert (bilan.cartes_retirees, bilan.cartes_gardees) == (3, 0)


def test_carte_possedee_par_un_autre_joueur_est_gardee_et_anonymisee():
    p = Partie()
    p.cree(p.alice, artiste("a1"), album("al1", "a1"), morceau("m1", "al1", "a1"))
    p.depot.compter_tirages(["morceau:m1", "morceau:m1"])
    p.possede(p.alice, "morceau:m1")
    p.possede(p.bob, "morceau:m1")
    bilan = p.supprimer_alice()
    garde = p.catalogue()["morceau:m1"]
    assert garde.cree_par is None and garde.cree_le == AVANT  # « joueur supprimé », date gardée
    assert garde.tirages == 2  # compteur global inchangé
    # Son album et son artiste restent aussi : la carte gardée en a besoin.
    assert set(p.catalogue()) == {"artiste:a1", "album:al1", "morceau:m1"}
    assert (bilan.cartes_retirees, bilan.cartes_gardees) == (0, 3)


def test_carte_sans_possesseur_mais_ecoutee_par_un_autre_joueur_est_gardee():
    p = Partie()
    p.cree(p.alice, artiste("a1"), album("al1", "a1"), morceau("m1", "al1", "a1"), morceau("m2", "al1", "a1"))
    p.depot.enregistrer_ecoutes(p.bob, [ecoute("m1")])  # pré-maîtrise de Bob sur m1, al1 et a1
    p.supprimer_alice()
    assert set(p.catalogue()) == {"artiste:a1", "album:al1", "morceau:m1"}  # m2, que personne n'a écouté, part
    assert all(e.cree_par is None for e in p.catalogue().values())


def test_carte_possedee_par_un_autre_garde_ce_dont_elle_a_besoin_seulement():
    p = Partie()
    p.cree(p.alice, artiste("a1"), artiste("a2"), album("al1", "a1"), morceau("m1", "al1", "a1", "a2"),
           album("al2", "a2"), morceau("m2", "al2", "a2"))
    p.possede(p.bob, "album:al2")
    p.supprimer_alice()
    # al2 possédé : gardé avec son artiste a2. m2 (pas possédé, pas écouté) part, comme m1, al1 et a1.
    assert set(p.catalogue()) == {"album:al2", "artiste:a2"}


def test_liens_morceau_album_artiste_coherents_apres_suppression():
    p = Partie()
    p.cree(p.alice, artiste("a1"), artiste("a2"), album("al1", "a1"), morceau("m1", "al1", "a1"))
    p.cree(p.bob, album("al9", "a2"), morceau("m9", "al9", "a2", "a1"))  # Bob crédite les artistes d'Alice
    p.cree(p.alice, morceau("m3", "al9", "a2"))  # morceau d'Alice sur l'album de Bob
    p.supprimer_alice()
    catalogue = p.catalogue()
    # a1 et a2 restent : un morceau et un album gardés (créés par Bob) les créditent.
    assert {"artiste:a1", "artiste:a2", "album:al9", "morceau:m9"} <= set(catalogue)
    assert "morceau:m1" not in catalogue and "album:al1" not in catalogue and "morceau:m3" not in catalogue
    for e in catalogue.values():
        if e.categorie == "morceau":
            assert f"album:{e.album_id}" in catalogue
        assert all(f"artiste:{a}" in catalogue for a in e.artistes)


def test_premier_tirage_anonymise_dans_tout_le_catalogue():
    p = Partie()
    p.cree(p.bob, artiste("b1"))
    p.cree(p.alice, artiste("a1"))
    p.possede(p.bob, "artiste:a1")
    p.depot.marquer_premier_tirage(["artiste:b1", "artiste:a1"], p.alice, AVANT)
    p.supprimer_alice()
    for carte_id in ("artiste:b1", "artiste:a1"):
        e = p.catalogue()[carte_id]
        assert e.premier_tirage_par is None and e.premier_tirage_le == AVANT  # date gardée : plus re-marquable
    assert p.catalogue()["artiste:b1"].cree_par == p.bob  # carte d'un autre : son créateur ne change pas


def test_regle_des_cartes_a_retirer_seule():
    entites = [
        Entite("artiste", "a1", "A", "commune", cree_par="j"),
        Entite("album", "al1", "Al", "commune", artistes=("a1",), cree_par="j"),
        Entite("morceau", "m1", "M", "commune", artistes=("a1",), album_id="al1", cree_par="j"),
        Entite("artiste", "x", "X", "commune", cree_par="autre"),
    ]
    assert cartes_a_retirer("j", entites, set(), set()) == {"artiste:a1", "album:al1", "morceau:m1"}
    assert cartes_a_retirer("j", entites, set(), {"m1"}) == set()          # écouté par un autre
    assert cartes_a_retirer("j", entites, {"artiste:a1"}, set()) == {"album:al1", "morceau:m1"}


# --- Règle 2 : données personnelles supprimées complètement ---


def test_aucune_donnee_personnelle_ne_reste():
    p = Partie()
    d, alice = p.depot, p.alice
    p.cree(alice, artiste("a1"), album("al1", "a1"), morceau("m1", "al1", "a1"))
    p.possede(p.bob, "artiste:a1")
    d.enregistrer_ecoutes(alice, [ecoute("m1")])
    d.enregistrer_jeton_spotify(alice, "jeton-fictif")
    d.fixer_etape_parcours(alice, "termine")
    d.gagner_xp(alice, [GainXP("tutoriel", "tutoriel:carte_expliquee", 50)], AVANT)
    d.mouvementer_vinyles(alice, [MouvementVinyles("apercu", "apercu:1", 30, None, None, AVANT)], AVANT)
    d.ouvrir_booster(alice, "catalogue_commun", "quotidien:2026-12-17", ["morceau:m1", "album:al1"], 6,
                     {"morceau:m1": 5}, 2, AVANT, [], [])
    d.marquer_premier_tirage(["artiste:a1"], alice, AVANT)
    # Ancienne administratrice : ses modifications de réglages restent, sans son nom.
    d.administrateur = alice
    d.offrir_booster_a_tous(alice, AVANT)
    d.modifier_reglages(alice, [Modification("boosters.cartes", 5, 6)], AVANT)
    d.administrateur = p.bob

    p.supprimer_alice()

    texte = repr(etat(d))
    for trace in (alice, SPOTIFY_ALICE, NOM_ALICE, PSEUDO_ALICE, "jeton-fictif", p.jeton, sessions.empreinte(p.jeton)):
        assert trace not in texte, trace
    assert d.historique_reglages(10)[0].auteur is None
    assert d.collection(alice) == {} and d.historique(alice) == [] and d.journal_xp(alice) == []
    assert d.fiche_joueur(alice) == (None, 0, 0) and d.jeton_spotify(alice) is None
    # Bob garde tout ce qui est à lui.
    assert d.collection(p.bob) == {"artiste:a1": 1} and d.pseudo_joueur(p.bob) == "Bob"
    assert sessions.joueur_de_session(d, p.jeton_bob, MAINTENANT) == p.bob


def test_le_pseudo_redevient_libre_et_un_rappel_sans_identite_est_ajoute():
    p = Partie()
    p.supprimer_alice()
    assert not p.depot.pseudo_pris(PSEUDO_ALICE)
    assert p.depot.rappels_suppression() == [MAINTENANT]  # une date, rien d'autre
    assert [f.id for f in p.depot.liste_joueurs()] == [p.bob]


# --- Règle 3 : pas d'empreinte gardée, nouveau compte possible tout de suite ---


def test_un_compte_supprime_peut_etre_recree_tout_de_suite_et_repart_de_zero():
    p = Partie()
    p.cree(p.alice, artiste("a1"))
    p.possede(p.alice, "artiste:a1")
    p.supprimer_alice()
    nouveau = jeu.joueur_depuis_spotify(p.depot, SPOTIFY_ALICE, NOM_ALICE)
    assert nouveau != p.alice
    assert p.depot.collection(nouveau) == {} and p.depot.xp_joueur(nouveau) == 0
    assert p.depot.etape_parcours(nouveau) == "compte_valide"  # début du parcours d'arrivée


# --- Règle 4 : opération sûre ---


def test_transaction_annulee_si_erreur_au_milieu(monkeypatch):
    p = Partie()
    p.cree(p.alice, artiste("a1"), album("al1", "a1"), morceau("m1", "al1", "a1"))
    p.possede(p.alice, "morceau:m1")
    p.depot.enregistrer_ecoutes(p.alice, [ecoute("m1")])

    def panne(*_):  # les données personnelles sont déjà effacées quand les cartes sont traitées
        raise RuntimeError("panne au milieu")

    monkeypatch.setattr(p.depot, "_retirer_cartes", panne)
    avant = etat(p.depot)
    with pytest.raises(RuntimeError):
        p.supprimer_alice()
    assert etat(p.depot) == avant
    assert sessions.joueur_de_session(p.depot, p.jeton, MAINTENANT) == p.alice


def test_impossible_de_supprimer_le_compte_d_un_autre():
    p = Partie()
    avant = etat(p.depot)
    # Bob, connecté, vise le compte d'Alice : sa session n'est pas celle d'Alice.
    with pytest.raises(AccesRefuse):
        jeu.supprimer_mon_compte(p.depot, p.alice, p.jeton_bob, PSEUDO_ALICE, None, MAINTENANT)
    with pytest.raises(AccesRefuse):
        p.depot.supprimer_compte(p.alice, sessions.empreinte(p.jeton_bob), PSEUDO_ALICE, MAINTENANT)
    with pytest.raises(AccesRefuse):  # sans session
        jeu.supprimer_mon_compte(p.depot, p.alice, None, PSEUDO_ALICE, None, MAINTENANT)
    with pytest.raises(AccesRefuse):  # session expirée
        p.depot.supprimer_compte(p.alice, sessions.empreinte(p.jeton), PSEUDO_ALICE, MAINTENANT + timedelta(days=31))
    with pytest.raises(AccesRefuse):  # un joueur qui n'est pas l'administrateur
        jeu.supprimer_un_joueur(p.depot, p.bob, p.alice, PSEUDO_ALICE, None, MAINTENANT)
    p.depot.administrateur = p.bob
    with pytest.raises(AccesRefuse):  # administrateur du secret, mais pas de la base
        p.depot.supprimer_joueur_par_admin(p.alice, p.bob, "Bob", MAINTENANT)
    p.depot.administrateur = None
    assert etat(p.depot) == avant


def test_confirmation_par_le_pseudo():
    p = Partie()
    with pytest.raises(ConfirmationIncorrecte):
        p.supprimer_alice("Alice")
    assert p.depot.pseudo_joueur(p.alice) == PSEUDO_ALICE
    p.supprimer_alice("  alicez ")  # majuscules et espaces autour ignorés
    assert p.depot.pseudo_joueur(p.alice) is None
    assert confirmation_valide("supprimer", None)  # sans pseudo : le mot SUPPRIMER


def test_suppression_refusee_pendant_une_ouverture_de_booster():
    p = Partie()
    p.depot._ouvertures.add(p.alice)  # Alice ouvre un booster dans un autre onglet
    with pytest.raises(BoosterEnCours):
        p.supprimer_alice()
    assert p.depot.pseudo_joueur(p.alice) == PSEUDO_ALICE


def test_carte_retiree_ne_peut_plus_etre_tiree_et_un_tirage_simultane_la_garde():
    p = Partie()
    p.cree(p.alice, artiste("a1"), artiste("a2"))
    # Bob tire a2 juste avant la suppression : elle est à lui, donc gardée.
    p.depot.ouvrir_booster(p.bob, "catalogue_commun", "bob:1", ["artiste:a2"], 6, {}, 0, AVANT)
    p.supprimer_alice()
    assert set(p.catalogue()) == {"artiste:a2"}
    # Bob tire a1 avec un catalogue lu avant la suppression : refusé, rien n'est enregistré.
    avant = etat(p.depot)
    with pytest.raises(CarteRetiree):
        p.depot.ouvrir_booster(p.bob, "catalogue_commun", "bob:2", ["artiste:a1", "artiste:a2"], 6, {}, 0, MAINTENANT)
    assert etat(p.depot) == avant
    # Réimporté plus tard par une écoute, l'élément peut de nouveau être tiré.
    p.cree(p.bob, artiste("a1"))
    assert p.depot.ouvrir_booster(p.bob, "catalogue_commun", "bob:3", ["artiste:a1"], 6, {}, 0, MAINTENANT)


# --- Administrateur ---


def test_l_administrateur_ne_peut_pas_supprimer_son_compte():
    p = Partie()
    with pytest.raises(CompteAdministrateur):  # désigné par le secret
        jeu.supprimer_mon_compte(p.depot, p.alice, p.jeton, PSEUDO_ALICE, p.alice, MAINTENANT)
    p.depot.administrateur = p.alice  # désigné dans la base
    with pytest.raises(CompteAdministrateur):
        p.supprimer_alice()
    with pytest.raises(CompteAdministrateur):  # ni par la section Joueurs
        jeu.supprimer_un_joueur(p.depot, p.alice, p.alice, PSEUDO_ALICE, p.alice, MAINTENANT)
    with pytest.raises(CompteAdministrateur):
        p.depot.supprimer_joueur_par_admin(p.alice, p.alice, PSEUDO_ALICE, MAINTENANT)
    assert p.depot.pseudo_joueur(p.alice) == PSEUDO_ALICE


def test_l_administrateur_supprime_un_joueur_avec_les_memes_regles():
    p = Partie()
    p.depot.administrateur = p.bob
    p.cree(p.alice, artiste("a1"), artiste("a2"))
    p.possede(p.bob, "artiste:a2")
    with pytest.raises(ConfirmationIncorrecte):
        jeu.supprimer_un_joueur(p.depot, p.bob, p.alice, "Bob", p.bob, MAINTENANT)
    bilan = jeu.supprimer_un_joueur(p.depot, p.bob, p.alice, PSEUDO_ALICE, p.bob, MAINTENANT)
    assert (bilan.cartes_retirees, bilan.cartes_gardees) == (1, 1)
    assert [f.pseudo for f in p.depot.liste_joueurs()] == ["Bob"]
    assert sessions.joueur_de_session(p.depot, p.jeton, MAINTENANT) is None  # Alice est déconnectée
    with pytest.raises(JoueurInconnu):
        jeu.supprimer_un_joueur(p.depot, p.bob, p.alice, PSEUDO_ALICE, p.bob, MAINTENANT)


def test_rappels_effaces_par_l_administrateur_seulement():
    p = Partie()
    p.depot.administrateur = p.bob
    jeu.supprimer_un_joueur(p.depot, p.bob, p.alice, PSEUDO_ALICE, p.bob, MAINTENANT)
    with pytest.raises(AccesRefuse):
        p.depot.effacer_rappels_suppression("quelqu-un")
    p.depot.effacer_rappels_suppression(p.bob)
    assert p.depot.rappels_suppression() == []


def test_liste_des_joueurs_pour_l_administrateur():
    p = Partie()
    p.cree(p.bob, artiste("b1"), artiste("b2"))
    p.possede(p.bob, "artiste:b1")
    p.possede(p.bob, "artiste:b2")
    fiches = {f.pseudo: f for f in p.depot.liste_joueurs()}
    assert fiches["Bob"].nom == "Bob" and fiches["Bob"].cartes == 2 and fiches["Bob"].inscrit_le is not None
    assert fiches[PSEUDO_ALICE].cartes == 0


# --- DepotSupabase : appels aux fonctions SQL et traduction des refus ---


class Client:
    """Faux client Supabase : note les appels de fonctions, rend `reponse` ou lève `erreur`."""

    def __init__(self, reponse=None, erreur=None):
        self.rpcs, self.reponse, self.erreur = [], reponse, erreur

    def rpc(self, nom, parametres):
        self.rpcs.append((nom, parametres))
        client = self

        class Requete:
            def execute(self):
                if client.erreur:
                    raise client.erreur
                return type("Reponse", (), {"data": client.reponse})()

        return Requete()


def test_depot_supabase_appelle_les_fonctions_de_suppression():
    client = Client({"cartes_retirees": 2, "cartes_gardees": 1})
    bilan = DepotSupabase(client).supprimer_compte("j1", "empreinte", "Pseudo", MAINTENANT)
    assert (bilan.cartes_retirees, bilan.cartes_gardees) == (2, 1)
    assert client.rpcs == [("supprimer_compte", {
        "p_joueur": "j1", "p_session": "empreinte", "p_confirmation": "Pseudo", "p_moment": MAINTENANT.isoformat(),
    })]
    DepotSupabase(client).supprimer_joueur_par_admin("admin", "j2", "Autre", MAINTENANT)
    assert client.rpcs[-1][0] == "supprimer_joueur_par_admin" and client.rpcs[-1][1]["p_admin"] == "admin"


@pytest.mark.parametrize("message, attendue", [
    ("Musytaste : session invalide, suppression refusée.", AccesRefuse),
    ("Musytaste : ce joueur n'est pas l'administrateur des réglages.", AccesRefuse),
    ("Musytaste : compte administrateur, suppression refusée.", CompteAdministrateur),
    ("Musytaste : confirmation incorrecte.", ConfirmationIncorrecte),
    ("Musytaste : joueur inconnu.", JoueurInconnu),
    ("could not obtain lock on row in relation \"joueurs\" (55P03)", BoosterEnCours),
])
def test_depot_supabase_traduit_les_refus(message, attendue):
    with pytest.raises(attendue):
        DepotSupabase(Client(erreur=Exception(message))).supprimer_compte("j1", "e", "p", MAINTENANT)


def test_depot_supabase_traduit_une_carte_retiree():
    client = Client(erreur=Exception("Musytaste : carte retirée du catalogue (artiste:x)."))
    with pytest.raises(CarteRetiree):
        DepotSupabase(client).ouvrir_booster("j", "catalogue_commun", "c", ["artiste:x"], 6, {}, 0, MAINTENANT)


# --- Schéma et migration ---


def bloc(texte: str, debut: str, fin: str) -> str:
    i = texte.index(debut)
    return texte[i:texte.index(fin, i) + len(fin)]


BLOC = ("-- Suppression d'un compte joueur", "-- Fin du bloc de la suppression de compte.")
OUVRIR = ("-- Ouvre un booster en une seule transaction",
          "grant execute on function ouvrir_booster(uuid, text, text, text[], int, jsonb, int, timestamptz, jsonb, jsonb, "
          "smallint[]) to service_role;")


def test_migration_en_une_transaction_sans_perte_de_donnees():
    code = SANS_COMMENTAIRES(MIGRATION).lower()
    assert code.strip().startswith("begin;") and code.strip().endswith("commit;")
    assert "raise exception 'migration 20261219090000" in code  # garde-fou
    for interdit in ("truncate", "drop table", "drop column", "drop function"):
        assert interdit not in code, interdit
    # Les seules suppressions de lignes sont dans les fonctions, jamais lancées par la migration.
    hors_fonctions = re.sub(r"\$\$.*?\$\$", "", code, flags=re.S)
    assert "delete from" not in hors_fonctions


def test_meme_bloc_dans_le_schema_et_la_migration():
    assert bloc(SCHEMA, *BLOC) == bloc(MIGRATION, *BLOC)
    assert bloc(SCHEMA, *OUVRIR) == bloc(MIGRATION, *OUVRIR)


def test_seules_les_fonctions_suppriment_un_joueur():
    code = bloc(SCHEMA, *BLOC)
    assert "revoke delete on joueurs from service_role;" in code
    assert SCHEMA.index("revoke delete on joueurs from service_role;") > SCHEMA.index(
        "grant select, insert, update, delete on joueurs, collection, boosters, sessions to service_role;")
    # Le cœur n'est appelable par personne, l'app comprise ; les deux entrées vérifient l'appelant.
    assert ("revoke execute on function supprimer_joueur_et_donnees(uuid, text, timestamptz)\n"
            "    from public, anon, authenticated, service_role;") in code
    compte = bloc(code, "create or replace function supprimer_compte", "$$;")
    assert "security definer" in compte
    assert "empreinte = p_session and joueur_id = p_joueur and expire_le > now()" in compte
    admin = bloc(code, "create or replace function supprimer_joueur_par_admin", "$$;")
    assert "security definer" in admin and "from administrateur where joueur_id = p_admin" in admin
    for fonction in ("supprimer_compte(uuid, text, text, timestamptz)",
                     "supprimer_joueur_par_admin(uuid, uuid, text, timestamptz)", "effacer_rappels_suppression(uuid)"):
        assert f"revoke execute on function {fonction} from public, anon, authenticated;" in code
        assert f"grant execute on function {fonction} to service_role;" in code


def test_fonction_sql_dans_le_bon_ordre():
    coeur = bloc(SCHEMA, "create or replace function supprimer_joueur_et_donnees", "$$;")
    ordre = [
        "for update nowait",                                    # le joueur n'ouvre pas de booster
        "from administrateur where joueur_id = p_joueur",       # l'administrateur est refusé
        "confirmation incorrecte",
        "pg_advisory_xact_lock(hashtext('musytaste:catalogue'))",  # attend les ouvertures en cours
        "from artistes where cree_par = p_joueur",              # cartes créées, lues avant le « set null »
        "delete from joueurs where id = p_joueur",              # données personnelles (cascade)
        "delete from morceaux",
        "delete from albums",
        "delete from artistes",
        "insert into comptes_supprimes",
    ]
    positions = [coeur.index(etape) for etape in ordre]
    assert positions == sorted(positions)
    # Une carte possédée ou écoutée par un autre joueur, ou liée à une carte gardée, reste.
    for garde in ("from collection c where c.carte_id = 'morceau:' || m.id", "from ecoutes e where e.morceau_id = m.id",
                  "from morceaux m where m.album_id = a.id", "from album_artistes l where l.artiste_id = ar.id",
                  "from morceau_artistes l where l.artiste_id = ar.id"):
        assert garde in coeur, garde
    assert "tirages" not in coeur  # compteur global jamais modifié


def test_ouverture_de_booster_attend_une_suppression_en_cours():
    ouvrir = bloc(SCHEMA, *OUVRIR)
    corps = ouvrir[ouvrir.index("begin"):]
    verrou = "pg_advisory_xact_lock_shared(hashtext('musytaste:catalogue'))"
    # Même ordre que la suppression (ligne du joueur, puis catalogue) : pas d'interblocage.
    assert corps.index("for update nowait") < corps.index(verrou) < corps.index("insert into boosters")
    assert "raise exception 'Musytaste : carte retirée du catalogue" in corps


def test_cle_etrangere_des_donnees_personnelles():
    # Chaque table personnelle part avec le joueur ; les traces du catalogue et des réglages deviennent vides.
    for table in ("collection", "boosters", "sessions", "ecoutes", "gains_xp", "xp_reservee", "mouvements_vinyles",
                  "boosters_offerts", "administrateur"):
        definition = bloc(SCHEMA, f"create table if not exists {table} (", ");")
        assert "joueur_id uuid not null references joueurs(id) on delete cascade" in definition, table
    assert "joueur_id uuid primary key references joueurs(id) on delete cascade" in SCHEMA  # jetons_spotify
    assert SCHEMA.count("cree_par uuid references joueurs(id) on delete set null") == 3
    assert SCHEMA.count("premier_tirage_par uuid references joueurs(id) on delete set null") == 3
    assert "auteur uuid references joueurs(id) on delete set null" in SCHEMA
    assert "modifie_par uuid references joueurs(id) on delete set null" in SCHEMA
