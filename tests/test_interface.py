import re
from datetime import datetime, timezone

from interface import date_lisible, echapper_markdown, provenance
from musytaste.catalogue import Entite
from musytaste.reglages import charger

REGLAGES = charger()

PARIS = "Europe/Paris"
NOMS = {"j-alice": "Alice", "j-bob": "Bob"}


def morceau(**traces) -> Entite:
    return Entite("morceau", "sim:track:1", "Néon Mirage", "commune", **traces)


def test_date_a_l_heure_de_paris():
    # 13 h 05 UTC le 8 décembre = 14 h 05 à Paris (UTC+1 en hiver).
    assert date_lisible(datetime(2026, 12, 8, 13, 5, tzinfo=timezone.utc), PARIS) == "8 déc. 2026 à 14 h 05"


def test_provenance_avec_createur_et_premier_tirage():
    entite = morceau(
        cree_par="j-alice", cree_le=datetime(2026, 12, 8, 13, 5, tzinfo=timezone.utc),
        premier_tirage_par="j-bob", premier_tirage_le=datetime(2026, 12, 9, 8, 0, tzinfo=timezone.utc),
    )
    creation, tirage = provenance(entite, "j-bob", NOMS.get, PARIS)
    assert creation == "Par **Alice**, le 8 déc. 2026 à 14 h 05."
    assert tirage == "Par **vous**, le 9 déc. 2026 à 9 h 00."


def test_provenance_jamais_tiree_et_createur_supprime():
    creation, tirage = provenance(morceau(cree_le=datetime(2026, 12, 8, tzinfo=timezone.utc)), None, NOMS.get, PARIS)
    assert creation.startswith("Par **joueur supprimé**")
    assert tirage == "Personne ne l'a encore tirée dans un booster."


def test_provenance_joueur_sans_nom():
    entite = morceau(cree_par="j-inconnu", cree_le=datetime(2026, 12, 8, tzinfo=timezone.utc))
    assert provenance(entite, None, NOMS.get, PARIS)[0].startswith("Par **un joueur sans nom**")


def test_nom_de_joueur_lu_comme_du_texte():
    assert echapper_markdown("*Star*_[x](y)") == r"\*Star\*\_\[x\]\(y\)"
    entite = morceau(cree_par="j-x", cree_le=datetime(2026, 12, 8, tzinfo=timezone.utc))
    assert "**\\*Star\\***" in provenance(entite, None, {"j-x": "*Star*"}.get, PARIS)[0]


def test_comment_gagner_reprend_les_reglages():
    from interface import comment_gagner

    conf = REGLAGES["maitrise"]
    assert f"{conf['morceau_part_ecoutee_min_pct']} %" in comment_gagner("morceau", REGLAGES)
    assert "featurings" in comment_gagner("artiste", REGLAGES)
    assert "Or" in comment_gagner("album", REGLAGES)


def test_aide_des_paliers_reprend_les_reglages():
    from interface import LIBELLES, PALIERS, PLURIELS, aide_paliers
    from musytaste.catalogue import CATEGORIES_DYNAMIQUES
    from musytaste.maitrise import seuils

    conf = REGLAGES["maitrise"]
    aide = aide_paliers(REGLAGES)
    tableau = [ligne for ligne in aide.splitlines() if ligne.startswith("| ") and "---" not in ligne]
    assert tableau[0] == "| Points | " + " | ".join(PLURIELS[c] for c in CATEGORIES_DYNAMIQUES) + " |"
    assert [ligne.split(" | ")[0][2:] for ligne in tableau[1:]] == [PALIERS[p] for p in conf["paliers"]]
    base = REGLAGES["raretes"]["ordre"][0]
    for ligne, palier in zip(tableau[1:], conf["paliers"]):
        cases = ligne.strip("| ").split(" | ")[1:]
        assert cases == [str(seuils(c, base, REGLAGES)[conf["paliers"].index(palier)]) for c in CATEGORIES_DYNAMIQUES]
    for palier, xp in REGLAGES["progression"]["xp"]["palier_maitrise"].items():
        assert f"{PALIERS[palier]} +{xp} XP" in aide
    for rarete in REGLAGES["raretes"]["ordre"][1:]:
        assert f"{LIBELLES[rarete]} × {conf['multiplicateur_rarete'][rarete]:g}".replace(".", ",") in aide
    assert f"{conf['morceau_part_ecoutee_min_pct']} %" in aide
    assert PALIERS[conf["pre_maitrise_plafond"]] in aide


def contraste(couleur: str, fond: str) -> float:
    def luminance(hexa: str) -> float:
        canaux = [int(hexa[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        canaux = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in canaux]
        return 0.2126 * canaux[0] + 0.7152 * canaux[1] + 0.0722 * canaux[2]

    claire, sombre = sorted((luminance(couleur), luminance(fond)), reverse=True)
    return (claire + 0.05) / (sombre + 0.05)


def test_une_couleur_lisible_par_rarete_en_theme_clair_et_sombre():
    from interface import COULEURS, LIBELLES

    ordre = REGLAGES["raretes"]["ordre"]
    assert set(COULEURS) == set(LIBELLES) == set(ordre)
    assert len(set(COULEURS.values())) == len(ordre)
    for rarete, couleur in COULEURS.items():
        assert contraste(couleur, "#ffffff") >= 3, rarete  # thème clair
        assert contraste(couleur, "#0e1117") >= 3, rarete  # thème sombre de Streamlit


def test_legende_des_raretes_dans_l_ordre():
    from interface import COULEURS, LIBELLES, legende_raretes

    ordre = REGLAGES["raretes"]["ordre"]
    legende = legende_raretes(ordre)
    positions = [legende.index(LIBELLES[r]) for r in ordre]
    assert positions == sorted(positions)
    assert all(COULEURS[r] in legende for r in ordre)


# --- Couleurs des paliers de maîtrise ---


def melange(dessus: str, dessous: str, alpha: float) -> str:
    """Couleur `dessus` posée avec l'opacité `alpha` sur `dessous` (« #rrggbb »)."""
    a, b = ([int(c[i:i + 2], 16) for i in (1, 3, 5)] for c in (dessus, dessous))
    return "#" + "".join(f"{round(x * alpha + y * (1 - alpha)):02x}" for x, y in zip(a, b))


def couleurs_du_palier(palier: str, theme: str) -> list[str]:
    from interface import couleur_palier, couleurs_holo

    return couleurs_holo(theme) if palier == "holo" else [couleur_palier(palier, theme)]


THEMES = ("clair", "sombre")


def test_une_couleur_par_palier_dans_une_palette_a_part():
    from interface import PALETTE_PALIERS, STYLE, ecart_oklab

    paliers = REGLAGES["maitrise"]["paliers"]
    assert set(PALETTE_PALIERS) | {"holo"} == set(paliers)
    for palier in paliers:
        assert f".mt-p-{palier} {{" in STYLE, palier
    for theme in THEMES:
        uniques = [couleurs_du_palier(p, theme)[0] for p in paliers[:-1]]  # Holo : un dégradé
        for i, c1 in enumerate(uniques):
            for c2 in uniques[i + 1:]:
                assert ecart_oklab(c1, c2) >= 0.08, (theme, c1, c2)  # deux paliers se distinguent


def test_nom_lisible_en_theme_clair_et_sombre():
    from interface import COULEURS, FOND_DU_THEME, PALETTE_PALIERS

    for theme in THEMES:
        for rarete, couleur in COULEURS.items():
            fond_carte = melange(couleur, FOND_DU_THEME[theme], 0x1a / 255)  # fond teinté par la rareté
            for palier in [*PALETTE_PALIERS, "holo"]:
                for c in couleurs_du_palier(palier, theme):
                    assert contraste(c, fond_carte) >= 4.5, (theme, rarete, palier, c)


def test_couleurs_des_paliers_distinctes_de_celles_des_raretes():
    from interface import COULEURS, PALETTE_PALIERS, ecart_oklab

    for theme in THEMES:
        for palier in [*PALETTE_PALIERS, "holo"]:
            for c in couleurs_du_palier(palier, theme):
                for rarete, couleur in COULEURS.items():
                    assert ecart_oklab(c, couleur) >= 0.1, (theme, palier, rarete)


def test_couleur_adaptee_au_theme_par_la_couleur_du_texte():
    from interface import TEXTE_DU_THEME, STYLE, couleur_palier, luminosite_oklch

    # Sombre sur fond clair, claire sur fond sombre : le CSS déduit la luminosité de currentColor.
    assert luminosite_oklch(couleur_palier("or", "clair")) < 0.5 < luminosite_oklch(couleur_palier("or", "sombre"))
    assert "oklch(from currentColor calc(" in STYLE
    assert luminosite_oklch(TEXTE_DU_THEME["clair"]) < luminosite_oklch(TEXTE_DU_THEME["sombre"])


def test_jauge_lisible_quelle_que_soit_la_largeur_remplie():
    from interface import COULEURS, FOND_DU_THEME, OPACITE_JAUGE, PISTE_JAUGE

    for theme in THEMES:
        for rarete, couleur in COULEURS.items():
            fond_carte = melange(couleur, FOND_DU_THEME[theme], 0x1a / 255)
            piste = melange(PISTE_JAUGE[:7], fond_carte, int(PISTE_JAUGE[7:], 16) / 255)
            # La jauge vise toujours un palier après Vierge (Vierge est donné à l'obtention).
            for palier in REGLAGES["maitrise"]["paliers"][1:]:
                for c in couleurs_du_palier(palier, theme):
                    rempli = melange(c, piste, OPACITE_JAUGE)
                    assert contraste(c, piste) >= 4.5, (theme, rarete, palier, "partie vide")
                    assert contraste(c, rempli) >= 4.5, (theme, rarete, palier, "partie remplie")


def test_holo_irise_et_discret():
    from interface import STYLE

    assert ".mt-p-holo {" in STYLE and "background-clip: text" in STYLE
    assert "@media (prefers-reduced-motion: reduce) { .mt-p-holo { animation: none; } }" in STYLE


def test_plus_de_medaille_sur_les_cartes():
    import interface
    from interface import carte_html
    from musytaste.catalogue import Carte
    from musytaste.maitrise import Maitrise

    carte = Carte("morceau:x", "Titre", "morceau", "Morceau", "rare", "Artiste", "Album")
    code = carte_html(carte, maitrise=Maitrise(60, "or", 150, "platine"), progression=0.4, reglages=REGLAGES)
    assert not hasattr(interface, "badge_maitrise")
    assert "🥇" not in code and "mt-maitrise" not in code and "mt-palier-nom" not in code
    assert 'class="mt-nom mt-p-or"' in code


def test_legende_des_paliers_dans_l_ordre():
    from interface import legende_paliers

    paliers = REGLAGES["maitrise"]["paliers"]
    legende = legende_paliers(paliers)
    positions = [legende.index(f'class="mt-p-{p}"') for p in paliers]
    assert positions == sorted(positions)
    assert "Vierge" in legende and "Holo" in legende


def test_vierge_gris_blanc():
    from interface import GRIS_BLANC, PALETTE_PALIERS, couleur_palier, luminosite_oklch

    assert PALETTE_PALIERS[GRIS_BLANC][0] == 0  # aucune teinte : gris
    assert luminosite_oklch(couleur_palier(GRIS_BLANC, "sombre")) >= 0.8  # presque blanc en thème sombre


def test_carte_de_collection_hierarchie_des_informations():
    from interface import STYLE, carte_html
    from musytaste.catalogue import Carte

    carte = Carte("morceau:x", "Titre", "morceau", "Morceau", "rare", "Artiste", "Album")
    code = carte_html(carte, exemplaires=2)
    assert 'mt-lien-album' in code and 'mt-lien-artiste' in code and "mt-exemplaires" in code
    # Sur une carte étroite, l'album et la rareté écrite passent dans la fiche.
    assert ".mt-collection .mt-lien-album, .mt-collection .mt-rarete { display: none; }" in STYLE
    assert "repeat(4, minmax(0, 1fr))" in STYLE and "repeat(8, minmax(0, 1fr))" in STYLE


def test_cartes_du_booster_tenues_dans_leur_case():
    """Ouverture d'un booster : la case d'une carte (grille de retournement) ne s'élargit pas jusqu'au texte
    le plus long qui ne passe pas à la ligne (album, artiste, phare, nom d'un doublon). Sans colonne
    `minmax(0, 1fr)`, une carte à l'album très long débordait de sa case et chevauchait ses voisines."""
    import re

    from composant_booster import CSS

    regle = re.search(r"\.mb-carte \{([^}]*)\}", CSS).group(1)
    assert "display: grid" in regle and "grid-template-columns: minmax(0, 1fr)" in regle


def test_gommettes_new_et_premier_tirage():
    from interface import STYLE, carte_html
    from musytaste.catalogue import Carte

    carte = Carte("morceau:x", "Titre", "morceau", "Morceau", "rare", "Artiste", "Album")
    assert "mt-gommette" not in carte_html(carte)
    nouvelle = carte_html(carte, nouvelle=True)
    assert 'mt-gommette-new' in nouvelle and ">New<" in nouvelle and "mt-gommette-premier" not in nouvelle
    premiere = carte_html(carte, premier=True)
    assert "mt-gommette-premier" in premiere and "1er tirage du jeu" in premiere and "mt-gommette-new" not in premiere
    assert "🆕" not in premiere  # l'ancienne mention écrite sous la carte est remplacée par la gommette
    # De travers, dans un coin, à l'intérieur de la carte.
    assert ".mt-carte { position: relative; }" in STYLE
    assert "right: 3px; transform: rotate(" in STYLE and "left: 3px; transform: rotate(" in STYLE


# --- Vinyles ---


def test_nombre_court_du_bandeau():
    from interface import nombre, nombre_court

    assert nombre_court(0) == "0"
    assert nombre_court(9999) == nombre(9999)
    assert nombre_court(12_345) == "12,3 k"
    assert nombre_court(20_000) == "20 k"
    assert nombre_court(1_250_000) == "1,2 M"  # arrondi d'affichage


def test_donnees_du_bandeau():
    from interface import donnees_bandeau, nombre
    from musytaste.progression import seuils_des_niveaux

    d = donnees_bandeau("j1", "Patrick", 300, 12_345, 1_234, REGLAGES)
    assert (d["pseudo"], d["niveau"], d["gain"]) == ("Patrick", 5, None)
    assert d["vinyles_texte"] == "12,3 k" and d["cartes_texte"] == nombre(1_234)  # cartes différentes
    assert d["seuils"] == seuils_des_niveaux(REGLAGES)  # le navigateur calcule les montées de niveau avec
    assert donnees_bandeau("j1", None, 0, 0, 0, REGLAGES)["pseudo"] == "Mon compte"
    assert donnees_bandeau(None, None, 0, 0, 0, REGLAGES)["invite"]


def test_gain_d_xp_a_animer_quelle_que_soit_la_source():
    from interface import donnees_bandeau

    gain = donnees_bandeau("j1", "P", 350, 0, 0, REGLAGES, xp_avant=300)["gain"]
    assert (gain["depuis"], gain["montant"]) == (300, 50)
    autre = donnees_bandeau("j1", "P", 350, 0, 0, REGLAGES, xp_avant=300)["gain"]
    assert autre["id"] != gain["id"]  # chaque gain n'est joué qu'une fois par le navigateur
    assert donnees_bandeau("j1", "P", 300, 0, 0, REGLAGES, xp_avant=300)["gain"] is None
    assert donnees_bandeau("j1", "P", 200, 0, 0, REGLAGES, xp_avant=300)["gain"] is None  # baisse : pas de « + »


def test_bandeau_dessine_dans_le_code():
    """Icônes, onde et note : SVG écrits dans le code, aucune image du web ; animations coupées si le
    système demande de réduire les animations ; durées dans une seule constante d'interface."""
    import composant_bandeau as b

    for code in (b.ICONE_PERSONNE, b.ICONE_CARTES, b.ICONE_NOTE, b.ONDE_VIDE, b.ONDE_PLEINE, b.CSS, b.JS):
        assert "<img" not in code and "https://" not in code
        assert "http://" not in code.replace("http://www.w3.org", "").replace("http%3A%2F%2Fwww.w3.org", "")
    assert "@media (prefers-reduced-motion: reduce)" in b.CSS
    assert set(b.DUREES_ANIMATION_MS) == {"remplissage", "pause_niveau", "gain", "calme", "periode_onde"}
    assert "LONGUEUR_ONDE" not in b.CSS and "ONDE_VIDE" not in b.CSS  # gabarits remplacés


def test_carte_des_vinyles_detaille_doublons_et_bonus():
    from interface import carte_vinyles_html
    from musytaste.catalogue import Carte
    from musytaste.vinyles import MouvementVinyles

    carte = Carte("sim:a", "Daft <Punk>", "artiste", "Artiste", "rare")
    code = carte_vinyles_html([
        MouvementVinyles("doublon", "b:1:doublon:0", 50, 1, carte.id),
        MouvementVinyles("bonus_booster", "b:1:bonus", 25, 1),
    ], [carte])
    assert "+75" in code and "Doublons" in code and "Bonus" in code
    assert "Daft &lt;Punk&gt;" in code and "Doublon de Daft &lt;Punk&gt; (Rare) : +50 Vinyles" in code
    assert "mt-carte mt-carte-vinyles" in code


def test_carte_des_vinyles_sans_gain():
    from interface import carte_vinyles_html

    code = carte_vinyles_html([], [])
    assert "Pas de doublon ni de bonus" in code


def test_toutes_les_lignes_d_une_grille_ont_la_meme_hauteur():
    """Booster et collection : une ligne avec une carte plus remplie (phares, carte des Vinyles) ne doit pas
    être plus haute que les autres ; toutes prennent la hauteur de la plus haute."""
    from interface import STYLE

    regle = re.search(r"\.mt-grille \{([^}]*)\}", STYLE).group(1)
    assert "grid-auto-rows: 1fr" in regle


# --- Écran Compte : profil et statistiques ---


def profil(xp: int, animer: bool = False, pseudo: str = "Camille") -> str:
    from interface import profil_html
    from musytaste.progression import etat_niveau

    return profil_html(pseudo, etat_niveau(xp, REGLAGES), animer)


def arc(html_profil: str) -> str | None:
    """Le cercle de l'arc d'XP, s'il est tracé."""
    trouve = re.search(r'<circle class="mt-arc"[^>]*/>', html_profil)
    return trouve.group(0) if trouve else None


def test_profil_contour_proportionnel_a_l_xp():
    from musytaste.progression import etat_niveau, xp_pour_niveau

    debut, suivant = xp_pour_niveau(4, REGLAGES), xp_pour_niveau(5, REGLAGES)
    assert arc(profil(debut)) is None  # 0 % : aucun arc (un bout arrondi dessinerait un point)
    quart = debut + (suivant - debut) // 4
    trace = arc(profil(quart))
    part = 100 * etat_niveau(quart, REGLAGES).part
    assert f'stroke-dasharray="{part:.2f} 100"' in trace and 'pathLength="100"' in trace
    assert 'transform="rotate(-90 60 60)"' in trace  # départ à midi


def test_profil_badge_du_niveau_et_pseudo_echappe():
    from musytaste.progression import xp_pour_niveau

    texte = profil(xp_pour_niveau(12, REGLAGES), pseudo="<b>Cam</b>")
    assert re.search(r"<text[^>]*>12</text>", texte)
    assert "&lt;b&gt;Cam&lt;/b&gt;" in texte and "<b>Cam</b>" not in texte
    assert "vers le niveau 13" in texte
    assert "<img" not in texte and "http" not in texte.replace("http://www.w3.org", "")  # rien du web


def test_profil_au_niveau_maximum():
    trace = profil(10**9)
    assert 'stroke-dasharray="100.00 100"' in arc(trace)
    assert 'url(#mt-anneau-holo)' in arc(trace) and "<linearGradient" in trace  # contour irisé
    assert "Niveau maximum" in trace
    assert re.search(rf"<text[^>]*>{REGLAGES['progression']['niveau_max']}</text>", trace)


def test_profil_animation_a_l_arrivee_seulement_et_reduite_sur_demande():
    from interface import STYLE

    assert "mt-profil-anime" in profil(500, animer=True)
    assert "mt-profil-anime" not in profil(500)
    assert re.search(r"prefers-reduced-motion: reduce\) \{ \.mt-profil-anime \.mt-arc \{ animation: none", STYLE)


def stats_fictives():
    from musytaste.catalogue import Carte
    from musytaste.statistiques import statistiques_collection

    catalogue = [Carte("artiste:a", "A", "artiste", "Artiste", "rare"), Carte("album:b", "B", "album", "Album", "commune")]
    return statistiques_collection(catalogue, {"artiste:a": 3}, {}, {"artiste:a"}, set(), REGLAGES)


def test_tableau_rarete_type_couleurs_et_completion():
    from interface import COULEURS, tableau_rarete_type_html

    tableau = tableau_rarete_type_html(stats_fictives(), REGLAGES)
    assert tableau.count("<tr>") == 1 + len(REGLAGES["raretes"]["ordre"]) + 1  # en-tête, raretés, total
    assert f'style="color:{COULEURS["rare"]}">Rare' in tableau  # même couleur que dans la collection
    assert "1/1<small>100 %</small>" in tableau  # rareté Rare complète
    assert "1/2<small>50 %</small>" in tableau  # total général
    assert "0/0<small>—</small>" in tableau  # rien à compléter : pas de pourcentage


def test_chiffres_cles_et_paliers():
    from interface import chiffres_cles_html, paliers_html

    chiffres = chiffres_cles_html(stats_fictives())
    assert "cartes possédées · 50 % du catalogue public" in chiffres
    assert "2 copies en stock" in chiffres
    paliers = paliers_html(stats_fictives().par_palier)
    assert '<span class="mt-p-vierge"><strong>Vierge</strong><b>1</b></span>' in paliers
    assert paliers.count("<span") == len(REGLAGES["maitrise"]["paliers"])


def test_statistiques_avec_catalogue_vide():
    from interface import chiffres_cles_html, tableau_rarete_type_html
    from musytaste.statistiques import statistiques_collection

    vide = statistiques_collection([], {}, {}, set(), set(), REGLAGES)
    assert "— du catalogue public" in chiffres_cles_html(vide)
    assert "%" not in tableau_rarete_type_html(vide, REGLAGES)
