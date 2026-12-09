"""Affichage des cartes en HTML : grille à 3 colonnes (booster), grille de collection à 4 ou 8 colonnes
et icônes provisoires.

Sans dépendance à Streamlit : `app.py` injecte STYLE une fois, puis affiche le HTML de `grille_html`.
"""

import html
import uuid
from collections.abc import Callable
from datetime import datetime
from zoneinfo import ZoneInfo

from musytaste.catalogue import CATEGORIES_DYNAMIQUES, Carte, Entite
from musytaste.collection import MASQUE, CarteInconnue, progression_maitrise
from musytaste.maitrise import Maitrise, seuils
from musytaste.progression import etat_niveau, seuils_des_niveaux
from musytaste.vinyles import MouvementVinyles

# Une couleur par rareté (contour de la carte et icône). Contraste d'au moins 3:1 sur fond blanc
# comme sur le fond sombre de Streamlit (#0e1117) : lisible dans les deux thèmes.
COULEURS = {
    "commune": "#7d8590",
    "peu_commune": "#2a9152",
    "rare": "#3b7ddd",
    "epique": "#9b59d0",
    "legendaire": "#b7860b",
}
LIBELLES = {
    "commune": "Commune",
    "peu_commune": "Peu commune",
    "rare": "Rare",
    "epique": "Épique",
    "legendaire": "Légendaire",
}
PLURIELS = {"artiste": "Artistes", "album": "Albums", "morceau": "Morceaux"}
PALIERS = {
    "bronze": "🥉 Bronze",
    "argent": "🥈 Argent",
    "or": "🥇 Or",
    "platine": "💠 Platine",
    "holo": "🌈 Holo",
}

# Icônes dessinées à la main (viewBox 24×24), en attendant les illustrations des cartes.
# `currentColor` : l'icône prend la couleur du texte qui l'entoure (la rareté, sur la carte).
FORMES = {
    # Silhouette : tête et épaules.
    "artiste": '<circle cx="12" cy="7.5" r="4.5"/><path d="M3.5 22c0-5 3.8-8 8.5-8s8.5 3 8.5 8z"/>',
    # Vinyle : disque, sillon et étiquette centrale.
    "album": (
        '<circle cx="12" cy="12" r="9.5" fill="none" stroke="currentColor" stroke-width="2.2"/>'
        '<circle cx="12" cy="12" r="5.5" fill="none" stroke="currentColor" stroke-width="1" opacity=".6"/>'
        '<circle cx="12" cy="12" r="2.2"/>'
    ),
    # Deux croches reliées : barre oblique, deux hampes, deux têtes de note.
    "morceau": (
        '<path d="M8 5.5 20 3v3L8 8.5z"/><rect x="8" y="6" width="1.8" height="12"/>'
        '<rect x="18.2" y="4" width="1.8" height="12"/>'
        '<ellipse cx="6.6" cy="18" rx="3.2" ry="2.5"/><ellipse cx="16.8" cy="16" rx="3.2" ry="2.5"/>'
    ),
}
# Vinyle, la monnaie : disque noir plein, sillons et étiquette dorée (distinct de l'icône « album », tracée au trait).
# Liseré gris : le disque reste visible sur le fond sombre de Streamlit.
ICONE_VINYLE = (
    '<svg class="mt-vinyle" viewBox="0 0 24 24" aria-hidden="true">'
    '<circle cx="12" cy="12" r="11" fill="#1d1d1f" stroke="#8a8f98" stroke-width="1"/>'
    '<circle cx="12" cy="12" r="8.2" fill="none" stroke="#fff" stroke-opacity=".22" stroke-width=".8"/>'
    '<circle cx="12" cy="12" r="6.2" fill="none" stroke="#fff" stroke-opacity=".18" stroke-width=".8"/>'
    '<circle cx="12" cy="12" r="3.8" fill="#d4a017"/><circle cx="12" cy="12" r="1" fill="#1d1d1f"/></svg>'
)
COULEUR_VINYLES = "#d4a017"

# Catégories pas encore dans le catalogue dynamique (genre, label…) : une carte vierge.
FORME_PAR_DEFAUT = '<rect x="5" y="2.5" width="14" height="19" rx="2.5" fill="none" stroke="currentColor" stroke-width="2"/>'

STYLE = """<style>
/* 3 colonnes à toutes les largeurs : minmax(0, 1fr) empêche un nom long d'élargir sa colonne. */
.mt-grille { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; margin-bottom: 1rem; }
/* Colonne flexible : la rareté reste collée en bas, toutes les cartes d'une ligne ont la même hauteur. */
.mt-carte { display: flex; flex-direction: column; align-items: center; gap: 2px; min-width: 0;
  border: 3px solid; border-radius: 12px; padding: 8px 5px; text-align: center; line-height: 1.2; }
/* Cartes liées (fenêtre de détail) : 5 colonnes au plus, et pas plus étroites que 84 px,
   donc moins de colonnes sur un écran étroit. Écart fixe pour que le calcul des 5 colonnes reste juste. */
.mt-grille.mt-liees { gap: 8px; grid-template-columns: repeat(auto-fill, minmax(max(84px, calc((100% - 32px) / 5)), 1fr)); }
.mt-liees .mt-nom { font-size: 0.75rem; }
/* Une carte seule, centrée (fenêtre de détail). */
.mt-seule { grid-template-columns: minmax(0, 170px); justify-content: center; }
.mt-absente { filter: grayscale(1); opacity: 0.45; }
/* Carte inconnue : noms en « ??? » estompés ; la rareté garde sa couleur (contour, icône, jauge). */
.mt-inconnue .mt-nom, .mt-inconnue .mt-lien { opacity: 0.55; letter-spacing: 0.1em; }
.mt-inconnue .mt-icone { opacity: 0.8; }
.mt-jauge { width: 80%; height: 4px; margin-top: 4px; border-radius: 2px; background: #8884; overflow: hidden; }
.mt-jauge i { display: block; height: 100%; }
.mt-icone { width: 30px; height: 30px; fill: currentColor; flex-shrink: 0; }
/* Nom : 2 lignes au plus, puis « … » ; un mot sans espace est coupé plutôt que de déborder. */
.mt-nom { font-weight: 600; font-size: 0.8rem; margin-top: 4px; max-width: 100%; overflow-wrap: anywhere;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
/* Album et artiste liés : 1 ligne, puis « … ». */
.mt-lien { font-size: 0.68rem; opacity: 0.8; max-width: 100%; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.mt-lien svg { width: 0.95em; height: 0.95em; fill: currentColor; vertical-align: -0.12em; margin-right: 2px; }
.mt-rarete { margin-top: auto; padding-top: 4px; font-size: 0.6rem; font-weight: 700; text-transform: uppercase; }
.mt-badge { font-size: 0.65rem; font-weight: 600; }
/* Légende des raretés (écran collection). */
.mt-legende { display: flex; flex-wrap: wrap; gap: 4px 12px; font-size: 0.75rem; margin-bottom: 0.5rem; }
.mt-legende span { white-space: nowrap; }
.mt-legende b { display: inline-block; width: 0.7em; height: 0.7em; border-radius: 50%; margin-right: 4px; }
/* Collection : 4 colonnes, 8 quand la place le permet. La largeur est celle de la zone de la grille
   (requête de conteneur), pas celle de l'écran : le résultat reste juste quelle que soit la mise en page. */
.mt-zone { container-type: inline-size; }
.mt-grille.mt-collection { grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 6px; }
.mt-collection .mt-carte { position: relative; padding: 18px 4px 6px; border-width: 2px; }
/* Pastilles dans les coins : palier de maîtrise à gauche, exemplaires à droite. */
.mt-collection .mt-maitrise { position: absolute; top: 2px; left: 4px; }
.mt-collection .mt-exemplaires { position: absolute; top: 2px; right: 4px; }
.mt-collection .mt-cadenas { position: absolute; top: 2px; right: 4px; }
/* Carte étroite : on garde icône, nom et artiste ; album, rareté écrite et nom du palier passent
   dans la fiche au toucher. */
@container (max-width: 719px) {
  .mt-collection .mt-icone { width: 26px; height: 26px; }
  .mt-collection .mt-nom { font-size: 0.68rem; }
  .mt-collection .mt-lien { font-size: 0.6rem; }
  .mt-collection .mt-lien-album, .mt-collection .mt-rarete, .mt-collection .mt-palier-nom { display: none; }
  .mt-collection .mt-badge { font-size: 0.6rem; }
  .mt-collection .mt-jauge { margin-top: auto; }  /* rareté écrite masquée : la jauge reste en bas */
}
@container (min-width: 720px) {
  .mt-grille.mt-collection { grid-template-columns: repeat(8, minmax(0, 1fr)); gap: 10px; }
}
.mt-vinyle { width: 1.15em; height: 1.15em; flex-shrink: 0; }
/* Carte des Vinyles du booster : total, puis une ligne par origine (nom tronqué, montant à droite). */
.mt-carte-vinyles .mt-vinyle { width: 30px; height: 30px; }
.mt-vinyles-total { font-weight: 800; font-size: 1.1rem; margin-top: 4px; }
.mt-vinyles-lignes { width: 100%; margin-top: 4px; display: flex; flex-direction: column; gap: 1px; }
.mt-vinyles-titre { font-size: 0.6rem; font-weight: 700; text-transform: uppercase; opacity: 0.7; margin-top: 3px; }
.mt-vinyles-ligne { display: flex; gap: 4px; font-size: 0.68rem; text-align: left; }
.mt-vinyles-ligne span { flex: 1; min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.mt-vinyles-ligne b { flex-shrink: 0; font-variant-numeric: tabular-nums; }
/* Composants invisibles qui lisent et écrivent les cookies : aucune place à l'écran. */
[class*="st-key-cookie_lecture"], [class*="st-key-cookie_ecriture"] { display: none; }
/* Carte annotée de la fenêtre explicative : numéros posés sur chaque élément, légende en dessous. */
.mt-annotee .mt-carte { position: relative; padding-top: 22px; }
.mt-num { display: inline-flex; align-items: center; justify-content: center; width: 1.35em; height: 1.35em;
  border-radius: 50%; background: #d4a017; color: #1d1d1f; font-size: 0.65rem; font-weight: 800;
  line-height: 1; margin: 0 3px; vertical-align: middle; flex-shrink: 0; }
.mt-annotee .mt-num-coin { position: absolute; top: 3px; left: 3px; margin: 0; }
.mt-annotee .mt-badge-palier { position: absolute; top: 3px; right: 4px; font-size: 0.7rem; font-weight: 600; }
.mt-legende-annotee { list-style: none; padding: 0; margin: 0.5rem 0 0; font-size: 0.85rem; }
.mt-legende-annotee li { display: flex; gap: 6px; align-items: baseline; margin-bottom: 4px; }
/* Très petit téléphone (< 360 px) : boutons de navigation moins larges pour tenir sur une ligne.
   `.st-key-onglet` est la classe que Streamlit donne au widget de clé « onglet ». */
@media (max-width: 359px) {
  .st-key-onglet button { padding-left: 0.4rem; padding-right: 0.4rem; gap: 0.2rem; }
}
/* Écran plus large (ordinateur, tablette) : même grille, textes un peu plus grands. */
@media (min-width: 640px) {
  .mt-grille { gap: 12px; }
  .mt-carte { padding: 12px 8px; }
  .mt-icone { width: 40px; height: 40px; }
  .mt-nom { font-size: 0.95rem; }
  .mt-lien { font-size: 0.8rem; }
  .mt-rarete { font-size: 0.7rem; }
}
</style>"""


def icone_svg(categorie: str, classe: str = "mt-icone") -> str:
    forme = FORMES.get(categorie, FORME_PAR_DEFAUT)
    return f'<svg class="{classe}" viewBox="0 0 24 24" aria-hidden="true">{forme}</svg>'


def liens(carte: Carte) -> list[tuple[str, str]]:
    """(catégorie, nom) des éléments liés : album puis artiste pour un morceau, artiste pour un album."""
    return [(cat, nom) for cat, nom in (("album", carte.album), ("artiste", carte.sous_titre)) if nom]


def comment_gagner(categorie: str, reglages: dict) -> str:
    """Comment une carte gagne des points de maîtrise, avec les chiffres des réglages."""
    plafond = PALIERS[reglages["maitrise"]["pre_maitrise_plafond"]]
    avant = f"Les points gagnés avant d'avoir la carte sont gardés ({plafond} au maximum)."
    return f"{gain_de_points(categorie, reglages)} {avant}".strip()


def gain_de_points(categorie: str, reglages: dict) -> str:
    """Points de maîtrise gagnés par écoute pour cette catégorie de carte ; vide pour une autre catégorie."""
    conf = reglages["maitrise"]
    points = conf["points"]
    valide = reglages["anti_triche"]["ecoute_valide_secondes"]

    def pts(n: int) -> str:
        return f"{n} pt" if n == 1 else f"{n} pts"

    textes = {
        "artiste": f"{pts(points['artiste_par_ecoute'])} par écoute d'un de ses morceaux ({valide} s ou plus), "
        "featurings compris.",
        "morceau": f"{pts(points['morceau_par_ecoute'])} par écoute de plus de "
        f"{conf['morceau_part_ecoutee_min_pct']} % du morceau.",
        "album": f"{pts(points['album_par_morceau_distinct'])} par morceau différent de l'album écouté.",
    }
    return textes.get(categorie, "")


def aide_paliers(reglages: dict) -> str:
    """Section « Aides » de la collection, en Markdown : paliers de maîtrise, points à atteindre par type
    de carte, effet de la rareté, XP gagnée à chaque palier et façon de gagner des points. Tout est lu
    dans les réglages. Le tableau n'a que quatre colonnes courtes : il tient sur un téléphone."""
    conf = reglages["maitrise"]
    ordre = reglages["raretes"]["ordre"]
    base = ordre[0]  # seuils de la rareté la plus commune ; les autres sont multipliés
    xp = reglages["progression"]["xp"]["palier_maitrise"]
    paliers = " → ".join(PALIERS[p] for p in conf["paliers"])
    lignes = [
        "Chaque carte gagne des **points de maîtrise** quand vous écoutez sa musique, "
        f"et monte de palier : {paliers}. La jauge sous la carte montre la progression vers le palier suivant.",
        "",
        "| Points | " + " | ".join(PLURIELS[c] for c in CATEGORIES_DYNAMIQUES) + " |",
        "| --- |" + " --- |" * len(CATEGORIES_DYNAMIQUES),
    ]
    seuils_par_type = {c: seuils(c, base, reglages) for c in CATEGORIES_DYNAMIQUES}
    for rang, palier in enumerate(conf["paliers"]):
        cases = [str(seuils_par_type[c][rang]) for c in CATEGORIES_DYNAMIQUES]
        lignes.append(f"| {PALIERS[palier]} | " + " | ".join(cases) + " |")

    def facteur(m: float) -> str:
        return f"{m:g}".replace(".", ",")

    multiplicateurs = " · ".join(
        f"{LIBELLES[r]} × {facteur(conf['multiplicateur_rarete'][r])}" for r in ordre if r != base
    )
    lignes += [
        "",
        f"Points d'une carte **{LIBELLES[base]}** (0 : dès l'obtention). Plus une carte est rare, "
        f"plus il faut de points : {multiplicateurs}.",
        "",
        "Chaque palier atteint rapporte de l'XP : "
        + " · ".join(f"{PALIERS[p]} +{xp[p]} XP" for p in conf["paliers"] if p in xp) + ".",
        "",
        "**Gagner des points**",
        *(f"- {PLURIELS[c]} : {gain_de_points(c, reglages)}" for c in CATEGORIES_DYNAMIQUES),
        f"- Les points gagnés avant d'avoir la carte sont gardés ({PALIERS[conf['pre_maitrise_plafond']]} "
        "au maximum) : la carte démarre avec eux quand vous l'obtenez.",
    ]
    return "\n".join(lignes)


def badge_maitrise(maitrise: Maitrise | None) -> str:
    """Palier d'une carte obtenue, ou points de pré-maîtrise gardés pour une carte pas encore obtenue.

    L'emoji et le nom du palier sont séparés : la collection sur téléphone n'affiche que l'emoji.
    """
    if maitrise is None:
        return ""
    if maitrise.obtenue:
        emoji, nom = PALIERS[maitrise.palier].split(" ", 1)
        return (
            f'<div class="mt-badge mt-maitrise" title="{nom}">{emoji}'
            f'<span class="mt-palier-nom"> {nom}</span></div>'
        )
    if maitrise.en_attente:
        return f'<div class="mt-badge mt-maitrise">⏳ {maitrise.en_attente} pts</div>'
    return ""


def jauge_html(progression: float, couleur: str) -> str:
    """Barre de progression d'une carte, sans chiffre : le joueur voit qu'il avance, pas ses points.

    Par dixièmes, et jamais vide dès qu'il y a un point. Même rendu pour la maîtrise d'une carte
    possédée (vers le palier suivant) et pour la pré-maîtrise d'une carte inconnue (vers le plafond).
    """
    if progression <= 0:
        return ""
    dixiemes = max(1, round(progression * 10))
    return f'<div class="mt-jauge"><i style="width:{dixiemes * 10}%;background:{couleur}"></i></div>'


def carte_html(
    carte: Carte, possedee: bool = True, premier: bool = False, exemplaires: int = 1,
    maitrise: Maitrise | None = None, progression: float = 0.0,
) -> str:
    """Une carte ; grisée si le joueur ne la possède pas encore. `progression` ajoute la jauge de
    maîtrise sous la rareté, lue comme celle des cartes inconnues."""
    couleur = COULEURS[carte.rarete]
    lies = liens(carte)
    # Nom complet visible au survol (ordinateur) quand il est tronqué.
    complet = " · ".join([carte.nom, *(nom for _, nom in lies)])
    lignes = "".join(
        f'<div class="mt-lien mt-lien-{cat}">{icone_svg(cat, "")}{html.escape(nom)}</div>' for cat, nom in lies
    )
    badges = badge_maitrise(maitrise)
    if premier:
        badges += '<div class="mt-badge">🆕 1er tirage du jeu</div>'
    if exemplaires > 1:
        badges += f'<div class="mt-badge mt-exemplaires">× {exemplaires}</div>'
    # Pas de saut de ligne ni d'indentation : st.markdown lirait du Markdown au lieu du HTML.
    return (
        f'<div class="mt-carte{"" if possedee else " mt-absente"}" title="{html.escape(complet)}" '
        f'style="border-color:{couleur};background:{couleur}1a">'
        f'<span style="color:{couleur}">{icone_svg(carte.categorie)}</span>'
        f'<div class="mt-nom">{html.escape(carte.nom)}</div>{lignes}'
        f'<div class="mt-rarete" style="color:{couleur}">{LIBELLES[carte.rarete]}</div>'
        f'{jauge_html(progression, couleur)}{badges}</div>'
    )


def carte_inconnue_html(inconnue: CarteInconnue) -> str:
    """Carte inconnue, déjà masquée par `musytaste.collection` : contour et icône à la couleur de sa
    rareté, fond rayé, cadenas, et jauge de pré-maîtrise sans chiffre. Pas d'info-bulle."""
    carte = inconnue.carte
    couleur = COULEURS[carte.rarete]
    lignes = "".join(
        f'<div class="mt-lien mt-lien-{cat}">{icone_svg(cat, "")}{html.escape(nom)}</div>' for cat, nom in liens(carte)
    )
    jauge = jauge_html(inconnue.progression, couleur)
    rayures = f"repeating-linear-gradient(135deg,{couleur}2e 0 6px,{couleur}0d 6px 12px)"
    return (
        f'<div class="mt-carte mt-inconnue" style="border-color:{couleur};background:{rayures}">'
        f'<span style="color:{couleur}">{icone_svg(carte.categorie)}</span>'
        f'<div class="mt-nom">{html.escape(carte.nom)}</div>{lignes}'
        f'<div class="mt-rarete" style="color:{couleur}">{LIBELLES[carte.rarete]}</div>{jauge}'
        '<div class="mt-badge mt-cadenas">🔒</div></div>'
    )


def _num(n: int, classe: str = "") -> str:
    return f'<span class="mt-num {classe}">{n}</span>'


def carte_annotee_html(carte: Carte, maitrise: Maitrise, progression: float, reglages: dict) -> str:
    """Fenêtre explicative du parcours d'arrivée : une carte fictive entièrement remplie, chaque élément
    marqué d'un numéro, et la légende de chaque numéro. Les chiffres (paliers, plafond) viennent des réglages."""
    couleur = COULEURS[carte.rarete]
    emoji, nom_palier = PALIERS[maitrise.palier].split(" ", 1)
    liens_cartes = dict(liens(carte))
    carte_html_annotee = (
        f'<div class="mt-grille mt-seule mt-annotee"><div class="mt-carte" '
        f'style="border-color:{couleur};background:{couleur}1a">{_num(2, "mt-num-coin")}'
        f'<div class="mt-badge-palier">{emoji} {nom_palier}{_num(7)}</div>'
        f'<span style="color:{couleur}">{icone_svg(carte.categorie)}</span>{_num(1)}'
        f'<div class="mt-nom">{html.escape(carte.nom)}{_num(4)}</div>'
        f'<div class="mt-lien">{icone_svg("album", "")}{html.escape(liens_cartes.get("album", ""))}{_num(5)}</div>'
        f'<div class="mt-lien">{icone_svg("artiste", "")}{html.escape(liens_cartes.get("artiste", ""))}{_num(6)}</div>'
        f'<div class="mt-rarete" style="color:{couleur}">{LIBELLES[carte.rarete]}{_num(3)}</div>'
        f'{jauge_html(progression, couleur)}<div style="margin-top:2px">{_num(8)}</div></div></div>'
    )
    conf = reglages["maitrise"]
    paliers = " → ".join(PALIERS[p] for p in conf["paliers"])
    legendes = [
        "**Type** de la carte, par son icône : artiste, album ou morceau.",
        "**Contour et couleur** : la rareté, de la plus courante à la plus rare : "
        + ", ".join(LIBELLES[r] for r in reglages["raretes"]["ordre"]) + ".",
        "**Nom de la rareté**, écrit en bas de la carte.",
        "**Nom** de la carte.",
        "**Album lié** (pour un morceau).",
        "**Artiste lié**, l'artiste principal.",
        f"**Palier de maîtrise** : il monte quand vous écoutez sa musique, {paliers}.",
        "**Jauge de maîtrise** : le chemin parcouru vers le palier suivant, sans chiffre.",
    ]
    lignes = "".join(f"<li>{_num(i)}<span>{_gras(t)}</span></li>" for i, t in enumerate(legendes, start=1))
    plafond = PALIERS[conf["pre_maitrise_plafond"]]
    fin = (
        f"<p>Une carte que vous n'avez pas encore est masquée : son nom, son album et son artiste sont "
        f"remplacés par « {MASQUE} ». Obtenez-la dans un booster pour la découvrir. Vos écoutes lui donnent "
        f"déjà des points, gardés jusqu'à {html.escape(plafond)}.</p>"
    )
    return f'{carte_html_annotee}<ol class="mt-legende-annotee">{lignes}</ol>{fin}'


def _gras(texte: str) -> str:
    """« **mot** » → <b>mot</b>, le reste échappé (la légende est du HTML, pas du Markdown)."""
    morceaux = html.escape(texte).split("**")
    return "".join(f"<b>{m}</b>" if i % 2 else m for i, m in enumerate(morceaux))


def legende_raretes(ordre: list[str]) -> str:
    """Légende de l'écran collection : une pastille de couleur et le nom de chaque rareté."""
    return '<div class="mt-legende">' + "".join(
        f'<span><b style="background:{COULEURS[r]}"></b>{LIBELLES[r]}</span>' for r in ordre
    ) + "</div>"


def grille_html(
    cartes: list[Carte],
    exemplaires: dict | None = None,
    griser_absentes: bool = False,
    premiers: set | None = None,
    maitrises: dict | None = None,
) -> str:
    exemplaires, premiers, maitrises = exemplaires or {}, premiers or set(), maitrises or {}
    return '<div class="mt-grille">' + "".join(
        carte_html(
            carte,
            possedee=not griser_absentes or carte.id in exemplaires,
            premier=carte.id in premiers,
            exemplaires=exemplaires.get(carte.id, 1),
            maitrise=maitrises.get(carte.id),
            progression=progression_maitrise(maitrises.get(carte.id)),
        )
        for carte in cartes
    ) + "</div>"


MOIS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]


def date_lisible(moment: datetime, fuseau: str) -> str:
    """« 8 déc. 2026 à 14 h 05 », à l'heure du jeu."""
    local = moment.astimezone(ZoneInfo(fuseau))
    return f"{local.day} {MOIS[local.month - 1]} {local.year} à {local.hour} h {local.minute:02d}"


def echapper_markdown(texte: str) -> str:
    """Un nom de joueur choisi sur Spotify ne doit pas être lu comme du Markdown (*, _, [, …)."""
    return "".join("\\" + c if c in r"\`*_{}[]()#+-.!|~<>$" else c for c in texte)


def provenance(
    entite: Entite, joueur_id: str | None, nom_de: Callable[[str], str | None], fuseau: str
) -> tuple[str, str]:
    """Deux phrases pour le détail d'une carte : qui l'a fait entrer dans le catalogue, qui l'a tirée en premier."""

    def qui(id_joueur: str | None) -> str:
        if id_joueur is None:
            return "un ancien joueur"  # compte supprimé : la base a vidé le lien
        if id_joueur == joueur_id:
            return "vous"
        return echapper_markdown(nom_de(id_joueur) or "un joueur sans nom")

    if entite.cree_le is None:
        creation = "Origine inconnue."
    else:
        creation = f"Par **{qui(entite.cree_par)}**, le {date_lisible(entite.cree_le, fuseau)}."
    if entite.premier_tirage_le is None:
        tirage = "Personne ne l'a encore tirée dans un booster."
    else:
        tirage = f"Par **{qui(entite.premier_tirage_par)}**, le {date_lisible(entite.premier_tirage_le, fuseau)}."
    return creation, tirage


def nombre(n: int) -> str:
    """12345 → « 12 345 » (espace fine insécable, à la française)."""
    return f"{n:,}".replace(",", " ")


def nombre_court(n: int) -> str:
    """Solde du bandeau : « 9 999 », puis « 12,3 k » et « 1,2 M » pour tenir sur la ligne d'un téléphone."""
    for seuil, unite in ((1_000_000, "M"), (10_000, "k")):
        if n >= seuil:
            diviseur = seuil if unite == "M" else 1000
            return f"{n / diviseur:.1f}".rstrip("0").rstrip(".").replace(".", ",") + f" {unite}"
    return nombre(n)


def donnees_bandeau(
    joueur_id: str | None, pseudo: str | None, xp: int, vinyles: int, cartes: int, reglages: dict,
    xp_avant: int | None = None, vinyles_gagnes: bool = False,
) -> dict:
    """Ce que le bandeau (composant_bandeau) affiche ; `joueur_id` None : un visiteur sans compte.

    `cartes` : cartes différentes du joueur. `xp_avant` : XP montrée au dernier affichage ; si l'XP a
    monté depuis, le bandeau l'anime avec un « +N XP » (`gain`, identifié pour n'être joué qu'une fois).
    Niveau et barre sont aussi donnés tout calculés, pour le premier affichage et les tests.
    """
    if joueur_id is None:
        return {"invite": True, "libelle": "Invité", "message": "Connectez-vous pour gagner de l'XP"}
    etat = etat_niveau(xp, reglages)
    gain = None
    if xp_avant is not None and xp > xp_avant:
        gain = {"id": uuid.uuid4().hex, "depuis": xp_avant, "montant": xp - xp_avant}
    return {
        "invite": False,
        "joueur": joueur_id,
        "pseudo": pseudo or "Mon compte",
        "xp": xp,
        "niveau": etat.niveau,
        "xp_texte": "MAX" if etat.est_max else f"{nombre(etat.xp_dans_niveau)}/{nombre(etat.xp_du_niveau)}",
        "seuils": seuils_des_niveaux(reglages),
        "gain": gain,
        "cartes": cartes,
        "cartes_texte": nombre_court(cartes),
        "vinyles": vinyles,
        "vinyles_texte": nombre_court(vinyles),
        "vinyles_gagnes": vinyles_gagnes,
    }


def carte_vinyles_html(mouvements: list[MouvementVinyles], cartes_du_booster: list[Carte]) -> str:
    """Carte des Vinyles gagnés dans un booster, retournée comme les autres : total, puis chaque doublon
    (nom de la carte, montant) et le bonus. Le détail complet s'affiche au survol."""
    noms = {c.id: c for c in cartes_du_booster}
    total = sum(m.montant for m in mouvements)
    doublons = [m for m in mouvements if m.source == "doublon"]
    bonus = [m for m in mouvements if m.source == "bonus_booster"]

    def ligne(texte: str, montant: int, detail: str) -> str:
        return (f'<div class="mt-vinyles-ligne" title="{html.escape(detail)}">'
                f'<span>{html.escape(texte)}</span><b>+{nombre(montant)}</b></div>')

    lignes = ""
    if doublons:
        lignes += '<div class="mt-vinyles-titre">Doublons</div>'
        for m in doublons:
            carte = noms.get(m.carte_id)
            nom = carte.nom if carte else "Carte"
            rarete = f" ({LIBELLES[carte.rarete]})" if carte else ""
            lignes += ligne(nom, m.montant, f"Doublon de {nom}{rarete} : +{m.montant} Vinyles")
    for m in bonus:
        lignes += ligne("Bonus", m.montant, f"Bonus du booster : +{m.montant} Vinyles")
    if not mouvements:
        lignes = '<div class="mt-lien">Pas de doublon ni de bonus cette fois.</div>'
    titre = f"+{nombre(total)}" if total else "0"
    return (
        f'<div class="mt-carte mt-carte-vinyles" style="border-color:{COULEUR_VINYLES};background:{COULEUR_VINYLES}1a">'
        f'{ICONE_VINYLE}<div class="mt-vinyles-total">{titre}</div>'
        f'<div class="mt-rarete" style="color:{COULEUR_VINYLES};margin-top:0">Vinyles</div>'
        f'<div class="mt-vinyles-lignes">{lignes}</div></div>'
    )
