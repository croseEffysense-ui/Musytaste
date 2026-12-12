"""Booster d'écoute (sections 3, 4.1 et 8 du document de conception) : gain par tranche d'écoute, report,
garde-fous, contenu, réserve « Ton écoute », récapitulatif et stockage."""

import copy
import random
import re
from collections import Counter
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from joueurs_de_test import boosters_ecoute_par_jour, mettre_au_niveau
from musytaste import booster_ecoute, jeu
from musytaste.booster import emplacements, poids_carte, reserve_de_repli, par_rarete, taux_avec_pitie, \
    taux_emplacement, tirer_booster, tirer_rarete
from musytaste.booster_ecoute import BoosterEcoute, EtatEcoute, calculer_gains
from musytaste.catalogue import Carte
from musytaste.depot import DepotMemoire, DepotSupabase, ImportConcurrent
from musytaste.ecoutes import AlbumSource, ArtisteSource, Ecoute, EcouteHistorique, MorceauSource, \
    ecoutes_simulees_continues
from musytaste.reglages import charger
from musytaste.stats_joueur import stat_joueur

REGLAGES = charger()
RACINE = Path(__file__).resolve().parents[1]
ORDRE = REGLAGES["raretes"]["ordre"]
MAINTENANT = datetime(2026, 12, 15, 18, 0, tzinfo=timezone.utc)  # 19 h à Paris
SEUIL_MIN = stat_joueur("recharge.ecoute", 2, REGLAGES)  # 120 min au niveau 2
ARTISTE = ArtisteSource("sim:artist:ecoute", "Artiste")
ALBUM = AlbumSource("sim:album:ecoute", "Album", (ARTISTE,))
DUREE_S = 600  # écoutes de 10 min : peu de cartes créées (plafond `cartes_creees_par_jour`)


def ecoutes(minutes: float, fin: datetime = MAINTENANT, prefixe: str = "m", source: str = "spotify_api",
            confiance: str = "haute") -> list[Ecoute]:
    """Écoutes valides à la suite, d'un morceau différent chacune, durant `minutes` en tout et finissant à `fin`."""
    resultat, reste, i = [], int(minutes * 60), 0
    while reste > 0:
        duree = min(DUREE_S, reste)
        debut = fin - timedelta(seconds=duree)
        morceau = MorceauSource(f"sim:track:{prefixe}{i}", f"Titre {prefixe}{i}", DUREE_S * 1000, (ARTISTE,))
        resultat.append(Ecoute(morceau, ALBUM, debut, duree, source, confiance))
        fin, reste, i = debut, reste - duree, i + 1
    return resultat


def historiques(liste: list[Ecoute]) -> list[EcouteHistorique]:
    return [EcouteHistorique.depuis(e) for e in liste]


def joueur(depot: DepotMemoire, niveau: int = 2, reglages: dict = REGLAGES) -> str:
    return mettre_au_niveau(depot, depot.joueur_par_spotify(f"spotify-{niveau}", "Joueur"), niveau, reglages)


def importer(depot, joueur_id, liste, reglages=REGLAGES, maintenant=MAINTENANT):
    return jeu.importer_ecoutes(depot, joueur_id, liste, reglages, maintenant, random.Random(1))


def reglages_avec(**stats) -> dict:
    """Copie des réglages avec des statistiques du booster d'écoute fixes : reserve=…, par_jour=…."""
    copie = copy.deepcopy(REGLAGES)
    noms = {"reserve": "reserve", "par_jour": "boosters_par_jour", "cartes": "cartes_par_booster"}
    for cle, valeur in stats.items():
        copie["progression"]["statistiques"][noms[cle]]["ecoute"] = {"1": valeur}
    return copie


# --- Tranches et report ---


@pytest.mark.parametrize("minutes, boosters, reste_min", [(119, 0, 119), (120, 1, 0), (250, 2, 10)])
def test_une_tranche_de_120_minutes_donne_un_booster(minutes, boosters, reste_min):
    """119 min : rien ; 120 min : 1 booster ; 250 min : 2 boosters et 10 min reportées."""
    depot = DepotMemoire()
    moi = joueur(depot)
    resultat = importer(depot, moi, ecoutes(minutes))
    assert resultat.boosters_ecoute_gagnes == boosters
    assert len(depot.boosters_ecoute(moi)) == boosters
    assert depot.etat_ecoute(moi).secondes == reste_min * 60


def test_la_duree_vient_des_statistiques_du_joueur():
    assert SEUIL_MIN == 120
    assert stat_joueur("recharge.ecoute", 15, REGLAGES) == 100  # un booster plus vite avec le niveau
    depot = DepotMemoire()
    moi = joueur(depot, 15)
    assert importer(depot, moi, ecoutes(100)).boosters_ecoute_gagnes == 1


def test_le_reste_est_reporte_sur_l_import_suivant():
    depot = DepotMemoire()
    moi = joueur(depot)
    importer(depot, moi, ecoutes(100, MAINTENANT - timedelta(hours=1), "a"))
    assert depot.etat_ecoute(moi).secondes == 100 * 60
    assert importer(depot, moi, ecoutes(30, MAINTENANT, "b")).boosters_ecoute_gagnes == 1
    assert depot.etat_ecoute(moi).secondes == 10 * 60


def test_la_tranche_garde_ses_ecoutes():
    """La tranche va du début de sa première écoute à la fin de celle qui la complète ; le reste de cette
    écoute ouvre la tranche suivante."""
    depot = DepotMemoire()
    moi = joueur(depot)
    liste = sorted(ecoutes(125), key=lambda e: e.debut)  # 5 min, puis 12 écoutes de 10 min
    importer(depot, moi, liste)
    [gagne] = depot.boosters_ecoute(moi)
    derniere = liste[-1]  # 5 + 11 × 10 = 115 min avant elle : elle complète la tranche
    assert gagne.debut == liste[0].debut and gagne.fin == MAINTENANT
    assert depot.etat_ecoute(moi).tranche_debut == derniere.debut
    assert depot.etat_ecoute(moi).secondes == 5 * 60


# --- Écoutes qui ne comptent pas ---


def test_ecoutes_trop_courtes_ignorees():
    depot = DepotMemoire()
    moi = joueur(depot)
    courtes = [replace(e, duree_ecoutee_s=REGLAGES["anti_triche"]["ecoute_valide_secondes"] - 1) for e in ecoutes(200)]
    importer(depot, moi, courtes)
    assert depot.etat_ecoute(moi).secondes == 0 and not depot.boosters_ecoute(moi)


def test_source_historique_ne_compte_pas():
    """Export RGPD (confiance « historique ») : gardé pour la maîtrise, mais aucune minute."""
    gains = calculer_gains(EtatEcoute(), historiques(ecoutes(200, source="export_rgpd", confiance="historique")),
                           [], [], 2, REGLAGES)
    assert gains.secondes_comptees == 0 and not gains.boosters


def test_un_meme_morceau_compte_3_fois_par_heure_au_plus():
    maximum = REGLAGES["anti_triche"]["morceau_max_par_heure"]
    morceau = ecoutes(3)[0].morceau
    boucle = [Ecoute(morceau, ALBUM, MAINTENANT - timedelta(minutes=4 * (maximum + 2 - i)), 180, "spotify_api", "haute")
              for i in range(maximum + 2)]  # 5 fois en 20 minutes, dans l'ordre
    gains = calculer_gains(EtatEcoute(), historiques(boucle), [], [], 2, REGLAGES)
    assert gains.secondes_comptees == maximum * 180
    # Les écoutes déjà dans l'historique comptent dans les 3.
    deja = historiques(boucle[:maximum])
    assert calculer_gains(EtatEcoute(), historiques(boucle[maximum:]), deja, [], 2, REGLAGES).secondes_comptees == 0
    # Une heure plus tard, il compte de nouveau.
    plus_tard = [replace(e, debut=e.debut + timedelta(hours=1)) for e in deja]
    assert calculer_gains(EtatEcoute(), plus_tard, deja, [], 2, REGLAGES).secondes_comptees == maximum * 180


def test_une_ecoute_importee_deux_fois_ne_compte_qu_une_fois():
    depot = DepotMemoire()
    moi = joueur(depot)
    liste = ecoutes(130)
    importer(depot, moi, liste)
    etat = depot.etat_ecoute(moi)
    resultat = importer(depot, moi, liste)
    assert resultat.ecoutes_ajoutees == 0 and resultat.boosters_ecoute_gagnes == 0
    assert depot.etat_ecoute(moi).secondes == etat.secondes and len(depot.boosters_ecoute(moi)) == 1


def test_meme_ecoute_avec_une_fin_arrondie_par_la_base():
    """La base garde la durée en réel : une fin recalculée à une fraction de seconde près est la même écoute."""
    e = historiques(ecoutes(10))[0]
    arrondie = replace(e, duree_ecoutee_s=e.duree_ecoutee_s + 0.0004)
    assert jeu.absentes_de_l_historique([e], [arrondie]) == []


def test_pas_de_minutes_avant_le_niveau_du_booster_d_ecoute():
    depot = DepotMemoire()
    moi = depot.joueur_par_spotify("debutant", None)  # niveau 1 : booster d'écoute verrouillé (niveau 2)
    resultat = importer(depot, moi, ecoutes(300))
    assert resultat.ecoutes_ajoutees and resultat.boosters_ecoute_gagnes == 0
    assert depot.etat_ecoute(moi).secondes == 0


# --- Plafond par jour et réserve ---


def test_plafond_par_jour_puis_reprise_le_lendemain():
    """3 boosters par jour au niveau 1 : la jauge s'arrête à une tranche complète, le reste est perdu ;
    le lendemain, la première écoute donne le booster en attente."""
    reglages = reglages_avec(reserve=10)
    par_jour = stat_joueur("boosters_par_jour.ecoute", 2, reglages)
    seuil = SEUIL_MIN * 60
    jour = historiques(ecoutes(SEUIL_MIN * (par_jour + 2), MAINTENANT - timedelta(minutes=30)))
    gains = calculer_gains(EtatEcoute(), jour, [], [], 2, reglages)
    assert len(gains.boosters) == par_jour
    assert gains.etat.secondes == seuil and gains.secondes_perdues == seuil
    assert booster_ecoute.bloque(gains.etat, list(gains.boosters), 2, MAINTENANT, reglages) == "jour"
    lendemain = historiques(ecoutes(10, MAINTENANT + timedelta(days=1), "j2"))
    suite = calculer_gains(gains.etat, lendemain, jour, list(gains.boosters), 2, reglages)
    assert len(suite.boosters) == 1 and suite.boosters[0].numero == par_jour + 1
    assert suite.etat.secondes == 10 * 60


def test_plafond_par_jour_suit_le_niveau():
    assert [stat_joueur("boosters_par_jour.ecoute", n, REGLAGES) for n in (1, 15, 35)] == [3, 4, 5]


def test_reserve_pleine():
    """Réserve de 2 au niveau 2 : la jauge s'arrête à 120 / 120, les minutes en plus sont perdues ; un booster
    ouvert libère une place, et la première écoute suivante donne le booster en attente."""
    depot = DepotMemoire()
    moi = joueur(depot)
    resultat = importer(depot, moi, ecoutes(SEUIL_MIN * 4, MAINTENANT - timedelta(hours=1), "a"))
    assert resultat.boosters_ecoute_gagnes == stat_joueur("reserve.ecoute", 2, REGLAGES) == 2
    assert depot.etat_ecoute(moi).secondes == SEUIL_MIN * 60
    assert jeu.jauge_ecoute(depot, moi, MAINTENANT, REGLAGES).bloque == "reserve"
    jeu.ouvrir_booster_ecoute(depot, moi, jeu.catalogue_du_jeu(depot, REGLAGES), REGLAGES, random.Random(2), MAINTENANT)
    # Un morceau déjà au catalogue (le plafond de cartes créées par jour est atteint).
    assert importer(depot, moi, ecoutes(10, MAINTENANT, "a")).boosters_ecoute_gagnes == 1
    assert depot.etat_ecoute(moi).secondes == 10 * 60


# --- Calcul dans la même opération que l'enregistrement ---


class DepotAvecImportConcurrent(DepotMemoire):
    """Un autre onglet importe une fois entre la lecture de l'état et l'enregistrement."""

    def __init__(self):
        super().__init__()
        self.concurrents = 1

    def enregistrer_ecoutes_et_boosters(self, joueur_id, liste, moment, avant, apres, gagnes):
        if self.concurrents:
            self.concurrents -= 1
            super().enregistrer_ecoutes_et_boosters(joueur_id, liste, moment, avant, apres, gagnes)
        return super().enregistrer_ecoutes_et_boosters(joueur_id, liste, moment, avant, apres, gagnes)


def test_import_concurrent_refait_le_calcul_sans_compter_deux_fois():
    depot = DepotAvecImportConcurrent()
    moi = joueur(depot)
    resultat = importer(depot, moi, ecoutes(130))
    assert resultat.ecoutes_ajoutees == 0  # l'autre import les a déjà gardées
    assert len(depot.boosters_ecoute(moi)) == 1 and depot.etat_ecoute(moi).secondes == 10 * 60


def test_etat_perime_refuse_sans_rien_enregistrer():
    depot = DepotMemoire()
    moi = joueur(depot)
    importer(depot, moi, ecoutes(10, prefixe="a"))
    perime = EtatEcoute(version=0)
    with pytest.raises(ImportConcurrent):
        depot.enregistrer_ecoutes_et_boosters(moi, historiques(ecoutes(10, prefixe="b")), MAINTENANT, perime,
                                              EtatEcoute(1), [])
    assert len(depot.historique(moi)) == 1


# --- Contenu du booster ---


def joueur_avec_un_booster(reglages: dict = REGLAGES):
    depot = DepotMemoire()
    moi = joueur(depot, reglages=reglages)
    importer(depot, moi, ecoutes(SEUIL_MIN, MAINTENANT - timedelta(hours=1), "t"), reglages)
    importer(depot, moi, ecoutes(60, MAINTENANT, "hors"), reglages)  # pas dans la tranche du booster
    return depot, moi


def test_ouvrir_un_booster_d_ecoute():
    depot, moi = joueur_avec_un_booster()
    choix_avant = jeu.boosters_du_jour_a_ouvrir(depot, moi, MAINTENANT, REGLAGES)
    ouvert = jeu.ouvrir_booster_ecoute(depot, moi, jeu.catalogue_du_jeu(depot, REGLAGES), REGLAGES, random.Random(3),
                                       MAINTENANT)
    assert ouvert.type_booster == jeu.ECOUTE
    assert len(ouvert) == stat_joueur("cartes_par_booster.ecoute", 2, REGLAGES)
    assert ORDRE.index(ouvert[-1].rarete) >= ORDRE.index("peu_commune")  # garantie en dernier
    assert ouvert.total_vinyles >= 1 and len(ouvert.taps) == len(ouvert)
    assert ouvert.xp_par_carte[0] > 0  # nouvelle carte : XP mise de côté, donnée au retournement
    assert depot.type_du_booster(moi, "ecoute:1") == jeu.ECOUTE
    assert any(g.source == "booster_ecoute" for g, _ in depot.journal_xp(moi))
    # Il s'ajoute aux boosters horaires : le choix du créneau reste à faire.
    assert jeu.boosters_du_jour_a_ouvrir(depot, moi, MAINTENANT, REGLAGES) == choix_avant
    assert jeu.choix_du_jour(depot, moi, MAINTENANT, REGLAGES) is None
    with pytest.raises(jeu.BoosterDejaOuvert):
        jeu.ouvrir_booster_ecoute(depot, moi, jeu.catalogue_du_jeu(depot, REGLAGES), REGLAGES, random.Random(4),
                                  MAINTENANT)


def test_booster_d_ecoute_verrouille_sous_son_niveau():
    depot, moi = DepotMemoire(), None
    moi = depot.joueur_par_spotify("debutant", None)
    with pytest.raises(jeu.deblocages.NiveauInsuffisant):
        jeu.ouvrir_booster_ecoute(depot, moi, [Carte("x", "X", "morceau", "Morceau", "commune")], REGLAGES,
                                  random.Random(1), MAINTENANT)


def test_xp_du_booster_pour_les_3_premiers_du_jour():
    maximum = REGLAGES["progression"]["xp"]["booster_ecoute_max_par_jour"]
    jour = MAINTENANT.date()
    boosters = [BoosterEcoute(n, MAINTENANT, MAINTENANT, jour) for n in range(1, maximum + 2)]
    gains = [booster_ecoute.gain_xp_du_booster(b, boosters, REGLAGES) for b in boosters]
    assert [len(g) for g in gains] == [1] * maximum + [0]
    assert gains[0][0].montant == REGLAGES["progression"]["xp"]["booster_ecoute"]
    assert len({g[0].cle for g in gains if g}) == maximum  # une clé par booster : jamais donnée deux fois


def test_ton_ecoute_limitee_a_la_tranche():
    depot, moi = joueur_avec_un_booster()
    [gagne] = depot.boosters_ecoute(moi)
    perimetre = booster_ecoute.perimetre_ton_ecoute(gagne, depot.historique(moi), depot.entites_catalogue(), REGLAGES)
    morceaux = {c for c in perimetre if c.startswith("morceau:")}
    assert morceaux and all(":t" in c for c in morceaux)  # aucune écoute « hors » tranche
    assert f"album:{ALBUM.id}" in perimetre and f"artiste:{ARTISTE.id}" in perimetre


CATALOGUE = [Carte(f"cat:{r}:{i}", f"Carte {i}", "morceau", "Morceau", r) for r in ORDRE for i in range(10)]


def test_ton_ecoute_tiree_avec_sa_part():
    """45 % des cartes viennent de Ton écoute ; le reste de tout le catalogue (qui la contient aussi)."""
    ton_ecoute = {f"cat:{r}:0" for r in ORDRE}  # 1 carte sur 10 de chaque rareté
    rng, dedans, total = random.Random(5), 0, 0
    for _ in range(20_000):
        for carte in tirer_booster("ecoute", CATALOGUE, REGLAGES, rng, niveau=2, ton_ecoute=ton_ecoute):
            dedans += carte.id in ton_ecoute
            total += 1
    reserves = REGLAGES["tirage"]["reserves"]
    part = reserves["ton_ecoute"] / sum(reserves.values())
    assert dedans / total == pytest.approx(part + (1 - part) * 0.1, abs=0.01)


def test_ton_ecoute_sans_la_rarete_tiree_se_replie_sans_baisser_la_rarete():
    ton_ecoute = {"cat:commune:0"}
    rng = random.Random(6)
    for _ in range(2_000):
        tirees = tirer_booster("ecoute", CATALOGUE, REGLAGES, rng, niveau=2, ton_ecoute=ton_ecoute)
        assert ORDRE.index(tirees[-1].rarete) >= ORDRE.index("peu_commune")


def test_fraicheur_dans_ton_ecoute():
    """Une carte déjà possédée pèse 3 fois moins dans Ton écoute."""
    ton_ecoute = {f"cat:{r}:{i}" for r in ORDRE for i in (0, 1)}
    possedees = {f"cat:{r}:0" for r in ORDRE}
    reglages = copy.deepcopy(REGLAGES)
    reglages["tirage"]["reserves"] = {"ton_ecoute": 100, "affinite": 0, "ecoute_ami": 0, "decouverte": 0}
    rng, compte = random.Random(7), Counter()
    for _ in range(20_000):
        for carte in tirer_booster("ecoute", CATALOGUE, reglages, rng, niveau=2, ton_ecoute=ton_ecoute, possedees=possedees):
            compte[carte.id in possedees] += 1
    assert compte[False] / compte[True] == pytest.approx(1 / REGLAGES["tirage"]["poids_carte_possedee"], rel=0.05)


def test_simulation_de_100_000_boosters_d_ecoute():
    """Répartition des raretés au niveau 1, sans pitié (tableau de la section 4.1)."""
    rng, par_carte, epique, legendaire = random.Random(8), Counter(), 0, 0
    n = 100_000
    for _ in range(n):
        tirees = tirer_booster("ecoute", CATALOGUE, REGLAGES, rng, niveau=1, ton_ecoute={"cat:commune:0"})
        par_carte.update(c.rarete for c in tirees)
        epique += any(ORDRE.index(c.rarete) >= ORDRE.index("epique") for c in tirees)
        legendaire += any(c.rarete == "legendaire" for c in tirees)
    cartes = sum(par_carte.values())
    print("\nBooster d'écoute : " + " / ".join(f"{r} {100 * par_carte[r] / cartes:.1f} %" for r in ORDRE)
          + f" ; au moins 1 Épique ou mieux {100 * epique / n:.1f} %, au moins 1 Légendaire {100 * legendaire / n:.2f} %")
    attendu = {"commune": 31, "peu_commune": 51.5, "rare": 12.5, "epique": 4.25, "legendaire": 0.75}
    for rarete, pct in attendu.items():
        assert 100 * par_carte[rarete] / cartes == pytest.approx(pct, abs=0.5), rarete
    assert 100 * epique / n == pytest.approx(9.8, abs=0.5)
    assert 100 * legendaire / n == pytest.approx(1.5, abs=0.2)
    doc = (RACINE / "docs" / "game-design.md").read_text(encoding="utf-8")
    assert "| Au moins 1 Épique ou mieux | ~34 % | ~41 % | ~9,8 % |" in doc


def ancien_tirage(type_booster, catalogue, reglages, rng, bonus=0, perimetre=None, niveau=None):
    """Le tirage des boosters horaires avant le booster d'écoute, recopié tel quel."""
    groupes = par_rarete(catalogue)
    dans_perimetre = groupes if perimetre is None else par_rarete([c for c in catalogue if c.id in perimetre])
    cartes = []
    for emplacement in emplacements(type_booster, niveau, reglages):
        rarete = tirer_rarete(taux_avec_pitie(taux_emplacement(emplacement, reglages), bonus, reglages), rng)
        reserve = reserve_de_repli(rarete, dans_perimetre, groupes, catalogue, reglages)
        cartes.append(rng.choices(reserve, weights=[poids_carte(c, reglages) for c in reserve], k=1)[0])
    return cartes


@pytest.mark.parametrize("type_booster", jeu.TYPES_QUOTIDIENS)
def test_les_boosters_horaires_ne_changent_pas(type_booster):
    perimetre = {c.id for c in CATALOGUE[::3]}
    for graine in range(200):
        for p in (None, perimetre):
            assert (tirer_booster(type_booster, CATALOGUE, REGLAGES, random.Random(graine), 1.5, p, 10)
                    == ancien_tirage(type_booster, CATALOGUE, REGLAGES, random.Random(graine), 1.5, p, 10))


# --- Simulation et écoutes fictives ---


@pytest.mark.parametrize("nom", list(REGLAGES["progression"]["simulation"]["profils"]))
def test_le_modele_des_simulations_suit_le_vrai_calcul(nom):
    """tests/joueurs_de_test.boosters_ecoute_par_jour donne les boosters d'une journée comme `calculer_gains`."""
    minutes = REGLAGES["progression"]["simulation"]["profils"][nom]["minutes_ecoute_par_jour"]
    reglages = reglages_avec(reserve=10)
    for niveau in (2, 15, 35):
        jour = historiques(ecoutes(minutes, MAINTENANT.replace(hour=20)))
        gains = calculer_gains(EtatEcoute(), jour, [], [], niveau, reglages)
        assert len(gains.boosters) == boosters_ecoute_par_jour(minutes, niveau, reglages), niveau


def test_ecoutes_fictives_continues():
    """Outil d'aperçu : 120 min d'écoutes fictives valides donnent exactement un booster."""
    liste = ecoutes_simulees_continues(REGLAGES, random.Random(9), MAINTENANT, SEUIL_MIN)
    assert sum(e.duree_ecoutee_s for e in liste) == SEUIL_MIN * 60
    assert all(e.duree_ecoutee_s >= REGLAGES["anti_triche"]["ecoute_valide_secondes"] for e in liste)
    gains = calculer_gains(EtatEcoute(), historiques(liste), [], [], 2, REGLAGES)
    assert len(gains.boosters) == 1 and gains.etat.secondes == 0


# --- Récapitulatif et onglet Niveau ---


def test_recapitulatif_compte_les_boosters_d_ecoute_gagnes_pendant_l_absence():
    from interface import attente_html

    depot, moi = joueur_avec_un_booster()
    attente = jeu.boosters_en_attente(depot, moi, MAINTENANT, REGLAGES, depuis=MAINTENANT - timedelta(days=1))
    assert attente.ecoute == 1 and attente.ecoute_gagnes == 1 and attente.nouveaux
    assert attente.a_ouvrir == attente.horaires + attente.offerts + 1
    html = attente_html(attente, MAINTENANT)
    assert "1 booster d’écoute gagné pendant votre absence" in html and "1 booster d’écoute prêt" in html
    plus_tard = jeu.boosters_en_attente(depot, moi, MAINTENANT, REGLAGES, depuis=MAINTENANT + timedelta(minutes=1))
    assert plus_tard.ecoute_gagnes == 0


def test_onglet_niveau_montre_le_booster_d_ecoute():
    admin = __import__("json").loads((RACINE / "config" / "reglages_admin.json").read_text(encoding="utf-8"))
    groupe = next(g for g in admin["statistiques"]["groupes"] if g["titre"] == "Booster d'écoute")
    assert not groupe.get("bientot")
    assert set(groupe["cles"]) == {"recharge.ecoute", "boosters_par_jour.ecoute", "reserve.ecoute", "cartes_par_booster.ecoute"}
    assert all(c in admin["statistiques"]["libelles"] for c in groupe["cles"])


# --- Stockage ---


def test_supabase_envoie_tout_a_la_fonction_sql():
    class Client:
        def __init__(self, reponse):
            self.reponse, self.appels = reponse, []

        def rpc(self, nom, parametres):
            self.appels.append((nom, parametres))
            return self

        def execute(self):
            if isinstance(self.reponse, Exception):
                raise self.reponse
            return type("R", (), {"data": self.reponse})()

    gagne = BoosterEcoute(1, MAINTENANT - timedelta(hours=2), MAINTENANT, MAINTENANT.date())
    client = Client(13)
    ajoutees = DepotSupabase(client).enregistrer_ecoutes_et_boosters(
        "moi", historiques(ecoutes(130)), MAINTENANT, EtatEcoute(version=4), EtatEcoute(600, MAINTENANT), [gagne])
    nom, p = client.appels[0]
    assert ajoutees == 13 and nom == "enregistrer_ecoutes_et_boosters"
    assert p["p_version"] == 4 and p["p_secondes"] == 600 and len(p["p_ecoutes"]) == 13
    assert p["p_boosters"] == [{"numero": 1, "debut": gagne.debut.isoformat(), "fin": gagne.fin.isoformat(),
                                "jour": gagne.jour.isoformat()}]
    with pytest.raises(ImportConcurrent):
        DepotSupabase(Client(Exception("P0003 Musytaste : import concurrent."))).enregistrer_ecoutes_et_boosters(
            "moi", [], MAINTENANT, EtatEcoute(), EtatEcoute(), [])


def test_suppression_du_compte_efface_les_boosters_d_ecoute():
    depot, moi = joueur_avec_un_booster()
    depot._effacer_donnees_personnelles(moi, next(s for s, j in depot._joueurs.items() if j["id"] == moi))
    assert depot.boosters_ecoute(moi) == [] and depot.etat_ecoute(moi) == EtatEcoute()


def test_migration_du_booster_d_ecoute():
    migration = (RACINE / "supabase" / "migrations" / "20261227090000_booster_ecoute.sql").read_text(encoding="utf-8")
    schema = (RACINE / "supabase" / "schema.sql").read_text(encoding="utf-8")
    code = re.sub(r"--.*", "", migration)
    assert code.strip().startswith("begin;") and code.strip().endswith("commit;")
    assert "raise exception" in code and "for update" in code
    for interdit in ("truncate", "drop ", "delete from"):
        assert interdit not in code.lower(), interdit
    bloc = migration[migration.index("alter table joueurs add column if not exists ecoute_secondes"):migration.index("\ncommit;")]
    assert bloc.strip() in schema  # même bloc dans le schéma complet
    assert "joueur_id uuid not null references joueurs(id) on delete cascade" in bloc  # supprimé avec le compte
    assert "create or replace function enregistrer_ecoutes_et_boosters(" in code and "to service_role" in code


def test_l_app_a_les_droits_sur_la_table_du_booster_d_ecoute():
    """Sans ces droits, l'app (service_role) reçoit « permission denied » sur boosters_ecoute."""
    droits = "grant select, insert on boosters_ecoute to service_role;"
    migration = (RACINE / "supabase" / "migrations" / "20261227100000_droits_booster_ecoute.sql").read_text(encoding="utf-8")
    schema = (RACINE / "supabase" / "schema.sql").read_text(encoding="utf-8")
    assert droits in migration and droits in schema
    code = re.sub(r"--.*", "", migration).strip()
    assert code.startswith("begin;") and code.endswith("commit;")


def test_ecoutes_fictives_continues_sans_doublon_ni_minute_perdue():
    """Outil d'aperçu après d'autres écoutes du même morceau : aucune n'est prise pour un doublon ni écartée par
    `morceau_max_par_heure`, toutes les minutes comptent."""
    from musytaste.ecoutes import absentes_de_l_historique

    deja = historiques(ecoutes_simulees_continues(REGLAGES, random.Random(10), MAINTENANT, 90))
    connus = {e.morceau_id for e in deja}
    for graine in range(30):
        liste = historiques(ecoutes_simulees_continues(REGLAGES, random.Random(graine), MAINTENANT, 130, deja, connus))
        assert len(absentes_de_l_historique(liste, deja)) == len(liste)
        comptees = booster_ecoute.ecoutes_comptees(liste, deja, REGLAGES)
        assert sum(e.duree_ecoutee_s for e in comptees) == 130 * 60
        assert {e.morceau_id for e in liste} <= connus  # aucune carte à créer
