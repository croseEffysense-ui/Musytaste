"""Niveaux et XP des joueurs (section 6 du document de conception)."""

import math
import random
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from musytaste import deblocages, progression
from musytaste.booster import emplacements, taux_emplacement, tirer_rarete
from musytaste.catalogue import cartes, lot_depuis_ecoutes
from musytaste.depot import DepotMemoire
from musytaste.ecoutes import AlbumSource, ArtisteSource, Ecoute, MorceauSource
from musytaste.jeu import (
    crediter_xp_en_attente,
    importer_ecoutes,
    jour_de_jeu,
    ouvrir_booster_quotidien,
    synchroniser_xp,
)
from musytaste.maitrise import Maitrise
from musytaste.progression import GainXP, etat_niveau, xp_pour_niveau
from musytaste.reglages import charger
from musytaste.stats_joueur import stat_joueur
from joueurs_de_test import boosters_des_le_niveau_1, boosters_ecoute_par_jour, minutes_d_ecoute

# Ces tests comptent l'XP au point près, avec des joueurs neufs (niveau 1).
REGLAGES = boosters_des_le_niveau_1(charger())
PROG = REGLAGES["progression"]
XP = PROG["xp"]
MAX = PROG["niveau_max"]
UTC = timezone.utc
MAINTENANT = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)


# --- Courbe de niveaux (6.2) ---


def test_courbe_lue_dans_les_reglages():
    autres = {**REGLAGES, "progression": {**PROG, "coefficient": 10, "exposant": 2}}
    assert xp_pour_niveau(3, autres) == 40
    assert xp_pour_niveau(1, REGLAGES) == 0
    assert xp_pour_niveau(2, REGLAGES) == PROG["coefficient"]


@pytest.mark.parametrize("niveau, xp", [(1, 0), (2, 6), (5, 221), (10, 1816), (25, 23265), (50, 148820)])
def test_courbe_du_tableau_6_2(niveau, xp):
    """XP totale = 6 × (N − 1)^2,6, arrondie à l'entier le plus proche."""
    assert xp_pour_niveau(niveau, REGLAGES) == xp


def test_courbe_strictement_croissante():
    seuils = [xp_pour_niveau(n, REGLAGES) for n in range(1, MAX + 1)]
    assert all(a < b for a, b in zip(seuils, seuils[1:]))


def test_niveau_hors_limites_refuse():
    with pytest.raises(ValueError):
        xp_pour_niveau(0, REGLAGES)
    with pytest.raises(ValueError):
        xp_pour_niveau(MAX + 2, REGLAGES)


def test_etat_au_debut_du_jeu():
    etat = etat_niveau(0, REGLAGES)
    assert (etat.niveau, etat.xp_dans_niveau, etat.xp_du_niveau, etat.xp_manquante) == (1, 0, 6, 6)
    assert etat.part == 0 and not etat.est_max


def test_etat_aux_bornes_d_un_niveau():
    debut, suivant = xp_pour_niveau(10, REGLAGES), xp_pour_niveau(11, REGLAGES)
    assert etat_niveau(debut - 1, REGLAGES).niveau == 9
    etat = etat_niveau(debut, REGLAGES)
    assert (etat.niveau, etat.xp_dans_niveau, etat.xp_du_niveau) == (10, 0, suivant - debut)
    etat = etat_niveau(suivant - 1, REGLAGES)
    assert (etat.niveau, etat.xp_manquante) == (10, 1)


def test_xp_negative_traitee_comme_zero():
    assert etat_niveau(-5, REGLAGES).niveau == 1


def test_niveau_maximum():
    seuil = xp_pour_niveau(MAX, REGLAGES)
    for xp in (seuil, seuil * 10):
        etat = etat_niveau(xp, REGLAGES)
        assert etat.niveau == MAX and etat.est_max
        assert etat.xp_manquante == 0 and etat.part == 1.0
        assert etat.xp_totale == xp  # l'XP continue de s'accumuler au-delà


def test_fixer_le_niveau_arrive_au_debut_du_niveau():
    for niveau, depuis in ((7, 0), (3, 5000), (MAX, 12)):
        ecart = progression.xp_pour_fixer_niveau(niveau, depuis, REGLAGES)
        etat = etat_niveau(depuis + ecart, REGLAGES)
        assert etat.niveau == niveau and etat.xp_dans_niveau == 0


# --- Sources d'XP (6.1) ---


def test_montants_des_sources():
    jour = MAINTENANT.date()
    assert progression.gain_booster_quotidien(jour, REGLAGES).montant == XP["booster_quotidien"]
    gains = progression.gains_nouvelles_cartes({f"artiste:{r}": r for r in XP["nouvelle_carte"]}, REGLAGES)
    assert {g.cle: g.montant for g in gains} == {f"carte:artiste:{r}": n for r, n in XP["nouvelle_carte"].items()}
    assert all(g.source == "nouvelle_carte" for g in gains)


def test_palier_donne_aussi_les_paliers_sautes():
    """Pré-maîtrise appliquée à l'obtention : une carte qui arrive en Or rapporte Bronze, Argent et Or."""
    maitrises = {
        "album:x": Maitrise(70, "or", 180, "platine"),
        "artiste:y": Maitrise(0, "vierge", 5, "bronze"),    # Vierge : rien de plus que la carte
        "artiste:w": Maitrise(6, "bronze", 10, "argent"),   # Bronze : son XP
        "morceau:z": Maitrise(12, None, None, None, en_attente=12),  # pas obtenue : rien
    }
    gains = progression.gains_paliers(maitrises, REGLAGES)
    paliers = XP["palier_maitrise"]
    assert {g.cle: g.montant for g in gains} == {
        "palier:album:x:bronze": paliers["bronze"], "palier:album:x:argent": paliers["argent"],
        "palier:album:x:or": paliers["or"], "palier:artiste:w:bronze": paliers["bronze"],
    }


def test_gains_d_apercu_distincts():
    assert progression.gain_apercu(10).cle != progression.gain_apercu(10).cle


def test_le_meme_gain_ne_compte_qu_une_fois():
    depot = DepotMemoire()
    joueur = depot.joueur_par_spotify("sp", "A")
    gain = GainXP("nouvelle_carte", "carte:artiste:a", 25)
    assert depot.gagner_xp(joueur, [gain, gain], MAINTENANT) == 25
    assert depot.gagner_xp(joueur, [gain], MAINTENANT) == 25
    assert len(depot.journal_xp(joueur)) == 1


def test_xp_totale_egale_au_journal():
    depot = DepotMemoire()
    joueur = depot.joueur_par_spotify("sp", "A")
    depot.gagner_xp(joueur, [GainXP("nouvelle_carte", "carte:a", 5), GainXP("palier_maitrise", "palier:a:argent", 20)], MAINTENANT)
    depot.gagner_xp(joueur, [progression.gain_apercu(-10)], MAINTENANT)
    assert depot.xp_joueur(joueur) == sum(g.montant for g, _ in depot.journal_xp(joueur)) == 15


def univers(n_morceaux: int = 3):
    artiste = ArtisteSource("sim:artist:a", "Néon Club")
    album = AlbumSource("sim:album:1", "Velours Express", (artiste,))
    return [
        Ecoute(MorceauSource(f"sim:track:{i}", f"Titre {i}", 200_000, (artiste,)), album, MAINTENANT - timedelta(days=1, minutes=i),
               150, "simulation", "haute")
        for i in range(n_morceaux)
    ]


def joueur_avec_catalogue(rarete: str = "commune"):
    """Un joueur dont les écoutes ont construit un petit catalogue, toutes les cartes d'une même rareté."""
    depot = DepotMemoire()
    joueur = depot.joueur_par_spotify("sp", "Testeur")
    ecoutes = univers()
    depot.enregistrer_lot([replace(e, rarete=rarete) for e in lot_depuis_ecoutes(ecoutes, REGLAGES)], joueur, MAINTENANT)
    importer_ecoutes(depot, joueur, ecoutes, REGLAGES, MAINTENANT)
    return depot, joueur


def test_booster_quotidien_donne_son_xp_une_fois_par_jour():
    depot, joueur = joueur_avec_catalogue()
    catalogue = cartes(depot.entites_catalogue(), REGLAGES)
    tirees = ouvrir_booster_quotidien(depot, joueur, catalogue, REGLAGES, random.Random(1), MAINTENANT)
    assert depot.xp_joueur(joueur) == XP["booster_quotidien"]  # les cartes rapportent quand on les retourne
    crediter_xp_en_attente(depot, joueur, MAINTENANT)
    nouvelles = {c.id: c.rarete for c in tirees}
    attendu = XP["booster_quotidien"] + sum(XP["nouvelle_carte"][r] for r in nouvelles.values())
    assert depot.xp_joueur(joueur) == attendu
    cles = {g.cle for g, _ in depot.journal_xp(joueur)}
    assert f"booster_quotidien:{jour_de_jeu(MAINTENANT, REGLAGES).isoformat()}" in cles


def test_booster_de_test_sans_xp_de_booster():
    """Le booster supplémentaire de l'aperçu ne redonne pas l'XP du booster horaire ; ses cartes nouvelles, si."""
    depot, joueur = joueur_avec_catalogue()
    catalogue = cartes(depot.entites_catalogue(), REGLAGES)
    ouvrir_booster_quotidien(depot, joueur, catalogue, REGLAGES, random.Random(1), MAINTENANT, ignorer_limite=True)
    assert depot.journal_xp(joueur) == []
    crediter_xp_en_attente(depot, joueur, MAINTENANT)
    sources = [g.source for g, _ in depot.journal_xp(joueur)]
    assert "booster_quotidien" not in sources and "nouvelle_carte" in sources


def test_carte_deja_possedee_ne_redonne_pas_d_xp():
    depot, joueur = joueur_avec_catalogue()
    catalogue = cartes(depot.entites_catalogue(), REGLAGES)
    ouvrir_booster_quotidien(depot, joueur, catalogue, REGLAGES, random.Random(1), MAINTENANT)
    crediter_xp_en_attente(depot, joueur, MAINTENANT)
    avant = depot.xp_joueur(joueur)
    second = ouvrir_booster_quotidien(depot, joueur, catalogue, REGLAGES, random.Random(2), MAINTENANT + timedelta(days=1))
    assert second.xp_reservee == [] and second.xp_par_carte == [0] * len(second)
    # Le catalogue a 5 cartes et le joueur les a toutes après le premier booster de 6 : seul le booster compte.
    assert len(depot.collection(joueur)) == len(catalogue)
    assert depot.xp_joueur(joueur) == avant + XP["booster_quotidien"]


def test_synchro_rattrape_cartes_et_paliers_une_seule_fois():
    """Joueur qui avait des cartes avant l'XP : la synchro donne l'XP de ses cartes et de ses paliers."""
    depot, joueur = joueur_avec_catalogue()
    entites = depot.entites_catalogue()
    for entite in entites:  # cartes obtenues avant ses écoutes : la maîtrise compte en plein
        depot.ajouter_carte(joueur, entite.carte_id, 6, MAINTENANT - timedelta(days=30))
    total = synchroniser_xp(depot, joueur, entites, REGLAGES, MAINTENANT)
    sources = [g.source for g, _ in depot.journal_xp(joueur)]
    assert sources.count("nouvelle_carte") == len(entites)
    # 3 écoutes : l'artiste reste Bronze, l'album aussi (seuil Argent 15) ; chaque morceau 1 pt (seuil 5).
    assert sources.count("palier_maitrise") == 0
    assert total == len(entites) * XP["nouvelle_carte"]["commune"]
    assert synchroniser_xp(depot, joueur, entites, REGLAGES, MAINTENANT) == total  # rien de plus


def test_synchro_donne_l_xp_d_un_palier_atteint():
    depot, joueur = joueur_avec_catalogue()
    entites = depot.entites_catalogue()
    artiste = next(e for e in entites if e.categorie == "artiste")
    depot.ajouter_carte(joueur, artiste.carte_id, 6, MAINTENANT - timedelta(days=30))
    plus = [replace(e, debut=MAINTENANT - timedelta(hours=1, minutes=i)) for i, e in enumerate(univers(12))]
    importer_ecoutes(depot, joueur, plus, REGLAGES, MAINTENANT)  # 3 + 12 écoutes : l'artiste passe Argent
    synchroniser_xp(depot, joueur, depot.entites_catalogue(), REGLAGES, MAINTENANT)
    cles = {g.cle for g, _ in depot.journal_xp(joueur)}
    assert f"palier:{artiste.carte_id}:argent" in cles


# --- Simulation de progression ---


def simuler(profil: dict, rng: random.Random) -> dict[int, int]:
    """Jour où le profil atteint chaque niveau (jour 1 = premier jour de jeu).

    Tirages réels des raretés dans un catalogue fictif : la part de cartes nouvelles baisse à mesure
    que la collection se remplit. Les sources pas encore codées sont modélisées avec leurs montants.
    Statistiques du joueur au niveau du début de chaque jour : cartes par booster, boosters d'écoute (minutes
    d'écoute du profil, fixes), échanges par jour (une fois débloqués).
    """
    conf = PROG["simulation"]
    poids = REGLAGES["catalogue"]["rarete_creation"]["morceau"]
    raretes_catalogue = rng.choices(list(poids), weights=list(poids.values()), k=conf["taille_catalogue"])
    par_rarete: dict[str, list[int]] = {}
    for i, rarete in enumerate(raretes_catalogue):
        par_rarete.setdefault(rarete, []).append(i)
    minutes = minutes_d_ecoute(profil, REGLAGES)

    possedees: set[int] = set()
    xp, jours, niveau = 0, {}, 1
    for jour in range(1, conf["jours_max"] + 1):
        ecoute_par_jour = boosters_ecoute_par_jour(minutes, niveau, REGLAGES)
        tirages = ["catalogue_commun"] + ["ecoute"] * ecoute_par_jour
        nouvelles = {}
        for type_booster in tirages:
            for emplacement in emplacements(type_booster, niveau, REGLAGES):
                rarete = tirer_rarete(taux_emplacement(emplacement, REGLAGES), rng)
                carte = rng.choice(par_rarete.get(rarete) or range(len(raretes_catalogue)))
                if carte not in possedees:
                    possedees.add(carte)
                    nouvelles[f"carte:{carte}"] = raretes_catalogue[carte]
        xp += XP["booster_quotidien"]
        xp += min(ecoute_par_jour, XP["booster_ecoute_max_par_jour"]) * XP["booster_ecoute"]
        xp += sum(g.montant for g in progression.gains_nouvelles_cartes(nouvelles, REGLAGES))
        xp += min(profil["missions_par_jour"], XP["missions_par_jour"]) * XP["mission_quotidienne"]
        if deblocages.est_debloque("echanges", niveau, REGLAGES):
            echanges = min(profil["echanges_par_jour"], stat_joueur("echanges_par_jour", niveau, REGLAGES))
            xp += echanges * REGLAGES["echanges"]["xp_par_echange"]
        for palier, frequence in profil["paliers_par_jour"].items():
            fois = int(frequence) + (rng.random() < frequence % 1)
            xp += fois * XP["palier_maitrise"][palier]
        while niveau < MAX and xp >= xp_pour_niveau(niveau + 1, REGLAGES):
            niveau += 1
            jours[niveau] = jour
        if niveau == MAX:
            break
    return jours


@pytest.fixture(scope="module")
def progressions():
    return {nom: simuler(profil, random.Random(7)) for nom, profil in PROG["simulation"]["profils"].items()}


def test_simulation_joueur_regulier_suit_le_tableau_6_2(progressions):
    """Tableau 6.2 : niveau 5 jour 1, niveau 10 jour 5, niveau 25 ~2 mois, niveau 50 ~13 mois."""
    jours = progressions["regulier"]
    print(f"\nJoueur régulier : {jours[5]=} {jours[10]=} {jours[25]=} {jours[50]=}")
    assert jours[5] <= 2
    assert 3 <= jours[10] <= 8
    assert 45 <= jours[25] <= 80
    assert 330 <= jours[50] <= 460


def test_simulation_joueur_leger_suit_le_tableau_6_2(progressions):
    """Tableau 6.2 : niveau 5 jour 2, niveau 10 jour 10, niveau 25 ~4 mois, niveau 50 ~2 ans et plus."""
    jours = progressions["leger"]
    print(f"\nJoueur léger : {jours[5]=} {jours[10]=} {jours.get(25)=} {jours.get(50)=}")
    assert jours[5] <= 3
    assert 6 <= jours[10] <= 15
    assert 90 <= jours[25] <= 160
    assert jours.get(50, PROG["simulation"]["jours_max"]) >= 650


def test_simulation_gros_auditeur_a_peine_plus_rapide(progressions):
    """Section 8 : écouter beaucoup plus ne fait pas monter beaucoup plus vite (gros auditeur ≈ 1,5 × régulier
    au plus) : les boosters d'écoute ne rapportent d'XP que 4 fois par jour, l'XP vient surtout du reste."""
    gros, regulier = progressions["gros_auditeur"], progressions["regulier"]
    print(f"\nGros auditeur : {gros[5]=} {gros[10]=} {gros[25]=} {gros[50]=}")
    for niveau in (10, 25, 50):
        assert gros[niveau] <= regulier[niveau]
        assert regulier[niveau] <= 1.5 * gros[niveau]


def cartes_par_jour(profil: dict, niveau: int) -> int:
    """Cartes tirées en un jour par un profil (booster horaire « Catalogue commun » et boosters d'écoute)."""
    ecoute = boosters_ecoute_par_jour(minutes_d_ecoute(profil, REGLAGES), niveau, REGLAGES)
    return len(emplacements("catalogue_commun", niveau, REGLAGES)) + ecoute * len(emplacements("ecoute", niveau, REGLAGES))


def test_cartes_gagnees_par_jour_du_niveau_1_au_niveau_max_sans_emballement(progressions):
    """Statistiques du joueur : le nombre de cartes par jour monte avec le niveau, sans s'emballer (au plus
    `cartes_par_jour_rapport_max` fois celui du niveau 1). Rapport (pytest -s) : niveau, cartes par jour et
    jour où le joueur régulier atteint ce niveau."""
    rapport_max = PROG["simulation"]["cartes_par_jour_rapport_max"]
    print("\nCartes par jour (régulier / gros auditeur / léger) et jour atteint par le régulier")
    for nom, profil in PROG["simulation"]["profils"].items():
        serie = [cartes_par_jour(profil, n) for n in range(1, MAX + 1)]
        assert all(a <= b for a, b in zip(serie, serie[1:])), nom  # jamais moins de cartes en montant
        assert serie[-1] <= rapport_max * serie[0], f"{nom} : emballement ({serie[0]} → {serie[-1]} cartes par jour)"
    regulier = progressions["regulier"]
    for niveau in sorted({1, 5, 10, 15, 20, 25, 30, 35, 40, 45, MAX}):
        print(f"  niveau {niveau:>2} : " + " / ".join(
            f"{cartes_par_jour(p, niveau):>2}" for p in PROG["simulation"]["profils"].values()
        ) + f" cartes · jour {regulier.get(niveau, 1)}")


def test_reglages_d_xp_coherents():
    from musytaste.coherence import xp  # règle partagée avec l'écran d'administration

    assert xp(REGLAGES) == []


# --- Contour d'XP du profil (écran Compte) ---


@pytest.mark.parametrize("dans_niveau, attendu", [(0, 0), (25, math.pi / 2), (50, math.pi), (100, 2 * math.pi)])
def test_angle_du_contour_proportionnel_a_l_xp_du_niveau(dans_niveau, attendu):
    """0 % = 0, 25 % = π/2, 50 % = π, 100 % = 2π (cercle complet)."""
    etat = progression.EtatNiveau(niveau=3, xp_totale=1000 + dans_niveau, xp_dans_niveau=dans_niveau,
                                  xp_du_niveau=100, est_max=False)
    assert progression.angle_xp(etat) == pytest.approx(attendu)


def test_angle_du_contour_avec_les_vrais_niveaux():
    debut, suivant = progression.xp_pour_niveau(4, REGLAGES), progression.xp_pour_niveau(5, REGLAGES)
    assert progression.angle_xp(progression.etat_niveau(debut, REGLAGES)) == 0  # début du niveau : vide
    milieu = progression.etat_niveau((debut + suivant) // 2, REGLAGES)
    assert progression.angle_xp(milieu) == pytest.approx(2 * math.pi * milieu.part)
    assert math.pi * 0.95 < progression.angle_xp(milieu) < math.pi * 1.05


def test_angle_du_contour_au_niveau_maximum():
    maximum = progression.niveau_max(REGLAGES)
    for xp in (progression.xp_pour_niveau(maximum, REGLAGES), 10**9):  # l'XP continue de s'accumuler
        etat = progression.etat_niveau(xp, REGLAGES)
        assert etat.est_max and progression.angle_xp(etat) == pytest.approx(2 * math.pi)
