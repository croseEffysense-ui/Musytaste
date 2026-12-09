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
    assert creation.startswith("Par **un ancien joueur**")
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


def test_badge_de_maitrise():
    from interface import badge_maitrise
    from musytaste.maitrise import Maitrise

    assert "Argent" in badge_maitrise(Maitrise(5, "argent", 20, "or"))
    assert "⏳ 3 pts" in badge_maitrise(Maitrise(3, None, None, None, en_attente=3))
    assert badge_maitrise(Maitrise(0, None, None, None)) == ""
    assert badge_maitrise(None) == ""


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


def test_badge_compact_emoji_puis_nom_masquable():
    from interface import badge_maitrise
    from musytaste.maitrise import Maitrise

    badge = badge_maitrise(Maitrise(60, "or", 150, "platine"))
    assert badge.index("🥇") < badge.index('class="mt-palier-nom"') < badge.rindex("Or")


def test_carte_de_collection_hierarchie_des_informations():
    from interface import STYLE, carte_html
    from musytaste.catalogue import Carte

    carte = Carte("morceau:x", "Titre", "morceau", "Morceau", "rare", "Artiste", "Album")
    code = carte_html(carte, exemplaires=2)
    assert 'mt-lien-album' in code and 'mt-lien-artiste' in code and "mt-exemplaires" in code
    # Sur une carte étroite, l'album, la rareté écrite et le nom du palier passent dans la fiche.
    assert ".mt-collection .mt-lien-album, .mt-collection .mt-rarete, .mt-collection .mt-palier-nom { display: none; }" in STYLE
    assert "repeat(4, minmax(0, 1fr))" in STYLE and "repeat(8, minmax(0, 1fr))" in STYLE


# --- Vinyles ---


def test_nombre_court_du_bandeau():
    from interface import nombre, nombre_court

    assert nombre_court(0) == "0"
    assert nombre_court(9999) == nombre(9999)
    assert nombre_court(12_345) == "12,3 k"
    assert nombre_court(20_000) == "20 k"
    assert nombre_court(1_250_000) == "1,2 M"  # arrondi d'affichage


def test_bandeau_affiche_le_solde_avec_l_icone():
    from interface import ICONE_VINYLE, STYLE, bandeau_html, nombre
    from musytaste.progression import etat_niveau

    code = bandeau_html(etat_niveau(300, REGLAGES), vinyles=12_345, gagne=True)
    # st.html retire les <svg> : l'icône du bandeau est l'image de fond de .mt-vinyle, écrite dans le code.
    assert '<span class="mt-vinyle"' in code and "<svg" not in code and "12,3 k" in code
    assert "url(\"data:image/svg+xml," in STYLE and "ICONE_VINYLE_CSS" not in STYLE
    assert f'title="{nombre(12_345)} Vinyles"' in code and "mt-gagne" in code
    assert "mt-solde" not in bandeau_html(etat_niveau(300, REGLAGES))  # sans solde, rien n'est affiché
    assert "<img" not in ICONE_VINYLE and "http" not in ICONE_VINYLE.replace("http://www.w3.org", "")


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
