"""Deux boosters horaires au choix, « Mon catalogue » et « Catalogue commun » (sections 3 et 4 du document
de conception) : un seul des deux par jour, périmètre, repli, stickers."""

import random
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from musytaste import coherence, jeu, stickers
from musytaste.booster import emplacements as booster_emplacements, reserve_de_repli, par_rarete, tirer_booster
from musytaste.catalogue import Carte, Entite, cartes
from musytaste.collection import MASQUE
from musytaste.depot import BoosterEnCours, DepotMemoire
from musytaste.ecoutes import EcouteHistorique
from musytaste.jeu import (
    CATALOGUE_COMMUN,
    MON_CATALOGUE,
    BoosterDejaOuvert,
    CatalogueTropPetit,
    CatalogueVide,
    booster_quotidien_disponible,
    choix_du_jour,
    ouvrir_booster_quotidien,
)
from musytaste.maitrise import cartes_ecoutees
from musytaste.reglages import charger
from musytaste.stats_joueur import stat_joueur
from joueurs_de_test import cartes_attendues, debloquer_boosters

REGLAGES = charger()
ORDRE = REGLAGES["raretes"]["ordre"]
UTC = timezone.utc
MAINTENANT = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
PAR_RARETE = 4  # morceaux (chacun avec son album et son artiste) de chaque rareté dans le catalogue de test
ECOUTES = 2     # le joueur a écouté les 2 premiers de chaque rareté
MINIMUM = REGLAGES["boosters"][MON_CATALOGUE]["cartes_min"]


def entites_de_test() -> list[Entite]:
    """Pour chaque rareté, PAR_RARETE morceaux, chacun avec son album et son artiste, tous de cette rareté."""
    entites = []
    for rarete in ORDRE:
        for i in range(PAR_RARETE):
            artiste, album, morceau = (f"test:{genre}:{rarete}:{i}" for genre in ("artist", "album", "track"))
            entites += [
                Entite("artiste", artiste, f"Artiste {rarete} {i}", rarete),
                Entite("album", album, f"Album {rarete} {i}", rarete, (artiste,)),
                Entite("morceau", morceau, f"Morceau {rarete} {i}", rarete, (artiste,), album, 200_000),
            ]
    return entites


def ecoute(morceau_id: str, minutes_avant: int = 60, duree_s: float = 120) -> EcouteHistorique:
    return EcouteHistorique(morceau_id, MAINTENANT - timedelta(minutes=minutes_avant), duree_s, "simulation", "haute")


def joueur_avec_ecoutes(morceaux: list[str]):
    """Un dépôt avec le catalogue de test et un joueur qui a écouté `morceaux` (identifiants de source)."""
    depot = DepotMemoire()
    createur = depot.joueur_par_spotify("createur", "Créateur")  # « créé par » n'entre pas en jeu
    depot.enregistrer_lot(entites_de_test(), createur, MAINTENANT - timedelta(days=1))
    joueur = debloquer_boosters(depot, depot.joueur_par_spotify("sp1", "Testeur"), REGLAGES)
    depot.enregistrer_ecoutes(joueur, [ecoute(m, minutes_avant=i + 1) for i, m in enumerate(morceaux)])
    return depot, joueur, cartes(depot.entites_catalogue(), REGLAGES)


def ecoutes_de_chaque_rarete() -> list[str]:
    return [f"test:track:{r}:{i}" for r in ORDRE for i in range(ECOUTES)]


def ids_ecoutes() -> set[str]:
    return {f"{genre}:test:{source}:{r}:{i}" for r in ORDRE for i in range(ECOUTES)
            for genre, source in (("artiste", "artist"), ("album", "album"), ("morceau", "track"))}


# --- Un seul des deux boosters par jour ---


@pytest.mark.parametrize("premier, second", [(CATALOGUE_COMMUN, MON_CATALOGUE), (MON_CATALOGUE, CATALOGUE_COMMUN)])
def test_un_seul_des_deux_boosters_par_jour(premier, second):
    depot, joueur, catalogue = joueur_avec_ecoutes(ecoutes_de_chaque_rarete())
    ouvrir_booster_quotidien(depot, joueur, catalogue, REGLAGES, random.Random(1), MAINTENANT, type_booster=premier)
    assert choix_du_jour(depot, joueur, MAINTENANT, REGLAGES) == premier
    with pytest.raises(BoosterDejaOuvert):
        ouvrir_booster_quotidien(depot, joueur, catalogue, REGLAGES, random.Random(2), MAINTENANT + timedelta(hours=2),
                                 type_booster=second)
    assert len(depot.derniers_boosters(joueur, 10)) == 1


def test_la_base_refuse_le_second_meme_si_la_verification_est_passee(monkeypatch):
    """Deux ouvertures qui ont toutes deux vu « disponible » : la clé commune du jour fait refuser la seconde."""
    depot, joueur, catalogue = joueur_avec_ecoutes(ecoutes_de_chaque_rarete())
    monkeypatch.setattr(jeu, "booster_quotidien_disponible", lambda *args: True)
    ouvrir_booster_quotidien(depot, joueur, catalogue, REGLAGES, random.Random(1), MAINTENANT, type_booster=MON_CATALOGUE)
    with pytest.raises(BoosterDejaOuvert):
        ouvrir_booster_quotidien(depot, joueur, catalogue, REGLAGES, random.Random(2), MAINTENANT,
                                 type_booster=CATALOGUE_COMMUN)
    assert len(depot.derniers_boosters(joueur, 10)) == 1


def test_ouverture_simultanee_des_deux_boosters():
    """Les deux boosters ouverts au même instant (deux onglets) : un seul est enregistré, jamais les deux."""
    depot, joueur, catalogue = joueur_avec_ecoutes(ecoutes_de_chaque_rarete())
    ensemble = threading.Barrier(2)
    ouvrir_vraiment = depot.ouvrir_booster

    def ouvrir_ensemble(*args, **kwargs):  # les deux ont passé la vérification avant d'écrire
        ensemble.wait(5)
        return ouvrir_vraiment(*args, **kwargs)

    depot.ouvrir_booster = ouvrir_ensemble
    resultats = {}

    def ouvrir(type_booster):
        try:
            ouvrir_booster_quotidien(depot, joueur, catalogue, REGLAGES, random.Random(), MAINTENANT,
                                     type_booster=type_booster)
            resultats[type_booster] = "ouvert"
        except (BoosterDejaOuvert, BoosterEnCours) as refus:
            resultats[type_booster] = type(refus).__name__

    fils = [threading.Thread(target=ouvrir, args=(t,)) for t in jeu.TYPES_QUOTIDIENS]
    for f in fils:
        f.start()
    for f in fils:
        f.join(10)
    assert sorted(resultats.values()).count("ouvert") == 1
    assert len(depot.derniers_boosters(joueur, 10)) == 1
    assert not booster_quotidien_disponible(depot, joueur, MAINTENANT, REGLAGES)


def test_changement_de_jour_a_minuit_heure_du_jeu():
    depot, joueur, catalogue = joueur_avec_ecoutes(ecoutes_de_chaque_rarete())
    soir = datetime(2026, 12, 16, 22, 59, tzinfo=UTC)  # 23 h 59 à Paris
    ouvrir_booster_quotidien(depot, joueur, catalogue, REGLAGES, random.Random(1), soir, type_booster=MON_CATALOGUE)
    assert not booster_quotidien_disponible(depot, joueur, soir + timedelta(seconds=59), REGLAGES)
    minuit = datetime(2026, 12, 16, 23, 0, tzinfo=UTC)  # minuit à Paris : nouveau jour de jeu
    assert choix_du_jour(depot, joueur, minuit, REGLAGES) is None
    # Le lendemain, le joueur peut choisir l'autre.
    ouvrir_booster_quotidien(depot, joueur, catalogue, REGLAGES, random.Random(2), minuit, type_booster=CATALOGUE_COMMUN)
    assert choix_du_jour(depot, joueur, minuit, REGLAGES) == CATALOGUE_COMMUN


def test_un_ancien_booster_quotidien_ouvert_aujourd_hui_compte_comme_le_choix_du_jour():
    depot, joueur, catalogue = joueur_avec_ecoutes(ecoutes_de_chaque_rarete())
    depot.enregistrer_booster(joueur, jeu.ANCIEN_QUOTIDIEN, [catalogue[0].id], MAINTENANT - timedelta(hours=1),
                              jeu.cle_du_creneau(jeu.debut_du_creneau(MAINTENANT, 1, REGLAGES)))
    assert choix_du_jour(depot, joueur, MAINTENANT, REGLAGES) == jeu.ANCIEN_QUOTIDIEN
    with pytest.raises(BoosterDejaOuvert):
        ouvrir_booster_quotidien(depot, joueur, catalogue, REGLAGES, random.Random(1), MAINTENANT,
                                 type_booster=MON_CATALOGUE)


def test_type_inconnu_refuse():
    depot, joueur, catalogue = joueur_avec_ecoutes([])
    with pytest.raises(jeu.TypeDeBoosterInconnu):
        ouvrir_booster_quotidien(depot, joueur, catalogue, REGLAGES, random.Random(1), MAINTENANT, type_booster="ecoute")


@pytest.mark.parametrize("type_booster", jeu.TYPES_QUOTIDIENS)
def test_nombre_de_cartes_xp_et_vinyles_de_chaque_booster_du_jour(type_booster):
    depot, joueur, catalogue = joueur_avec_ecoutes(ecoutes_de_chaque_rarete())
    avant = depot.xp_joueur(joueur)
    ouvert = ouvrir_booster_quotidien(depot, joueur, catalogue, REGLAGES, random.Random(1), MAINTENANT,
                                      type_booster=type_booster)
    assert len(ouvert) == cartes_attendues(depot, joueur, type_booster, REGLAGES)
    assert ouvert.type_booster == type_booster
    # même XP pour les deux
    assert depot.xp_joueur(joueur) - avant == REGLAGES["progression"]["xp"]["booster_quotidien"]
    assert depot.dernier_booster(joueur, type_booster) == MAINTENANT


# --- « Mon catalogue » : cartes écoutées par le joueur ---


def test_cartes_ecoutees_morceau_album_et_artistes_featurings_compris():
    entites = [
        Entite("artiste", "a1", "A1", "commune"), Entite("artiste", "a2", "A2", "commune"),
        Entite("album", "al", "Al", "commune", ("a1",)),
        Entite("morceau", "m", "M", "commune", ("a1", "a2"), "al", 200_000),
        Entite("morceau", "court", "Court", "commune", ("a1",), "al", 200_000),
    ]
    historique = [ecoute("m"), ecoute("m", 10), ecoute("court", 5, duree_s=5)]  # trop courte : ignorée
    assert cartes_ecoutees(historique, entites, REGLAGES) == {
        "morceau:m": 2, "album:al": 2, "artiste:a1": 2, "artiste:a2": 2,
    }


def test_mon_catalogue_ne_tire_que_des_cartes_ecoutees():
    depot, joueur, catalogue = joueur_avec_ecoutes(ecoutes_de_chaque_rarete())
    for graine in range(300):
        ouvert = ouvrir_booster_quotidien(depot, joueur, catalogue, REGLAGES, random.Random(graine), MAINTENANT,
                                          ignorer_limite=True, type_booster=MON_CATALOGUE)
        assert {c.id for c in ouvert} <= ids_ecoutes()
        assert not ouvert.hors_perimetre


def test_mon_catalogue_se_replie_sur_le_commun_sans_reduire_la_rarete():
    """Écoutes seulement de communes : une rareté supérieure tirée vient du catalogue commun, à cette rareté."""
    communes = [f"test:track:commune:{i}" for i in range(PAR_RARETE)]
    depot, joueur, catalogue = joueur_avec_ecoutes(communes)
    ecoutees = {f"{genre}:test:{source}:commune:{i}" for i in range(PAR_RARETE)
                for genre, source in (("artiste", "artist"), ("album", "album"), ("morceau", "track"))}
    hors_vus = 0
    for graine in range(200):
        ouvert = ouvrir_booster_quotidien(depot, joueur, catalogue, REGLAGES, random.Random(graine), MAINTENANT,
                                          ignorer_limite=True, type_booster=MON_CATALOGUE)
        for position, carte in enumerate(ouvert):
            assert (carte.id in ecoutees) == (position not in ouvert.hors_perimetre)
            if position not in ouvert.hors_perimetre:
                assert carte.rarete == "commune"
        # Garanties tenues malgré le repli : dernière carte Rare ou mieux.
        assert ORDRE.index(ouvert[-1].rarete) >= ORDRE.index("rare") and len(ouvert) - 1 in ouvert.hors_perimetre
        hors_vus += len(ouvert.hors_perimetre)
    assert hors_vus


def test_ordre_du_repli():
    perimetre = [Carte("p:c", "P", "morceau", "Morceau", "commune")]
    commun = [Carte("c:c", "C", "morceau", "Morceau", "commune"), Carte("c:e", "E", "morceau", "Morceau", "epique")]
    tout = perimetre + commun
    groupes, dans = par_rarete(tout), par_rarete(perimetre)
    assert reserve_de_repli("commune", dans, groupes, tout, REGLAGES) == perimetre      # 1. le périmètre
    assert reserve_de_repli("rare", dans, groupes, tout, REGLAGES) == [commun[1]]      # 3. rareté supérieure
    assert reserve_de_repli("epique", dans, groupes, tout, REGLAGES) == [commun[1]]    # 2. commun, même rareté
    assert reserve_de_repli("legendaire", dans, groupes, tout, REGLAGES) == tout       # 4. dernier recours


@pytest.mark.parametrize("morceaux", [[], ["test:track:commune:0"]])
def test_mon_catalogue_trop_petit_indisponible_avec_explication(morceaux):
    # Aucune écoute, ou un seul morceau écouté : 3 cartes (morceau, album, artiste), sous le minimum.
    depot, joueur, catalogue = joueur_avec_ecoutes(morceaux)
    perimetre = jeu.perimetre_mon_catalogue(depot, joueur, catalogue, depot.entites_catalogue(), REGLAGES)
    assert len(perimetre) < MINIMUM and jeu.cartes_manquantes(perimetre, REGLAGES) == MINIMUM - len(perimetre)
    with pytest.raises(CatalogueTropPetit) as refus:
        ouvrir_booster_quotidien(depot, joueur, catalogue, REGLAGES, random.Random(1), MAINTENANT,
                                 type_booster=MON_CATALOGUE)
    assert (refus.value.ecoutees, refus.value.minimum) == (len(perimetre), MINIMUM)
    assert not depot.derniers_boosters(joueur, 10)  # rien d'ouvert : le choix du jour reste à faire
    ouvrir_booster_quotidien(depot, joueur, catalogue, REGLAGES, random.Random(1), MAINTENANT,
                             type_booster=CATALOGUE_COMMUN)


def test_mon_catalogue_s_ouvre_au_minimum_exact():
    depot, joueur, catalogue = joueur_avec_ecoutes(["test:track:commune:0", "test:track:commune:1"])  # 6 cartes
    assert jeu.cartes_manquantes(jeu.perimetre_mon_catalogue(depot, joueur, catalogue, depot.entites_catalogue(),
                                                             REGLAGES), REGLAGES) == 0
    reglages = {**REGLAGES, "boosters": {**REGLAGES["boosters"], MON_CATALOGUE: {
        **REGLAGES["boosters"][MON_CATALOGUE], "cartes_min": 6}}}
    ouvert = ouvrir_booster_quotidien(depot, joueur, catalogue, reglages, random.Random(1), MAINTENANT,
                                      type_booster=MON_CATALOGUE)
    assert len(ouvert) == cartes_attendues(depot, joueur, MON_CATALOGUE, REGLAGES)  # doublons possibles, jamais de plantage


@pytest.mark.parametrize("type_booster", jeu.TYPES_QUOTIDIENS)
def test_catalogue_minuscule_ou_vide_sans_plantage(type_booster):
    une = [Carte("morceau:t:1", "Seule", "morceau", "Morceau", "commune")]
    for graine in range(50):
        assert len(tirer_booster(type_booster, une, REGLAGES, random.Random(graine), perimetre={"morceau:t:1"},
                                 niveau=1)) == stat_joueur(f"cartes_par_booster.{type_booster}", 1, REGLAGES)
    depot, joueur, _ = joueur_avec_ecoutes([])
    with pytest.raises(CatalogueVide):
        ouvrir_booster_quotidien(depot, joueur, [], REGLAGES, random.Random(1), MAINTENANT, type_booster=type_booster)


# --- Simulation : 1 000 boosters de chaque type ---


def taux_attendus(type_booster: str) -> dict[str, float]:
    """Part de chaque rareté par carte : la moyenne des taux de ses emplacements (au niveau 1)."""
    emplacements = booster_emplacements(type_booster, 1, REGLAGES)
    attendus = {r: 0.0 for r in ORDRE}
    for emplacement in emplacements:
        taux = REGLAGES["raretes"]["taux_standard"] if emplacement["taux"] == "standard" else emplacement["taux"]
        for rarete, t in taux.items():
            attendus[rarete] += t / len(emplacements)
    return attendus


@pytest.mark.parametrize("type_booster", jeu.TYPES_QUOTIDIENS)
def test_simulation_1000_boosters_par_type(type_booster):
    depot, joueur, catalogue = joueur_avec_ecoutes(ecoutes_de_chaque_rarete())
    perimetre = ids_ecoutes() if type_booster == MON_CATALOGUE else None
    rng = random.Random(2026)
    vus = {r: 0 for r in ORDRE}
    for _ in range(1000):
        tirees = tirer_booster(type_booster, catalogue, REGLAGES, rng, perimetre=perimetre, niveau=1)
        if perimetre is not None:
            assert {c.id for c in tirees} <= perimetre
        for carte in tirees:
            vus[carte.rarete] += 1
    total = sum(vus.values())
    observes = {r: 100 * vus[r] / total for r in ORDRE}
    print(f"\n{type_booster} : " + ", ".join(f"{r} {observes[r]:.1f} % (attendu {taux_attendus(type_booster)[r]:.1f})"
                                           for r in ORDRE))
    for rarete, attendu in taux_attendus(type_booster).items():
        assert abs(observes[rarete] - attendu) < 2.5, rarete


# --- Stickers ---


def test_stickers_de_mon_catalogue_pris_dans_les_cartes_ecoutees():
    depot, joueur, catalogue = joueur_avec_ecoutes(ecoutes_de_chaque_rarete())
    perimetre = jeu.perimetre_mon_catalogue(depot, joueur, catalogue, depot.entites_catalogue(), REGLAGES)
    noms_ecoutes = {c.nom for c in catalogue if c.id in ids_ecoutes()}
    for jour in range(30):
        liste = jeu.stickers_du_jour(MON_CATALOGUE, joueur, catalogue, perimetre, set(perimetre), {},
                                     MAINTENANT + timedelta(days=jour), REGLAGES)
        assert len(liste) == REGLAGES["boosters"][MON_CATALOGUE]["stickers"]
        assert {s.nom for s in liste} <= noms_ecoutes


def test_stickers_du_catalogue_commun_pris_dans_tout_le_catalogue():
    depot, joueur, catalogue = joueur_avec_ecoutes([])
    vus = set()
    for jour in range(60):
        liste = jeu.stickers_du_jour(CATALOGUE_COMMUN, joueur, catalogue, {}, {}, {}, MAINTENANT + timedelta(days=jour),
                                     REGLAGES)
        assert len(liste) == REGLAGES["boosters"][CATALOGUE_COMMUN]["stickers"]
        vus |= {s.nom for s in liste}
    assert vus <= {c.nom for c in catalogue} and len(vus) > len(ids_ecoutes())  # pas seulement des cartes écoutées


def test_stickers_identiques_toute_la_journee_et_differents_selon_le_jour():
    depot, joueur, catalogue = joueur_avec_ecoutes([])

    def du(moment):
        return jeu.stickers_du_jour(CATALOGUE_COMMUN, joueur, catalogue, {}, {}, {}, moment, REGLAGES)
    assert du(MAINTENANT) == du(MAINTENANT + timedelta(hours=8))
    assert du(MAINTENANT) == jeu.stickers_du_jour(CATALOGUE_COMMUN, joueur, list(reversed(catalogue)), {}, {}, {},
                                                  MAINTENANT, REGLAGES)  # l'ordre de la base ne compte pas
    assert any(du(MAINTENANT) != du(MAINTENANT + timedelta(days=d)) for d in range(1, 5))


def test_stickers_masquent_les_cartes_ecoutees_pas_encore_obtenues():
    """Écoutées sans être possédées (« à obtenir », ou morceau à peine écouté, sans point) : nom caché.
    Possédées, ou jamais écoutées par le joueur : nom visible."""
    depot, joueur, catalogue = joueur_avec_ecoutes(ecoutes_de_chaque_rarete())
    perimetre = jeu.perimetre_mon_catalogue(depot, joueur, catalogue, depot.entites_catalogue(), REGLAGES)
    maitrises = jeu.maitrises(depot, joueur, depot.entites_catalogue(), REGLAGES, {})
    for jour in range(10):
        moment = MAINTENANT + timedelta(days=jour)
        liste = jeu.stickers_du_jour(MON_CATALOGUE, joueur, catalogue, perimetre, {}, maitrises, moment, REGLAGES)
        assert liste and all(s.masque and s.nom == MASQUE for s in liste)
        # Une fois toutes possédées, plus rien n'est masqué.
        toutes = dict.fromkeys(perimetre, 1)
        liste = jeu.stickers_du_jour(MON_CATALOGUE, joueur, catalogue, perimetre, toutes, maitrises, moment, REGLAGES)
        assert not any(s.masque for s in liste)
        # Catalogue commun : seules les cartes jamais écoutées gardent leur nom.
        noms_ecoutes = {c.nom for c in catalogue if c.id in perimetre}
        for s in jeu.stickers_du_jour(CATALOGUE_COMMUN, joueur, catalogue, perimetre, {}, maitrises, moment, REGLAGES):
            assert s.masque or s.nom not in noms_ecoutes


def test_moins_de_stickers_quand_le_perimetre_est_petit_et_rotation_bornee():
    une = [Carte("morceau:t:1", "Seule", "morceau", "Morceau", "commune")]
    assert len(stickers.choisir(une, {}, 4, "graine")) == 1
    assert stickers.choisir([], {}, 4, "graine") == []
    liste = stickers.choisir([Carte(f"morceau:t:{i}", f"N{i}", "morceau", "Morceau", "rare") for i in range(50)],
                             {}, 6, "graine")
    assert all(abs(s.rotation) <= stickers.ROTATION_MAX_DEGRES for s in liste)


def test_les_stickers_ne_changent_pas_le_tirage():
    """Les stickers ont leur propre générateur : afficher l'emballage ne dit rien des cartes à venir."""
    depot, joueur, catalogue = joueur_avec_ecoutes(ecoutes_de_chaque_rarete())
    sans = tirer_booster(CATALOGUE_COMMUN, catalogue, REGLAGES, random.Random(9), niveau=1)
    rng = random.Random(9)
    jeu.stickers_du_jour(CATALOGUE_COMMUN, joueur, catalogue, {}, {}, {}, MAINTENANT, REGLAGES)
    assert tirer_booster(CATALOGUE_COMMUN, catalogue, REGLAGES, rng, niveau=1) == sans


# --- Réglages et base ---


def test_coherence_des_boosters_du_jour():
    assert coherence.boosters_du_jour(REGLAGES) == []
    sans = {**REGLAGES, "boosters": {k: v for k, v in REGLAGES["boosters"].items() if k != MON_CATALOGUE}}
    assert any("mon_catalogue" in p for p in coherence.boosters_du_jour(sans))
    zero = {**REGLAGES, "boosters": {**REGLAGES["boosters"], MON_CATALOGUE: {
        **REGLAGES["boosters"][MON_CATALOGUE], "cartes_min": 0, "stickers": -1}}}
    assert len(coherence.boosters_du_jour(zero)) == 2


def test_migration_accepte_les_deux_types_et_garde_la_cle_unique():
    racine = Path(__file__).resolve().parent.parent / "supabase"
    migration = (racine / "migrations" / "20261216090000_boosters_catalogue.sql").read_text(encoding="utf-8")
    schema = (racine / "schema.sql").read_text(encoding="utf-8")
    types = "('quotidien', 'ecoute', 'mon_catalogue', 'catalogue_commun')"
    assert f"check (type in {types})" in migration and f"check (type in {types})" in schema
    assert "drop constraint if exists boosters_type_check" in migration
    assert "begin;" in migration and "commit;" in migration
    assert "create unique index if not exists boosters_joueur_cle on boosters (joueur_id, cle)" in schema


# --- Recharge et réserve des boosters horaires (statistiques du joueur, section 6.6) ---

PARIS = jeu.ZoneInfo(REGLAGES["temps"]["fuseau_horaire"])


def a_paris(jour: int, heure: int, minute: int = 0, mois: int = 12) -> datetime:
    return datetime(2026, mois, jour, heure, minute, tzinfo=PARIS)


def avec_statistiques(recharge: dict | None = None, reserve: dict | None = None) -> dict:
    from musytaste.reglages import appliquer

    modifs = {}
    if recharge:
        modifs["progression.statistiques.recharge.boosters_du_jour"] = recharge
    if reserve:
        modifs["progression.statistiques.reserve.boosters_du_jour"] = reserve
    return appliquer(REGLAGES, modifs)[0]


def test_creneaux_de_24_h_cle_du_jour_inchangee():
    debut = jeu.debut_du_creneau(a_paris(16, 15), 1, REGLAGES)
    assert debut == a_paris(16, 0) and jeu.cle_du_creneau(debut) == "quotidien:2026-12-16"
    assert jeu.prochain_booster_quotidien(a_paris(16, 15), 1, REGLAGES) == a_paris(17, 0)


def test_creneaux_plus_courts_alignes_sur_minuit():
    reglages = avec_statistiques(recharge={"1": 6})
    assert [jeu.cle_du_creneau(jeu.debut_du_creneau(a_paris(16, h), 1, reglages)) for h in (0, 5, 6, 13, 23)] == [
        "quotidien:2026-12-16", "quotidien:2026-12-16", "quotidien:2026-12-16T06",
        "quotidien:2026-12-16T12", "quotidien:2026-12-16T18"]
    assert jeu.prochain_booster_quotidien(a_paris(16, 19), 1, reglages) == a_paris(17, 0)
    assert jeu.prochain_booster_quotidien(a_paris(16, 7), 1, reglages) == a_paris(16, 12)


@pytest.mark.parametrize("jour,mois", [(29, 3), (25, 10)])  # passage à l'heure d'été, puis d'hiver (2026)
def test_creneaux_justes_aux_changements_d_heure(jour, mois):
    """Jours de 23 ou 25 heures : les créneaux restent en heures locales, alignés sur minuit."""
    lendemain = a_paris(jour + 1, 0, mois=mois)
    assert jeu.prochain_booster_quotidien(a_paris(jour, 15, mois=mois), 1, REGLAGES) == lendemain
    reglages = avec_statistiques(reserve={"1": 2})
    assert jeu.creneaux_ouvrables(a_paris(jour + 1, 9, mois=mois), 1, reglages) == [a_paris(jour, 0, mois=mois), lendemain]


def test_valeurs_de_depart_recharge_et_reserve():
    assert [stat_joueur("recharge.boosters_du_jour", n, REGLAGES) for n in (1, 10, 50)] == [24, 24, 24]
    assert [stat_joueur("reserve.boosters_du_jour", n, REGLAGES) for n in (1, 9, 10, 29, 30, 50)] == [1, 1, 2, 2, 3, 3]


def test_reserve_d_un_booster_au_niveau_1_rien_ne_s_accumule():
    depot, joueur, catalogue = joueur_avec_ecoutes(ecoutes_de_chaque_rarete())
    assert jeu.boosters_du_jour_a_ouvrir(depot, joueur, MAINTENANT, REGLAGES) == ["quotidien:2026-12-16"]
    # Trois jours sans ouvrir : toujours un seul booster à ouvrir.
    assert len(jeu.boosters_du_jour_a_ouvrir(depot, joueur, MAINTENANT + timedelta(days=3), REGLAGES)) == 1


def test_reserve_au_niveau_10_le_booster_d_hier_s_ouvre_d_abord():
    from joueurs_de_test import mettre_au_niveau

    depot, joueur, catalogue = joueur_avec_ecoutes(ecoutes_de_chaque_rarete())
    mettre_au_niveau(depot, joueur, 10, REGLAGES)
    assert jeu.boosters_du_jour_a_ouvrir(depot, joueur, MAINTENANT, REGLAGES) == [
        "quotidien:2026-12-15", "quotidien:2026-12-16"]
    ouvrir_booster_quotidien(depot, joueur, catalogue, REGLAGES, random.Random(1), MAINTENANT)
    assert depot.type_du_booster(joueur, "quotidien:2026-12-15") == CATALOGUE_COMMUN  # le plus ancien d'abord
    assert choix_du_jour(depot, joueur, MAINTENANT, REGLAGES) is None  # celui d'aujourd'hui reste à ouvrir
    ouvrir_booster_quotidien(depot, joueur, catalogue, REGLAGES, random.Random(2), MAINTENANT, type_booster=MON_CATALOGUE)
    assert choix_du_jour(depot, joueur, MAINTENANT, REGLAGES) == MON_CATALOGUE
    assert not booster_quotidien_disponible(depot, joueur, MAINTENANT, REGLAGES)
    with pytest.raises(BoosterDejaOuvert):
        ouvrir_booster_quotidien(depot, joueur, catalogue, REGLAGES, random.Random(3), MAINTENANT)


def test_xp_du_booster_du_jour_une_fois_par_jour_meme_avec_la_reserve():
    from joueurs_de_test import mettre_au_niveau

    depot, joueur, catalogue = joueur_avec_ecoutes(ecoutes_de_chaque_rarete())
    mettre_au_niveau(depot, joueur, 10, REGLAGES)
    ouvrir_booster_quotidien(depot, joueur, catalogue, REGLAGES, random.Random(1), MAINTENANT)
    ouvrir_booster_quotidien(depot, joueur, catalogue, REGLAGES, random.Random(2), MAINTENANT)
    du_jour = [g for g, _ in depot.journal_xp(joueur) if g.source == "booster_quotidien"]
    assert [g.cle for g in du_jour] == ["booster_quotidien:2026-12-16"]


def test_recharge_de_12_h_deux_boosters_par_jour():
    reglages = avec_statistiques(recharge={"1": 12})
    depot, joueur, catalogue = joueur_avec_ecoutes(ecoutes_de_chaque_rarete())
    matin, soir = a_paris(16, 9), a_paris(16, 15)
    ouvrir_booster_quotidien(depot, joueur, catalogue, reglages, random.Random(1), matin)
    assert not booster_quotidien_disponible(depot, joueur, matin, reglages)
    assert jeu.prochain_booster_quotidien(matin, 1, reglages) == a_paris(16, 12)
    ouvrir_booster_quotidien(depot, joueur, catalogue, reglages, random.Random(2), soir)
    assert depot.type_du_booster(joueur, "quotidien:2026-12-16T12") == CATALOGUE_COMMUN


def test_recharge_qui_ne_divise_pas_24_refusee():
    assert coherence.recharge_des_boosters_du_jour(REGLAGES) == []
    for refusee in (5, 7, 16, 48):
        problemes = coherence.recharge_des_boosters_du_jour(avec_statistiques(recharge={"1": 24, "10": refusee}))
        assert any("ne divise pas 24" in p for p in problemes), refusee
