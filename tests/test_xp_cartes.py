"""XP gagnée carte par carte à l'ouverture d'un booster (section 6.1 du document de conception).

L'XP de chaque carte est calculée et mise de côté à l'ouverture, dans la même opération que le booster ;
elle est donnée quand le joueur retourne la carte, d'un coup avec l'avance rapide, ou plus tard s'il
ne retourne pas tout. Jamais perdue, jamais donnée deux fois.
"""

import random
import re
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

from musytaste import progression
from musytaste.catalogue import cartes, lot_depuis_ecoutes
from musytaste.depot import DepotMemoire
from musytaste.ecoutes import AlbumSource, ArtisteSource, Ecoute, MorceauSource
from musytaste.jeu import (
    crediter_cartes_retournees,
    crediter_xp_en_attente,
    importer_ecoutes,
    maitrises_une_fois_obtenues,
    ouvrir_booster_quotidien,
    positions_valides,
    synchroniser_xp,
)
from musytaste.progression import GainXP, XPReservee, etat_niveau, xp_pour_niveau
from musytaste.reglages import charger
from joueurs_de_test import boosters_des_le_niveau_1

# Ces tests comptent l'XP au point près, avec des joueurs neufs (niveau 1).
REGLAGES = boosters_des_le_niveau_1(charger())
XP = REGLAGES["progression"]["xp"]
MAINTENANT = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
RACINE = Path(__file__).resolve().parent.parent
SCHEMA = (RACINE / "supabase" / "schema.sql").read_text(encoding="utf-8")
MIGRATION = (RACINE / "supabase" / "migrations" / "20261214090000_xp_carte_par_carte.sql").read_text(encoding="utf-8")
NETTOYAGE = (
    RACINE / "supabase" / "migrations" / "20261214100000_nettoyage_xp_carte_par_carte.sql"
).read_text(encoding="utf-8")
SANS_COMMENTAIRES = lambda t: re.sub(r"--.*", "", t)  # noqa: E731


def ecoutes(n_morceaux: int, jours: int = 1) -> list[Ecoute]:
    artiste = ArtisteSource("sim:artist:a", "Néon Club")
    album = AlbumSource("sim:album:1", "Velours Express", (artiste,))
    return [
        Ecoute(MorceauSource(f"sim:track:{i}", f"Titre {i}", 200_000, (artiste,)), album,
               MAINTENANT - timedelta(days=jours, minutes=i), 150, "simulation", "haute")
        for i in range(n_morceaux)
    ]


def joueur_avec_catalogue(n_morceaux: int = 3, rarete: str = "commune"):
    """Un joueur dont les écoutes ont construit un petit catalogue, toutes les cartes d'une même rareté."""
    depot = DepotMemoire()
    joueur = depot.joueur_par_spotify("sp", "Testeur")
    lot = ecoutes(n_morceaux)
    depot.enregistrer_lot([replace(e, rarete=rarete) for e in lot_depuis_ecoutes(lot, REGLAGES)], joueur, MAINTENANT)
    importer_ecoutes(depot, joueur, lot, REGLAGES, MAINTENANT)
    return depot, joueur


def ouvrir(depot, joueur, graine: int = 1, moment: datetime = MAINTENANT, **options):
    catalogue = cartes(depot.entites_catalogue(), REGLAGES)
    return ouvrir_booster_quotidien(
        depot, joueur, catalogue, REGLAGES, random.Random(graine), moment, entites=depot.entites_catalogue(), **options
    )


def xp_totale_egale_au_journal(depot, joueur) -> bool:
    return depot.xp_joueur(joueur) == sum(g.montant for g, _ in depot.journal_xp(joueur))


# --- Mise de côté à l'ouverture ---


def test_xp_des_cartes_reservee_a_l_ouverture_sans_etre_creditee():
    depot, joueur = joueur_avec_catalogue()
    booster = ouvrir(depot, joueur)
    assert depot.xp_joueur(joueur) == XP["booster_quotidien"]  # seul le booster du jour, tout de suite
    attendu = sum(XP["nouvelle_carte"][c.rarete] for c in {c.id: c for c in booster}.values())
    assert sum(booster.xp_par_carte) == attendu
    assert {r.booster_id for r in depot.xp_reservee(joueur)} == {booster.booster_id}
    assert sum(r.gain.montant for r in depot.xp_reservee(joueur)) == attendu


def test_carte_en_double_ne_rapporte_qu_a_sa_premiere_position():
    reservees = progression.gains_par_carte(
        ["artiste:a", "morceau:b", "artiste:a"], {"artiste:a": "rare", "morceau:b": "commune"}, {}, REGLAGES
    )
    assert [r.position for r in reservees] == [0, 1]
    assert progression.xp_par_position(reservees, 3) == [XP["nouvelle_carte"]["rare"], XP["nouvelle_carte"]["commune"], 0]


def test_carte_deja_possedee_ne_reserve_rien():
    depot, joueur = joueur_avec_catalogue()
    for entite in depot.entites_catalogue():
        depot.ajouter_carte(joueur, entite.carte_id, 6, MAINTENANT - timedelta(days=30))
    synchroniser_xp(depot, joueur, depot.entites_catalogue(), REGLAGES, MAINTENANT)
    booster = ouvrir(depot, joueur)
    assert booster.xp_reservee == [] and booster.xp_par_carte == [0] * len(booster)
    assert booster.positions_nouvelles == set()


def test_paliers_de_pre_maitrise_reserves_sur_la_carte():
    """Artiste écouté 15 fois avant de l'obtenir : il arrive Argent, et ce palier rapporte au retournement."""
    depot, joueur = joueur_avec_catalogue(n_morceaux=15)
    artiste = next(e for e in depot.entites_catalogue() if e.categorie == "artiste")
    reservees = progression.gains_par_carte(
        [artiste.carte_id], {artiste.carte_id: artiste.rarete},
        maitrises_une_fois_obtenues(depot, joueur, [artiste.carte_id], depot.entites_catalogue(), REGLAGES, MAINTENANT),
        REGLAGES,
    )
    cles = {r.gain.cle for r in reservees}
    assert f"carte:{artiste.carte_id}" in cles and f"palier:{artiste.carte_id}:argent" in cles


def test_synchro_ne_credite_pas_l_xp_reservee():
    """Sans cette règle, la synchro donnerait l'XP des cartes dès l'ouverture, avant le retournement."""
    depot, joueur = joueur_avec_catalogue()
    ouvrir(depot, joueur)
    avant = depot.xp_joueur(joueur)
    synchroniser_xp(depot, joueur, depot.entites_catalogue(), REGLAGES, MAINTENANT)
    assert depot.xp_joueur(joueur) == avant
    assert depot.xp_reservee(joueur)


# --- Retournement carte par carte ---


def test_retourner_une_carte_credite_son_xp():
    depot, joueur = joueur_avec_catalogue()
    booster = ouvrir(depot, joueur)
    xp = booster.xp_par_carte
    total = XP["booster_quotidien"]
    for position in range(len(booster)):
        total += xp[position]
        assert crediter_cartes_retournees(depot, joueur, booster.booster_id, [position], MAINTENANT) == total
    assert depot.xp_reservee(joueur) == []
    assert xp_totale_egale_au_journal(depot, joueur)


def test_positions_renvoyees_creditees_une_seule_fois():
    """L'interface renvoie à chaque fois toutes les cartes retournées : chacune ne compte qu'une fois."""
    depot, joueur = joueur_avec_catalogue()
    booster = ouvrir(depot, joueur)
    xp = booster.xp_par_carte
    crediter_cartes_retournees(depot, joueur, booster.booster_id, [0], MAINTENANT)
    crediter_cartes_retournees(depot, joueur, booster.booster_id, [0, 1], MAINTENANT)
    total = crediter_cartes_retournees(depot, joueur, booster.booster_id, [0, 1, 0, 1], MAINTENANT)
    assert total == XP["booster_quotidien"] + xp[0] + xp[1]


def test_l_interface_n_envoie_que_des_positions():
    """Position inconnue, valeur bizarre ou montant glissé dans la liste : rien de plus n'est donné."""
    assert positions_valides([2, "3", -1, True, 2.5, None, 0]) == [0, 2]
    assert positions_valides({"montant": 9999}) == []
    depot, joueur = joueur_avec_catalogue()
    booster = ouvrir(depot, joueur)
    avant = depot.xp_joueur(joueur)
    assert crediter_cartes_retournees(depot, joueur, booster.booster_id, [99, 9999], MAINTENANT) == avant
    assert crediter_cartes_retournees(depot, joueur, booster.booster_id, None, MAINTENANT) == avant
    assert crediter_cartes_retournees(depot, joueur, booster.booster_id + 1, [0], MAINTENANT) == avant


# --- Avance rapide ---


def test_avance_rapide_credite_tout_en_une_fois():
    depot, joueur = joueur_avec_catalogue()
    booster = ouvrir(depot, joueur)
    crediter_cartes_retournees(depot, joueur, booster.booster_id, [0], MAINTENANT)
    avant = len(depot.journal_xp(joueur))
    tout = list(range(len(booster) + 1))  # la carte des Vinyles (dernière) n'a pas d'XP
    total = crediter_cartes_retournees(depot, joueur, booster.booster_id, tout, MAINTENANT)
    assert total == XP["booster_quotidien"] + sum(booster.xp_par_carte)
    assert depot.xp_reservee(joueur) == []
    moments = {m for _, m in depot.journal_xp(joueur)[avant:]}
    assert len(moments) == 1  # un seul crédit


# --- Montée de niveau ---


def test_montee_de_niveau_en_cours_de_retournement():
    depot, joueur = joueur_avec_catalogue(rarete="rare")
    booster = ouvrir(depot, joueur)
    premiere = next(p for p, xp in enumerate(booster.xp_par_carte) if xp)
    # Le joueur est à 1 XP du niveau suivant : la première carte qui rapporte le fait monter.
    niveau = etat_niveau(depot.xp_joueur(joueur), REGLAGES).niveau
    manque = xp_pour_niveau(niveau + 1, REGLAGES) - depot.xp_joueur(joueur) - 1
    depot.gagner_xp(joueur, [progression.gain_apercu(manque)], MAINTENANT)
    avant = depot.xp_joueur(joueur)
    total = crediter_cartes_retournees(depot, joueur, booster.booster_id, [premiere], MAINTENANT)
    etat = etat_niveau(total, REGLAGES)
    assert total == avant + booster.xp_par_carte[premiere]
    assert etat.niveau > niveau  # le bandeau remplit la barre, repart de zéro et change le niveau
    assert progression.seuils_des_niveaux(REGLAGES)[etat.niveau - 1] <= total


def test_seuils_des_niveaux_lus_dans_les_reglages():
    seuils = progression.seuils_des_niveaux(REGLAGES)
    assert len(seuils) == REGLAGES["progression"]["niveau_max"]
    assert seuils[:2] == [0, REGLAGES["progression"]["coefficient"]]


# --- Interruption et reprise ---


def test_reprise_apres_interruption_credite_le_reste():
    depot, joueur = joueur_avec_catalogue()
    booster = ouvrir(depot, joueur)
    crediter_cartes_retournees(depot, joueur, booster.booster_id, [0], MAINTENANT)
    reste = sum(booster.xp_par_carte[1:])
    # Page rechargée : plus aucun booster affiché.
    assert crediter_xp_en_attente(depot, joueur, MAINTENANT) == reste
    assert depot.xp_joueur(joueur) == XP["booster_quotidien"] + sum(booster.xp_par_carte)
    assert depot.xp_reservee(joueur) == []


def test_reprise_epargne_le_booster_affiche():
    """Le joueur a changé d'onglet : le booster reste affiché, ses cartes restent à retourner."""
    depot, joueur = joueur_avec_catalogue()
    booster = ouvrir(depot, joueur)
    assert crediter_xp_en_attente(depot, joueur, MAINTENANT, sauf_booster=booster.booster_id) == 0
    assert depot.xp_joueur(joueur) == XP["booster_quotidien"]
    assert depot.xp_reservee(joueur)


def test_nouveau_booster_credite_d_abord_l_xp_en_attente():
    depot, joueur = joueur_avec_catalogue(n_morceaux=12)
    premier = ouvrir(depot, joueur)
    second = ouvrir(depot, joueur, graine=2, moment=MAINTENANT + timedelta(days=1))
    assert {r.booster_id for r in depot.xp_reservee(joueur)} <= {second.booster_id}
    attendu = 2 * XP["booster_quotidien"] + sum(premier.xp_par_carte)
    assert depot.xp_joueur(joueur) == attendu


def test_recharger_ne_redonne_pas_d_xp():
    depot, joueur = joueur_avec_catalogue()
    booster = ouvrir(depot, joueur)
    tout = list(range(len(booster)))
    total = crediter_cartes_retournees(depot, joueur, booster.booster_id, tout, MAINTENANT)
    assert crediter_xp_en_attente(depot, joueur, MAINTENANT) == 0  # rechargement : plus rien en attente
    assert crediter_cartes_retournees(depot, joueur, booster.booster_id, tout, MAINTENANT) == total
    synchroniser_xp(depot, joueur, depot.entites_catalogue(), REGLAGES, MAINTENANT)
    assert depot.xp_joueur(joueur) == total
    cles = [g.cle for g, _ in depot.journal_xp(joueur)]
    assert len(cles) == len(set(cles))
    assert xp_totale_egale_au_journal(depot, joueur)


def test_booster_relance_ne_reserve_rien_de_plus():
    depot, joueur = joueur_avec_catalogue()
    carte = depot.entites_catalogue()[0].carte_id
    reservee = [XPReservee(0, GainXP("nouvelle_carte", f"carte:{carte}", 5))]
    depot.ouvrir_booster(joueur, "quotidien", "q:1", [carte], 6, {}, 0, MAINTENANT, [], reservee)
    assert depot.ouvrir_booster(joueur, "quotidien", "q:1", [carte], 6, {}, 0, MAINTENANT, [], reservee) is None
    assert len(depot.xp_reservee(joueur)) == 1


# --- Base de données ---


def test_xp_reservee_dans_le_schema_et_la_migration():
    debut, fin = "-- XP des cartes de booster mise de côté", "-- Fin du bloc de l'XP mise de côté."
    extrait = lambda t: t[t.index(debut):t.index(fin) + len(fin)]  # noqa: E731
    assert extrait(SCHEMA) == extrait(MIGRATION)
    for texte in (SCHEMA, MIGRATION):
        assert "create table if not exists xp_reservee (" in texte
        assert "alter table xp_reservee enable row level security" in texte
        assert "primary key (joueur_id, cle)" in texte
        assert "grant execute on function crediter_xp_reservee(uuid, bigint, int[], timestamptz) to service_role" in texte
    # La réserve et le journal changent dans la même fonction : un gain quitte l'une quand il entre dans l'autre.
    fonction = extrait(SCHEMA)
    assert fonction.index("delete from xp_reservee") < fonction.index("gagner_xp(p_joueur, v_gains, p_moment)")


def test_ouverture_sql_reserve_et_credite_le_reste_dans_la_transaction():
    corps = SCHEMA[SCHEMA.index("-- Ouvre un booster en une seule transaction"):]
    corps = corps[corps.index("begin"):corps.index("$$;")]
    assert corps.index("return null") < corps.index("delete from xp_reservee where joueur_id = p_joueur")
    assert "insert into xp_reservee" in corps
    assert "not exists (select 1 from gains_xp g where g.joueur_id = p_joueur and g.cle = r->>'cle')" in corps


def test_migration_xp_sans_perte_de_donnees_et_ancienne_fonction_gardee():
    code = SANS_COMMENTAIRES(MIGRATION).lower()
    assert code.strip().startswith("begin;") and code.strip().endswith("commit;")
    assert "raise exception" in code
    for interdit in ("truncate", "drop ", "delete from joueurs", "delete from gains_xp"):
        assert interdit not in code, interdit
    nettoyage = SANS_COMMENTAIRES(NETTOYAGE)
    assert nettoyage.strip().startswith("begin;") and nettoyage.strip().endswith("commit;")
    assert "timestamptz, jsonb, jsonb)') is null" in nettoyage  # garde-fou : la nouvelle version existe
    assert "drop function if exists ouvrir_booster(uuid, text, text, text[], int, jsonb, int, timestamptz, jsonb);" in nettoyage
