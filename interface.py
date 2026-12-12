"""Affichage des cartes en HTML : grille à 3 colonnes (booster), grille de collection à 4 ou 8 colonnes
et icônes provisoires.

Sans dépendance à Streamlit : `app.py` injecte STYLE une fois, puis affiche le HTML de `grille_html`.
"""

import html
import math
import uuid
from collections.abc import Callable
from datetime import datetime
from zoneinfo import ZoneInfo

from musytaste.catalogue import CATEGORIES_DYNAMIQUES, Carte, Entite
from musytaste.collection import (
    MASQUE,
    TOUS,
    TOUTES,
    CarteInconnue,
    Phares,
    palier_des_points,
    palier_du_nom,
    pourcentage,
    progression_maitrise,
)
from musytaste.maitrise import Maitrise, seuils
from musytaste.progression import EtatNiveau, angle_xp, etat_niveau, seuils_des_niveaux
from musytaste.statistiques import Compte, StatistiquesCollection
from musytaste.montee_niveau import Annonce
from musytaste.recapitulatif import BoostersPrets, CarteProgressee, Recapitulatif
from musytaste.stats_joueur import Ligne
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
# Lettre de chaque rareté sur son bouton de filtre (« U » : Peu commune, le « C » étant pris par Commune).
INITIALES_RARETES = {"commune": "C", "peu_commune": "U", "rare": "R", "epique": "E", "legendaire": "L"}
PALIERS = {
    "vierge": "⚪ Vierge",
    "bronze": "🥉 Bronze",
    "argent": "🥈 Argent",
    "or": "🥇 Or",
    "platine": "💠 Platine",
    "holo": "🌈 Holo",
}

# Palette des paliers de maîtrise : couleur du nom de la carte et de sa jauge. Elle ne sert qu'à la
# maîtrise ; la rareté garde ses couleurs (COULEURS : contour et icône).
# Chaque palier a une saturation (chroma) et une teinte fixes, en OKLCH ; sa luminosité suit le thème :
# sombre sur fond clair, claire sur fond sombre. Elle s'écarte aussi de celle des raretés (≈ 0,6), ce qui
# évite qu'Argent se confonde avec Commune, ou Or avec Légendaire.
# Premier palier (Vierge), donné à l'obtention : nom gris-blanc (gris en thème clair). Une carte pas
# encore obtenue a la même couleur : elle n'a pas encore commencé sa progression.
GRIS_BLANC = "vierge"
PALETTE_PALIERS = {
    GRIS_BLANC: (0.0, 0),
    "bronze": (0.15, 40),    # cuivré, plus rouge que l'or
    "argent": (0.06, 270),   # gris bleuté
    "or": (0.16, 102),       # jaune, plus clair que l'ambre de Légendaire
    "platine": (0.11, 180),  # bleu-vert pâle
}
# Holo : dégradé irisé rose, or, cyan, violet, aux mêmes luminosités que les autres paliers.
DEGRADE_HOLO = [(0.14, 350), (0.14, 95), (0.12, 200), (0.14, 295)]
# Luminosité OKLCH voulue selon le thème (contraste d'au moins 4,5:1 sur la carte et dans la jauge),
# couleur du texte de Streamlit dans chaque thème, dont le CSS déduit le thème, et couleur du fond.
# Le gris-blanc est un peu estompé, pour se distinguer d'Argent.
LUMINOSITE_PALIERS = {"clair": 0.42, "sombre": 0.86}
LUMINOSITE_GRIS_BLANC = {"clair": 0.50, "sombre": 0.80}
TEXTE_DU_THEME = {"clair": "#31333f", "sombre": "#fafafa"}
FOND_DU_THEME = {"clair": "#ffffff", "sombre": "#0e1117"}
# Taille des gommettes du haut de la carte (« 1er », « ×2 », « New »), en rem : le seul réglage à changer pour
# les redimensionner. La bande réservée en haut des cartes de la collection en découle, ainsi que la
# gommette du type, en bas de la carte, plus petite dans ce rapport.
TAILLE_GOMMETTES = 0.5
RAPPORT_GOMMETTE_TYPE = 0.85
OPACITE_JAUGE = 0.15  # partie remplie de la jauge : la couleur du palier visé, estompée sous le texte
PISTE_JAUGE = "#8888881f"  # partie vide de la jauge : gris à 12 %, neutre dans les deux thèmes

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

def _vers_lineaire(v: float) -> float:
    return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4


def oklab(hexa: str) -> tuple[float, float, float]:
    """Couleur « #rrggbb » dans l'espace OKLab : (luminosité de 0 à 1, axe vert-rouge, axe bleu-jaune)."""
    r, g, b = (_vers_lineaire(int(hexa[i:i + 2], 16) / 255) for i in (1, 3, 5))
    l_ = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)
    m_ = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
    s_ = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
    return (
        0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_,
        1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_,
        0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_,
    )


def luminosite_oklch(hexa: str) -> float:
    return oklab(hexa)[0]


def ecart_oklab(couleur1: str, couleur2: str) -> float:
    """Écart perçu entre deux couleurs : 0,02 se voit à peine, 0,1 se distingue nettement."""
    return math.dist(oklab(couleur1), oklab(couleur2))


def oklch_vers_hex(luminosite: float, chroma: float, teinte: float) -> str:
    """Couleur OKLCH → « #rrggbb » (bornée à l'écran sRGB)."""
    a, b = chroma * math.cos(math.radians(teinte)), chroma * math.sin(math.radians(teinte))
    l_ = (luminosite + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m_ = (luminosite - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s_ = (luminosite - 0.0894841775 * a - 1.2914855480 * b) ** 3
    lineaires = (
        4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_,
        -1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_,
        -0.0041960863 * l_ - 0.7034186147 * m_ + 1.7076147010 * s_,
    )

    def canal(v: float) -> int:
        v = min(1.0, max(0.0, v))
        return round(255 * (1.055 * v ** (1 / 2.4) - 0.055 if v > 0.0031308 else 12.92 * v))

    return "#" + "".join(f"{canal(v):02x}" for v in lineaires)


def _luminosites(palier: str) -> dict[str, float]:
    return LUMINOSITE_GRIS_BLANC if palier == GRIS_BLANC else LUMINOSITE_PALIERS


def _droite_de_luminosite(palier: str) -> tuple[float, float]:
    """(a, b) tels que luminosité du palier = a + b × luminosité du texte du thème."""
    voulue = _luminosites(palier)
    texte = {theme: luminosite_oklch(c) for theme, c in TEXTE_DU_THEME.items()}
    b = (voulue["sombre"] - voulue["clair"]) / (texte["sombre"] - texte["clair"])
    return voulue["clair"] - b * texte["clair"], b


def couleur_palier(palier: str, theme: str) -> str:
    """Couleur « #rrggbb » du nom d'une carte de ce palier, dans ce thème.
    Holo : la première couleur de son dégradé (voir `couleurs_holo`)."""
    chroma, teinte = PALETTE_PALIERS[palier] if palier in PALETTE_PALIERS else DEGRADE_HOLO[0]
    return oklch_vers_hex(_luminosites(palier)[theme], chroma, teinte)


def couleurs_holo(theme: str) -> list[str]:
    return [oklch_vers_hex(LUMINOSITE_PALIERS[theme], c, t) for c, t in DEGRADE_HOLO]


def _css_couleur(palier: str, chroma: float, teinte: float) -> str:
    """Couleur CSS d'un palier, adaptée au thème : la luminosité se déduit de `currentColor`, la couleur
    du texte de Streamlit (foncée en thème clair, claire en thème sombre), par la syntaxe de couleur
    relative `oklch(from …)`."""
    a, b = _droite_de_luminosite(palier)
    return f"oklch(from currentColor calc({a:.4f} + l * {b:.4f}) {chroma} {teinte})"


def _css_paliers() -> str:
    regles = []
    for palier, (chroma, teinte) in PALETTE_PALIERS.items():
        # Première déclaration : couleur moyenne, lisible dans les deux thèmes, pour un navigateur qui
        # ne connaît pas `oklch(from …)` ; il ignore alors la seconde.
        secours = oklch_vers_hex(0.62, chroma, teinte)
        regles.append(f".mt-p-{palier} {{ color: {secours}; color: {_css_couleur(palier, chroma, teinte)}; }}")
    arrets = ", ".join(_css_couleur("holo", c, t) for c, t in DEGRADE_HOLO + DEGRADE_HOLO[:1])
    secours = ", ".join(oklch_vers_hex(0.62, c, t) for c, t in DEGRADE_HOLO + DEGRADE_HOLO[:1])
    return "\n".join(regles) + f"""
/* Holo : le dégradé irisé remplit le texte. -webkit-text-fill-color (et pas color) rend le texte
   transparent : currentColor garde la couleur du thème, dont le dégradé tire sa luminosité.
   Le dégradé glisse lentement, sauf si le téléphone demande moins d'animations. */
.mt-p-holo, .mt-defile.mt-p-holo .mt-texte {{ background: linear-gradient(90deg, {secours}) 0 0 / 200% 100%;
  background: linear-gradient(90deg, {arrets}) 0 0 / 200% 100%;
  -webkit-background-clip: text; background-clip: text; -webkit-text-fill-color: transparent;
  animation: mt-holo 8s linear infinite; }}
@keyframes mt-holo {{ to {{ background-position: 200% 0; }} }}
@media (prefers-reduced-motion: reduce) {{ .mt-p-holo {{ animation: none; }} }}"""


STYLE = """<style>
/* 3 colonnes à toutes les largeurs : minmax(0, 1fr) empêche un nom long d'élargir sa colonne.
   grid-auto-rows: 1fr : toutes les lignes prennent la hauteur de la plus haute, sinon une ligne avec
   une carte plus remplie (phares, carte des Vinyles) serait plus haute que les autres. */
.mt-grille { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); grid-auto-rows: 1fr; gap: 8px;
  margin-bottom: 1rem; }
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
/* Jauge de maîtrise : la partie remplie et le texte prennent la couleur du palier visé (.mt-p-*).
   La partie remplie est estompée : le texte, posé par-dessus au centre, reste lisible quelle que soit
   la largeur remplie. */
.mt-jauge { position: relative; width: 100%; height: 13px; margin-top: 4px; border-radius: 7px;
  background: __PISTE__; overflow: hidden; }
.mt-jauge i { position: absolute; inset: 0 auto 0 0; opacity: __OPACITE__; }
.mt-jauge i:not(.mt-p-holo) { background: currentColor; }
/* Holo : le dégradé remplit la barre entière, pas seulement le texte. */
.mt-jauge i.mt-p-holo { -webkit-background-clip: border-box; background-clip: border-box; }
.mt-jauge b { position: relative; display: block; font-size: 0.6rem; line-height: 13px; font-weight: 800;
  font-variant-numeric: tabular-nums; white-space: nowrap; }
.mt-icone { width: 30px; height: 30px; fill: currentColor; flex-shrink: 0; }
/* Type de la carte : icône dans une pastille ronde, teintée (20 %) et cerclée de la couleur de rareté,
   plus marquée que le fond de la carte (10 %). La couleur vient du style de la pastille (currentColor). */
.mt-pastille { display: flex; align-items: center; justify-content: center; flex-shrink: 0; box-sizing: border-box;
  width: 40px; height: 40px; border-radius: 50%; border: 1.5px solid currentColor; }
.mt-pastille .mt-icone { width: 26px; height: 26px; }
/* Nom : 2 lignes au plus, puis « … » ; un mot sans espace est coupé plutôt que de déborder. */
.mt-nom { font-weight: 600; font-size: 0.8rem; margin-top: 4px; max-width: 100%; overflow-wrap: anywhere;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
/* Album et artiste liés, album et morceau phares d'un artiste : 1 ligne, puis « … ». */
.mt-lien { font-size: 0.68rem; opacity: 0.8; max-width: 100%; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.mt-lien svg { width: 0.95em; height: 0.95em; fill: currentColor; vertical-align: -0.12em; margin-right: 2px; }
/* Bas de la carte (rareté, gommette du type, jauge) : collé en bas, toutes les cartes d'une ligne alignées. */
.mt-pied { margin-top: auto; width: 100%; display: flex; flex-direction: column; align-items: center; gap: 3px; }
.mt-rarete { padding-top: 4px; font-size: 0.6rem; font-weight: 700; text-transform: uppercase; }
.mt-badge { font-size: 0.65rem; font-weight: 600; }
/* Gommettes rétro (« New », « ×2 », « 1er ») : autocollant de travers posé dans un coin, à l'intérieur de la
   carte (rien ne dépasse de sa case). -webkit-text-fill-color : lisibles même sur un nom Holo.
   --mt-gommette : leur taille, réglée par TAILLE_GOMMETTES (interface.py). */
.mt-carte { position: relative; }
.mt-carte { --mt-gommette: __GOMMETTE__rem; }
.mt-gommette { position: absolute; top: 3px; z-index: 1; padding: 1px 5px; border-radius: 4px;
  font-size: var(--mt-gommette); font-weight: 900; letter-spacing: 0.06em; line-height: 1.3; text-transform: uppercase;
  -webkit-text-fill-color: currentColor; border: 1.5px solid #fff; box-shadow: 0 1px 3px rgba(0, 0, 0, 0.35); }
.mt-gommette-new { right: 3px; transform: rotate(10deg); background: #e0582a; color: #fff; }
.mt-gommette-premier { left: 3px; transform: rotate(-8deg); background: #d4a017; color: #1d1d1f; }
.mt-gommette-exemplaires { right: 3px; transform: rotate(8deg); background: #2b2f36; color: #fff; }
/* Gommette du type, en bas : plus petite, dans le flux (elle ne peut rien recouvrir), blanche et liserée
   de la couleur de rareté, lisible dans les deux thèmes. */
.mt-gommette-type { padding: 1px 5px; border-radius: 4px; border: 1.5px solid; background: #fff; color: #1d1d1f;
  -webkit-text-fill-color: currentColor; font-size: calc(var(--mt-gommette) * __RAPPORT_TYPE__); font-weight: 900;
  letter-spacing: 0.06em; line-height: 1.3; text-transform: uppercase; transform: rotate(-3deg);
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.3); white-space: nowrap; max-width: 100%; overflow: hidden; }
/* Légendes des raretés et des paliers (écran collection). */
.mt-legende { display: flex; flex-wrap: wrap; gap: 4px 12px; font-size: 0.75rem; margin-bottom: 0.5rem; }
.mt-legende span { white-space: nowrap; }
.mt-legende b { display: inline-block; width: 0.7em; height: 0.7em; border-radius: 50%; margin-right: 4px; }
/* Collection : 4 colonnes, 8 quand la place le permet. La largeur est celle de la zone de la grille
   (requête de conteneur), pas celle de l'écran : le résultat reste juste quelle que soit la mise en page. */
.mt-zone { container-type: inline-size; }
.mt-grille.mt-collection { grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 6px; }
/* Bande du haut réservée aux gommettes (hauteur d'une gommette, d'après sa taille, et sa marge) : elles ne
   recouvrent jamais la pastille du type ni le nom, même sur une carte étroite. */
.mt-collection .mt-carte { position: relative; padding: calc(var(--mt-gommette) * 1.3 + 10px) 4px 6px; border-width: 2px; }
/* Cadenas d'une carte inconnue, en haut à droite. */
.mt-collection .mt-cadenas { position: absolute; top: 2px; right: 4px; }
/* Défilement : dans la collection, le nom tient sur une ligne, comme l'album et les phares. Un texte trop
   long est d'abord coupé par « … ». La grille (composant_grille) mesure chaque ligne : si le texte déborde,
   elle pose la classe mt-defile et la distance à parcourir (--decalage) et la durée (--duree) ; le texte
   défile alors au lieu d'être coupé. Les textes courts ne reçoivent rien et ne bougent pas. */
.mt-collection .mt-nom { display: block; width: 100%; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  overflow-wrap: normal; }
/* Album, artiste, phares : l'icône reste fixe à gauche, seul le texte (.mt-ligne) défile. */
.mt-collection .mt-lien { display: flex; justify-content: center; align-items: center; }
.mt-collection .mt-lien svg { flex-shrink: 0; }
.mt-collection .mt-ligne { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.mt-collection .mt-defile { text-overflow: clip; }
/* Seule la propriété transform est animée : le navigateur la confie à la carte graphique, sans recalculer
   la mise en page. inline-block : un élément « inline » ne peut pas être déplacé par transform. */
.mt-defile .mt-texte { display: inline-block; animation: mt-defile var(--duree) linear infinite; }
/* Pause au début (0-15 %), lecture lente (15-75 %), pause à la fin (75-90 %), retour rapide. La part de
   lecture (60 %) sert au calcul de la durée dans composant_grille (PART_LECTURE). */
@keyframes mt-defile {
  0%, 15% { transform: translateX(0); }
  75%, 90% { transform: translateX(calc(-1 * var(--decalage))); }
  100% { transform: translateX(0); }
}
/* Carte hors de l'écran (posé par composant_grille) : son texte s'arrête, rien à animer pour rien. */
.mt-hors-ecran .mt-texte { animation-play-state: paused; }
/* Nom Holo : le dégradé passe du nom au texte qui défile (sinon le texte déplacé peut sortir du dégradé
   et devenir invisible) ; les deux animations, défilement et reflets, tournent ensemble. Sélecteurs
   précédés de .mt-collection : ils passent avant la règle Holo des paliers, écrite plus bas (__PALIERS__). */
.mt-collection .mt-defile.mt-p-holo { background: none; -webkit-text-fill-color: currentColor; animation: none; }
.mt-collection .mt-defile.mt-p-holo .mt-texte { animation: mt-defile var(--duree) linear infinite, mt-holo 8s linear infinite; }
/* Moins d'animations demandées par le système : la grille ne pose pas mt-defile (le texte reste coupé
   par « … ») et la retire si le réglage change pendant que la page est ouverte. Sécurité en plus : */
@media (prefers-reduced-motion: reduce) { .mt-collection .mt-defile .mt-texte { animation: none; } }
/* Carte étroite : on garde icône, nom, artiste et phares ; l'album d'un morceau et la rareté écrite
   passent dans la fiche au toucher. */
@container (max-width: 719px) {
  .mt-collection .mt-pastille { width: 34px; height: 34px; }
  .mt-collection .mt-pastille .mt-icone { width: 22px; height: 22px; }
  .mt-collection .mt-nom { font-size: 0.68rem; }
  .mt-collection .mt-lien { font-size: 0.6rem; }
  .mt-collection .mt-lien-album, .mt-collection .mt-rarete { display: none; }
  .mt-collection .mt-badge { font-size: 0.6rem; }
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
/* Filtres de « Ma collection » (composant_filtres) : une ligne de boutons-icônes par filtre (Type, Rareté,
   Palier), qui se partagent la largeur, assez grands pour le doigt (40 px de haut, 38 px de large au moins).
   Le bouton coché : contour épais de sa couleur (thème, ou rareté) et fond plus marqué. */
.mt-filtres { display: flex; flex-direction: column; gap: 6px; margin-bottom: 4px; }
.mt-filtres-ligne { display: flex; gap: 4px; }
.mt-filtre { flex: 1 1 0; min-width: 38px; height: 40px; display: flex; align-items: center; justify-content: center;
  padding: 0; border-radius: 10px; border: 1px solid #88888866; background: transparent; color: inherit;
  font: inherit; cursor: pointer; -webkit-tap-highlight-color: transparent; }
.mt-filtre[aria-checked="true"] { border: 2.5px solid currentColor; background-color: #8888883d !important;
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.25); }
.mt-filtre:focus-visible { outline: 3px solid #d4a017; outline-offset: 1px; }
.mt-filtre svg { width: 22px; height: 22px; fill: currentColor; }
.mt-filtre b { font-size: 1.05rem; font-weight: 800; }
.mt-infini { font-size: 1.4rem; line-height: 1; }
/* Pastille d'un palier, dans sa couleur ; Holo : son dégradé, immobile (pas de texte à remplir). */
.mt-pastille-palier { display: block; width: 18px; height: 18px; border-radius: 50%; box-shadow: inset 0 0 0 1px #8888884d; }
.mt-pastille-palier:not(.mt-p-holo) { background: currentColor; }
.mt-pastille-palier.mt-p-holo { -webkit-background-clip: border-box; background-clip: border-box; animation: none; }
/* Composants invisibles qui lisent et écrivent les cookies : aucune place à l'écran. */
[class*="st-key-cookie_lecture"], [class*="st-key-cookie_ecriture"] { display: none; }
/* Carte annotée de la fenêtre explicative : numéros posés sur chaque élément, légende en dessous. */
.mt-annotee .mt-carte { position: relative; padding-top: 22px; }
/* -webkit-text-fill-color : le numéro reste lisible dans un nom Holo, dont le texte est transparent. */
.mt-num { -webkit-text-fill-color: #1d1d1f; display: inline-flex; align-items: center; justify-content: center; width: 1.35em; height: 1.35em;
  border-radius: 50%; background: #d4a017; color: #1d1d1f; font-size: 0.65rem; font-weight: 800;
  line-height: 1; margin: 0 3px; vertical-align: middle; flex-shrink: 0; }
.mt-annotee .mt-num-coin { position: absolute; top: 3px; left: 3px; margin: 0; }
.mt-legende-annotee { list-style: none; padding: 0; margin: 0.5rem 0 0; font-size: 0.85rem; }
.mt-legende-annotee li { display: flex; gap: 6px; align-items: baseline; margin-bottom: 4px; }
/* Zone « danger » de l'écran Compte et de la section Joueurs : bordure et fond rouges, lisibles en thème
   clair comme sombre (`st-key-…` : classe que Streamlit donne au conteneur de cette clé). */
[class*="st-key-zone_danger"] { border: 1px solid rgba(220, 53, 69, 0.75) !important; border-radius: 0.5rem;
  background: rgba(220, 53, 69, 0.06); padding: 0.75rem; }
/* Très petit téléphone (< 360 px) : boutons de navigation moins larges pour tenir sur une ligne.
   `.st-key-onglet` est la classe que Streamlit donne au widget de clé « onglet ». */
@media (max-width: 359px) {
  .st-key-onglet button { padding-left: 0.4rem; padding-right: 0.4rem; gap: 0.2rem; }
}
/* Écran plus large (ordinateur, tablette) : même grille, textes un peu plus grands. */
@media (min-width: 640px) {
  .mt-grille { gap: 12px; }
  .mt-carte { padding: 12px 8px; }
  .mt-pastille { width: 52px; height: 52px; }
  .mt-pastille .mt-icone { width: 34px; height: 34px; }
  .mt-nom { font-size: 0.95rem; }
  .mt-lien { font-size: 0.8rem; }
  .mt-rarete { font-size: 0.7rem; }
}
/* Écran Compte : profil centré (cercle, contour d'XP, badge du niveau), puis pseudo et XP. */
.mt-profil { display: flex; flex-direction: column; align-items: center; gap: 2px; margin: 0.25rem 0 1rem; }
.mt-profil svg { width: 148px; height: 148px; overflow: visible; }
.mt-profil-pseudo { font-size: 1.35rem; font-weight: 700; margin-top: 4px; overflow-wrap: anywhere; text-align: center; }
.mt-profil-xp { font-size: 0.85rem; opacity: 0.75; font-variant-numeric: tabular-nums; }
/* Remplissage du contour à l'arrivée : seule la valeur de départ est donnée, l'arc va jusqu'à la sienne. */
.mt-profil-anime .mt-arc { animation: mt-arc 0.9s cubic-bezier(0.2, 0.7, 0.3, 1) both; }
@keyframes mt-arc { from { stroke-dasharray: 0 100; } }
@media (prefers-reduced-motion: reduce) { .mt-profil-anime .mt-arc { animation: none; } }
/* Statistiques de l'écran Compte : chiffres clés, tableau rareté × type et paliers. */
.mt-chiffres { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; margin-bottom: 1rem; }
.mt-chiffre { border: 1px solid #8888884d; border-radius: 10px; padding: 8px 10px; line-height: 1.25; }
.mt-chiffre b { display: block; font-size: 1.3rem; font-variant-numeric: tabular-nums; }
.mt-chiffre span { font-size: 0.75rem; opacity: 0.75; }
.mt-tableau { width: 100%; border-collapse: collapse; font-size: 0.8rem; font-variant-numeric: tabular-nums;
  margin-bottom: 1rem; table-layout: fixed; }
.mt-tableau th, .mt-tableau td { padding: 4px 3px; text-align: center; border-bottom: 1px solid #88888833; }
.mt-tableau th:first-child, .mt-tableau td:first-child { text-align: left; width: 30%; }
.mt-tableau thead th { font-size: 0.7rem; font-weight: 700; opacity: 0.75; }
.mt-tableau .mt-total { font-weight: 700; }
.mt-tableau small { display: block; font-size: 0.68rem; opacity: 0.75; font-weight: 600; }
.mt-tableau .mt-rarete-nom { font-weight: 700; overflow-wrap: anywhere; }
.mt-paliers { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 6px 12px; margin-bottom: 1rem;
  font-size: 0.85rem; }
.mt-paliers span { display: flex; justify-content: space-between; gap: 6px; }
.mt-paliers b { font-variant-numeric: tabular-nums; -webkit-text-fill-color: currentColor; }
/* Onglet « Niveau » : statistiques du joueur, une colonne, lisible sur téléphone. */
.mt-niveau-entete { font-size: 0.85rem; opacity: 0.75; margin-bottom: 0.6rem; }
.mt-stats-groupe { margin-bottom: 1rem; }
.mt-stats-titre { font-size: 0.75rem; font-weight: 700; letter-spacing: 0.04em; text-transform: uppercase;
  opacity: 0.8; margin-bottom: 4px; }
.mt-stats-titre small { text-transform: none; letter-spacing: 0; font-weight: 600; opacity: 0.8; margin-left: 4px; }
.mt-stat { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; padding: 6px 0;
  border-bottom: 1px solid #88888833; }
.mt-stat-nom { font-size: 0.9rem; overflow-wrap: anywhere; }
.mt-stat-nom small { display: block; font-size: 0.75rem; opacity: 0.7; }
.mt-stat-valeur { font-weight: 700; font-variant-numeric: tabular-nums; white-space: nowrap; }
/* Fenêtre « Gain de niveau » : la liste défile, le bouton « Fermer » (hors de ce bloc) reste visible. */
.mt-montee-titre { text-align: center; font-size: 2.2rem; font-weight: 800; color: __XP__; margin: 0.2rem 0 0.8rem; }
.mt-montee-bloc { font-size: 0.75rem; font-weight: 700; letter-spacing: 0.04em; text-transform: uppercase; opacity: 0.75;
  margin: 0.6rem 0 0.3rem; }
.mt-montee-deblocages { margin: 0 0 0.6rem; padding-left: 1.2rem; }
/* Titre au-dessus, bouton en dessous : seul ce bloc défile, assez bas pour qu'ils tiennent sur un téléphone. */
.mt-montee-defile { max-height: 50vh; overflow-y: auto; overscroll-behavior: contain; padding-right: 4px; }
.mt-montee-stat { border-left: 3px solid __XP__; padding: 4px 0 4px 10px; margin: 6px 0; }
.mt-montee-stat .mt-stat-valeur { display: block; text-align: right; font-size: 1.05rem; }
.mt-montee-prochain { font-size: 0.8rem; opacity: 0.75; margin-top: 0.6rem; }
/* Récapitulatif d'absence : même grille que « Ma collection », 4 colonnes quelle que soit la largeur de la
   fenêtre ; seul le contenu défile, les boutons (hors de ce bloc) restent visibles. */
.mt-recap-defile { max-height: 60vh; overflow-y: auto; overscroll-behavior: contain; padding-right: 4px; }
.mt-zone .mt-grille.mt-collection.mt-recap { grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 6px; grid-auto-rows: auto; }
.mt-recap-case { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
.mt-recap-case .mt-carte { flex: 1; }
.mt-recap-gain { text-align: center; font-size: 0.72rem; font-weight: 800; white-space: nowrap; overflow: hidden;
  text-overflow: ellipsis; min-height: 1.1em; }
.mt-recap-titre { font-weight: 700; margin: 0.8rem 0 0.3rem; }
.mt-recap-titre:first-child { margin-top: 0; }
.mt-recap-note { font-size: 0.8rem; opacity: 0.75; margin: 0.3rem 0; }
.mt-recap-alerte { border-left: 3px solid #e0a82a; padding: 4px 0 4px 10px; margin: 0 0 0.6rem; }
.mt-gommette-groupe { left: 3px; transform: rotate(-8deg); background: #2b2f36; color: #fff; }
__PALIERS__
</style>"""
STYLE = STYLE.replace("__GOMMETTE__", str(TAILLE_GOMMETTES)).replace("__RAPPORT_TYPE__", str(RAPPORT_GOMMETTE_TYPE))
STYLE = STYLE.replace("__OPACITE__", str(OPACITE_JAUGE)).replace("__PISTE__", PISTE_JAUGE).replace("__PALIERS__", _css_paliers())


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
        f"et monte de palier : {paliers}. Le nom de la carte prend la couleur de son palier ; la jauge sous la "
        "carte montre le pourcentage du chemin vers le palier suivant, dans sa couleur.",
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


def jauge_html(progression: float, texte: str, palier: str) -> str:
    """Barre de progression d'une carte, avec `texte` au centre (« 45 % »), le tout dans la
    couleur du palier visé (`palier`).

    Par dixièmes, et jamais vide dès qu'il y a un point. Même rendu pour la maîtrise d'une carte
    possédée (vers le palier suivant) et pour la pré-maîtrise d'une carte inconnue (vers le plafond).
    """
    if progression <= 0:
        return ""
    dixiemes = max(1, round(progression * 10))
    return (
        f'<div class="mt-jauge"><i class="mt-p-{palier}" style="width:{dixiemes * 10}%"></i>'
        f'<b class="mt-p-{palier}">{html.escape(texte)}</b></div>'
    )


def texte_pourcentage(progression: float) -> str:
    return f"{pourcentage(progression)}\u202f%"


def jauge_maitrise(maitrise: Maitrise | None, progression: float, reglages: dict) -> str:
    """Jauge d'une carte obtenue : pourcentage du chemin vers le palier suivant, dans la couleur de ce
    palier (Holo et 100 % au maximum). Même lecture que la jauge d'une carte inconnue."""
    if maitrise is None or not maitrise.obtenue:
        return ""
    return jauge_html(progression, texte_pourcentage(progression), palier_des_points(maitrise, reglages))


def classe_nom(maitrise: Maitrise | None) -> str:
    """Classe CSS de la couleur du nom : celle du palier atteint ; gris-blanc pour une carte pas encore obtenue."""
    return f"mt-p-{palier_du_nom(maitrise) or GRIS_BLANC}"


def lignes_phares(phares: Phares | None) -> str:
    """Album et morceau phares sous le nom d'un artiste ; une ligne absente n'est pas affichée."""
    if phares is None:
        return ""
    return "".join(
        lien_html(cat, nom, f"mt-phare mt-phare-{cat}")
        for cat, nom in (("album", phares.album), ("morceau", phares.morceau)) if nom
    )


def texte_html(texte: str) -> str:
    """Texte d'une ligne de la carte (nom, album, morceau), dans le <span> que la grille de la collection
    fait défiler quand il est trop long (`composant_grille`)."""
    return f'<span class="mt-texte">{html.escape(texte)}</span>'


def lien_html(categorie: str, nom: str, classe: str) -> str:
    """Ligne d'un élément lié (album, artiste, phare) : icône fixe, puis le texte dans sa propre zone."""
    return f'<div class="mt-lien {classe}">{icone_svg(categorie, "")}<span class="mt-ligne">{texte_html(nom)}</span></div>'


def pastille_type(carte: Carte) -> str:
    """Icône du type dans une pastille ronde, teintée et cerclée de la couleur de rareté."""
    couleur = COULEURS[carte.rarete]
    return f'<span class="mt-pastille" style="color:{couleur};background:{couleur}33">{icone_svg(carte.categorie)}</span>'


def gommette_type(carte: Carte) -> str:
    """Petite gommette du type (« Album »), en bas de la carte, au-dessus de la jauge, liserée de la rareté."""
    couleur = COULEURS[carte.rarete]
    return f'<span class="mt-gommette-type" style="border-color:{couleur}">{html.escape(carte.categorie_label)}</span>'


def pied_html(carte: Carte, jauge: str) -> str:
    """Bas de la carte, collé en bas : rareté écrite, gommette du type, puis la jauge."""
    couleur = COULEURS[carte.rarete]
    return (
        f'<div class="mt-pied"><div class="mt-rarete" style="color:{couleur}">{LIBELLES[carte.rarete]}</div>'
        f'{gommette_type(carte)}{jauge}</div>'
    )


def carte_html(
    carte: Carte, possedee: bool = True, premier: bool = False, exemplaires: int = 1,
    maitrise: Maitrise | None = None, progression: float = 0.0, phares: Phares | None = None,
    reglages: dict | None = None, nouvelle: bool = False,
) -> str:
    """Une carte ; grisée si le joueur ne la possède pas encore. Le nom prend la couleur du palier de
    maîtrise ; `progression` ajoute la jauge de maîtrise en bas, avec les points accumulés.
    `phares` : album et morceau phares, sous le nom d'une carte artiste.
    Gommettes : « 1er » en haut à gauche si personne ne l'avait encore tirée (`premier`) ; en haut à
    droite, « New » si la carte vient d'entrer dans la collection (`nouvelle`, booster ouvert) ou le nombre
    d'exemplaires (« ×2 ») s'il y en a plusieurs (collection ; le booster ne le passe pas)."""
    couleur = COULEURS[carte.rarete]
    lies = liens(carte)
    noms_phares = [nom for nom in (phares.album, phares.morceau) if nom] if phares else []
    # Nom complet visible au survol (ordinateur) quand il est tronqué.
    complet = " · ".join([carte.nom, *(nom for _, nom in lies), *noms_phares])
    lignes = "".join(lien_html(cat, nom, f"mt-lien-{cat}") for cat, nom in lies) + lignes_phares(phares)
    gommettes = ""
    if nouvelle:
        gommettes += '<span class="mt-gommette mt-gommette-new" title="Nouvelle dans votre collection">New</span>'
    elif exemplaires > 1:
        gommettes += (f'<span class="mt-gommette mt-gommette-exemplaires" '
                      f'title="{exemplaires} exemplaires">×{exemplaires}</span>')
    if premier:
        gommettes += ('<span class="mt-gommette mt-gommette-premier" '
                      'title="1er tirage du jeu : personne ne l’avait encore tirée">1er</span>')
    # Pas de saut de ligne ni d'indentation : st.markdown lirait du Markdown au lieu du HTML.
    return (
        f'<div class="mt-carte{"" if possedee else " mt-absente"}" title="{html.escape(complet)}" '
        f'style="border-color:{couleur};background:{couleur}1a">{gommettes}{pastille_type(carte)}'
        f'<div class="mt-nom {classe_nom(maitrise)}">{texte_html(carte.nom)}</div>{lignes}'
        f'{pied_html(carte, jauge_maitrise(maitrise, progression, reglages))}</div>'
    )


def carte_inconnue_html(inconnue: CarteInconnue, reglages: dict, nombre: int = 1) -> str:
    """Carte inconnue, déjà masquée par `musytaste.collection` : contour et pastille du type à la couleur
    de sa rareté, fond rayé, cadenas, nom gris-blanc et jauge de pré-maîtrise en pourcentage du plafond,
    dans la couleur de Bronze. Ni phares, ni nombre de points, ni info-bulle. Le type et la rareté sont
    les seules informations visibles : la gommette du type n'en dévoile pas d'autre.
    `nombre` : récapitulatif d'absence, plusieurs cartes du même type et de la même rareté résumées en une
    seule (gommette « ×3 » en haut à gauche, le cadenas étant à droite)."""
    carte = inconnue.carte
    groupe = (f'<span class="mt-gommette mt-gommette-groupe" title="{nombre} cartes">×{nombre}</span>'
              if nombre > 1 else "")
    couleur = COULEURS[carte.rarete]
    lignes = "".join(lien_html(cat, nom, f"mt-lien-{cat}") for cat, nom in liens(carte))
    jauge = jauge_html(inconnue.progression, texte_pourcentage(inconnue.progression), palier_des_points(None, reglages))
    rayures = f"repeating-linear-gradient(135deg,{couleur}2e 0 6px,{couleur}0d 6px 12px)"
    return (
        f'<div class="mt-carte mt-inconnue" style="border-color:{couleur};background:{rayures}">{groupe}'
        f'{pastille_type(carte)}<div class="mt-nom {classe_nom(None)}">{texte_html(carte.nom)}</div>{lignes}'
        f'{pied_html(carte, jauge)}<div class="mt-badge mt-cadenas">🔒</div></div>'
    )


def _num(n: int, classe: str = "") -> str:
    return f'<span class="mt-num {classe}">{n}</span>'


def carte_annotee_html(carte: Carte, maitrise: Maitrise, progression: float, reglages: dict) -> str:
    """Fenêtre explicative du parcours d'arrivée : une carte fictive entièrement remplie, chaque élément
    marqué d'un numéro, et la légende de chaque numéro. Les chiffres (paliers, plafond) viennent des réglages."""
    couleur = COULEURS[carte.rarete]
    liens_cartes = dict(liens(carte))
    carte_html_annotee = (
        f'<div class="mt-grille mt-seule mt-annotee"><div class="mt-carte" '
        f'style="border-color:{couleur};background:{couleur}1a">{_num(2, "mt-num-coin")}'
        f'{pastille_type(carte)}{_num(1)}'
        f'<div class="mt-nom {classe_nom(maitrise)}">{html.escape(carte.nom)}{_num(4)}{_num(7)}</div>'
        f'<div class="mt-lien">{icone_svg("album", "")}{html.escape(liens_cartes.get("album", ""))}{_num(5)}</div>'
        f'<div class="mt-lien">{icone_svg("artiste", "")}{html.escape(liens_cartes.get("artiste", ""))}{_num(6)}</div>'
        f'<div class="mt-pied"><div class="mt-rarete" style="color:{couleur}">{LIBELLES[carte.rarete]}{_num(3)}</div>'
        f'{gommette_type(carte)}{jauge_maitrise(maitrise, progression, reglages)}'
        f'<div style="margin-top:2px">{_num(8)}</div></div></div></div>'
    )
    conf = reglages["maitrise"]
    paliers = " → ".join(PALIERS[p] for p in conf["paliers"])
    legendes = [
        "**Type** de la carte, par son icône en pastille et son nom en bas : artiste, album ou morceau.",
        "**Contour et couleur** : la rareté, de la plus courante à la plus rare : "
        + ", ".join(LIBELLES[r] for r in reglages["raretes"]["ordre"]) + ".",
        "**Nom de la rareté**, écrit en bas de la carte.",
        "**Nom** de la carte.",
        "**Album lié** (pour un morceau).",
        "**Artiste lié**, l'artiste principal.",
        f"**Couleur du nom** : le palier de maîtrise, qui monte quand vous écoutez sa musique, {paliers}.",
        "**Jauge de maîtrise** : le pourcentage du chemin vers le palier suivant, écrit dans sa couleur.",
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


def legende_paliers(paliers: list[str]) -> str:
    """Légende de l'écran collection : le nom de chaque palier écrit dans sa couleur, comme le nom d'une carte."""
    noms = [(p, PALIERS[p].split(" ", 1)[1]) for p in paliers]
    return '<div class="mt-legende mt-legende-paliers">' + "".join(
        f'<span class="mt-p-{p}"><strong>{nom}</strong></span>' for p, nom in noms
    ) + "</div>"


def grille_html(
    cartes: list[Carte],
    exemplaires: dict | None = None,
    griser_absentes: bool = False,
    premiers: set | None = None,
    maitrises: dict | None = None,
    phares: dict | None = None,
    reglages: dict | None = None,
) -> str:
    """`phares` : album et morceau phares des cartes artistes (`collection.phares_des_artistes`), montrés
    seulement sur les cartes du joueur."""
    exemplaires, premiers, maitrises, phares = exemplaires or {}, premiers or set(), maitrises or {}, phares or {}
    return '<div class="mt-grille">' + "".join(
        carte_html(
            carte,
            possedee=not griser_absentes or carte.id in exemplaires,
            premier=carte.id in premiers,
            exemplaires=exemplaires.get(carte.id, 1),
            maitrise=maitrises.get(carte.id),
            progression=progression_maitrise(maitrises.get(carte.id)),
            phares=phares.get(carte.id) if carte.id in exemplaires else None,
            reglages=reglages,
        )
        for carte in cartes
    ) + "</div>"


INFINI = '<span class="mt-infini" aria-hidden="true">∞</span>'  # bouton « Tous » de chaque ligne de filtres


def ligne_filtres_html(filtre: str, nom: str, boutons: list[tuple[str, str, str, str]], actif: str) -> str:
    """Une ligne de boutons-icônes de « Ma collection » : un seul coché (`actif`, le premier s'il n'est pas
    dans la ligne). Chaque bouton n'a qu'une icône : son libellé est donné aux lecteurs d'écran
    (aria-label) et au survol (title). `boutons` : (valeur, libellé, contenu HTML, style)."""
    if actif not in [valeur for valeur, *_ in boutons]:
        actif = boutons[0][0]
    code = ""
    for valeur, libelle, contenu, style in boutons:
        coche = "true" if valeur == actif else "false"
        attribut_style = f' style="{style}"' if style else ""
        code += (
            f'<button type="button" class="mt-filtre" role="radio" aria-checked="{coche}" '
            f'data-valeur="{html.escape(valeur)}" aria-label="{html.escape(libelle)}" '
            f'title="{html.escape(libelle)}"{attribut_style}>{contenu}</button>'
        )
    return (f'<div class="mt-filtres-ligne" role="radiogroup" aria-label="{html.escape(nom)}" '
            f'data-filtre="{html.escape(filtre)}">{code}</div>')


def boutons_type() -> list[tuple[str, str, str, str]]:
    """Tous, puis l'icône de chaque type (les mêmes que sur les cartes)."""
    return [(TOUS, "Tous les types", INFINI, "")] + [
        (cat, PLURIELS[cat], icone_svg(cat, ""), "") for cat in CATEGORIES_DYNAMIQUES
    ]


def boutons_rarete(reglages: dict) -> list[tuple[str, str, str, str]]:
    """Toutes, puis la lettre de chaque rareté, dans sa couleur, sur un fond teinté de sa couleur."""
    return [(TOUTES, "Toutes les raretés", INFINI, "")] + [
        (r, LIBELLES[r], f'<b aria-hidden="true">{INITIALES_RARETES[r]}</b>', f"color:{COULEURS[r]};background:{COULEURS[r]}14")
        for r in reglages["raretes"]["ordre"]
    ]


def boutons_palier(reglages: dict) -> list[tuple[str, str, str, str]]:
    """Tous, puis une pastille de la couleur de chaque palier (celle du nom des cartes, qui suit le thème)."""
    return [(TOUS, "Tous les paliers", INFINI, "")] + [
        (p, PALIERS[p].split(" ", 1)[1], f'<i class="mt-pastille-palier mt-p-{p}" aria-hidden="true"></i>', "")
        for p in reglages["maitrise"]["paliers"]
    ]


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
            return "joueur supprimé"  # compte supprimé : la base a vidé le lien (section 7.3)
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


def effets_suppression(qui: str) -> str:
    """Ce que fait la suppression d'un compte (section 7.3), pour la confirmation. `qui` : « votre » ou « son »."""
    return (
        f"**Sera supprimé :** {qui} pseudo, {qui} collection et les copies en stock, la maîtrise et la "
        f"pré-maîtrise, l'XP et le niveau, les Vinyles, les boosters, l'historique d'écoute et l'accès Spotify "
        f"gardé par Musytaste.\n\n"
        f"**Restera, anonymisé :** les cartes entrées dans le catalogue par ce compte et que d'autres joueurs "
        f"possèdent ou écoutent (« créé par : joueur supprimé »), et les « 1er tirage » de ce compte. "
        f"Les autres cartes qu'il a fait entrer sont retirées du catalogue.\n\n"
        f"**Cette action est définitive** : rien ne pourra être récupéré."
    )


def nombre(n: int) -> str:
    """12345 → « 12 345 » (espace fine insécable, à la française)."""
    return f"{n:,}".replace(",", " ")


def texte_stat(valeur: float, unite: str = "") -> str:
    """« 9 », « 2,5 % », « 24 h » : décimales à la française, unité collée comme écrite dans la présentation."""
    texte = f"{valeur:g}".replace(".", ",")
    return f"{texte}{unite}"


def niveau_stats_html(niveau: int, lignes: dict[str, Ligne], presentation: dict, prochain: int | None) -> str:
    """Onglet « Niveau » : les statistiques du joueur par groupe, la valeur à droite et, dessous, la
    prochaine amélioration (« → 10 au niveau 25 ») ou le verrou (« 🔒 Niveau 5 »). `lignes` : clé → ligne
    (`stats_joueur.ligne`) ; une clé de la présentation absente des réglages n'est pas affichée."""
    entete = f"Niveau {niveau}"
    entete += f" · prochaine amélioration au niveau {prochain}" if prochain else " · toutes vos statistiques sont au maximum"
    blocs = [f'<div class="mt-niveau-entete">{entete}</div>']
    for groupe in presentation["groupes"]:
        presentes = [lignes[c] for c in groupe["cles"] if c in lignes]
        if not presentes:
            continue
        bientot = " <small>bientôt</small>" if groupe.get("bientot") else ""
        rangs = []
        for ligne in presentes:
            conf = presentation["libelles"].get(ligne.cle, {})
            unite = conf.get("unite", "")
            if ligne.verrouillee_jusqu_a is not None:
                valeur = f"🔒 Niveau {ligne.verrouillee_jusqu_a}"
                detail = f"{texte_stat(ligne.prochaine[1], unite)} au niveau {ligne.prochaine[0]}"
            elif ligne.prochaine:
                valeur = texte_stat(ligne.valeur, unite)
                detail = f"→ {texte_stat(ligne.prochaine[1], unite)} au niveau {ligne.prochaine[0]}"
            else:
                valeur, detail = texte_stat(ligne.valeur, unite), "maximum atteint"
            rangs.append(
                f'<div class="mt-stat"><span class="mt-stat-nom">{html.escape(conf.get("court", ligne.cle))}'
                f'<small>{html.escape(detail)}</small></span><span class="mt-stat-valeur">{html.escape(valeur)}</span></div>'
            )
        blocs.append(
            f'<div class="mt-stats-groupe"><div class="mt-stats-titre">{groupe.get("icone", "")} '
            f'{html.escape(groupe["titre"])}{bientot}</div>{"".join(rangs)}</div>'
        )
    return "".join(blocs)


def montee_niveau_html(annonce: Annonce, noms: dict[str, str], libelles: dict[str, dict]) -> str:
    """Corps de la fenêtre « Gain de niveau » (`montee_niveau.annonce`) : « Niv. 5 → 6 » en grand, les
    fonctionnalités débloquées s'il y en a, puis les statistiques qui changent, par thème, le nom puis
    « avant → après » (« 🔒 → 2 » pour une statistique que ce niveau débloque). Rien n'est dit des
    statistiques qui ne changent pas."""
    titre = f'<div class="mt-montee-titre">Niv. {annonce.avant} → {annonce.apres}</div>'
    blocs = []
    if annonce.deblocages:
        elements = "".join(f"<li>{html.escape(noms.get(d.fonction, d.fonction))}</li>" for d in annonce.deblocages)
        blocs.append(f'<div class="mt-montee-bloc">🔓 Débloqué</div><ul class="mt-montee-deblocages">{elements}</ul>')
    if annonce.groupes:
        groupes = []
        for groupe in annonce.groupes:
            rangs = []
            for stat in groupe.stats:
                conf = libelles.get(stat.cle, {})
                unite = conf.get("unite", "")
                avant = "🔒" if stat.debloquee else texte_stat(stat.avant, unite)
                rangs.append(
                    f'<div class="mt-montee-stat"><span class="mt-stat-nom">{html.escape(conf.get("long", stat.cle))}</span>'
                    f'<span class="mt-stat-valeur">{html.escape(avant)} → {html.escape(texte_stat(stat.apres, unite))}</span></div>'
                )
            bientot = " <small>bientôt</small>" if groupe.bientot else ""
            groupes.append(f'<div class="mt-stats-groupe"><div class="mt-stats-titre">{groupe.icone} '
                           f'{html.escape(groupe.titre)}{bientot}</div>{"".join(rangs)}</div>')
        blocs.append(f'<div class="mt-montee-bloc">Statistiques</div>{"".join(groupes)}')
    defile = f'<div class="mt-montee-defile">{"".join(blocs)}</div>' if blocs else ""
    prochain = (f'<div class="mt-montee-prochain">Prochaine amélioration au niveau {annonce.prochain}</div>'
                if annonce.prochain else "")
    return f'<div class="mt-montee">{titre}{defile}{prochain}</div>'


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


# --- Écran Compte : profil et statistiques ---

COULEUR_XP = "#6c4ee6"  # violet de la barre d'XP du bandeau (composant_bandeau)
STYLE = STYLE.replace("__XP__", COULEUR_XP)  # fenêtre « Gain de niveau »
# Icône du joueur tant qu'il n'a pas d'avatar : un casque audio (viewBox 24×24), dessiné dans le code.
ICONE_JOUEUR = (
    '<path d="M12 3a9 9 0 0 0-9 9v6.5A2.5 2.5 0 0 0 5.5 21H7a1 1 0 0 0 1-1v-6a1 1 0 0 0-1-1H5v-1a7 7 0 0 1 14 0v1h-2'
    'a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h1.5a2.5 2.5 0 0 0 2.5-2.5V12a9 9 0 0 0-9-9z"/>'
)
# Géométrie du profil, en unités du viewBox (120 × 120) : grand cercle centré, contour d'XP sur son bord.
PROFIL_CENTRE, PROFIL_RAYON, PROFIL_TRAIT = 60, 54, 6
PROFIL_BADGE = 15  # rayon du petit cercle du niveau
PISTE_PROFIL = "#88888840"  # partie vide du contour : gris à 25 %, plus marqué que la jauge des cartes (trait fin)


def _anneau_holo() -> str:
    """Dégradé irisé du contour au niveau maximum : les couleurs du palier Holo, adaptées au thème comme
    le nom d'une carte Holo (première valeur : secours pour un navigateur sans `oklch(from …)`)."""
    arrets = []
    for i, (chroma, teinte) in enumerate(DEGRADE_HOLO):
        secours = oklch_vers_hex(0.62, chroma, teinte)
        couleur = _css_couleur("holo", chroma, teinte)
        decalage = round(100 * i / (len(DEGRADE_HOLO) - 1))
        arrets.append(f'<stop offset="{decalage}%" style="stop-color:{secours};stop-color:{couleur}"/>')
    return f'<defs><linearGradient id="mt-anneau-holo" x1="0" y1="0" x2="1" y2="1">{"".join(arrets)}</linearGradient></defs>'


def profil_html(pseudo: str, etat: EtatNiveau, animer: bool = False) -> str:
    """Profil de l'écran Compte : icône dans un grand cercle dont le contour est la barre d'XP du niveau
    en cours, badge du niveau en bas à droite, puis pseudo et XP. Au niveau maximum : contour complet
    irisé (Holo) et badge doré. `animer` : le contour se remplit à l'affichage."""
    c, r = PROFIL_CENTRE, PROFIL_RAYON
    # Arc d'XP : `pathLength="100"` fait mesurer le trait 100 quelle que soit la taille du cercle, donc
    # `stroke-dasharray="P 100"` en trace P % (P = angle / 2π × 100). En SVG, le trait d'un cercle part
    # de 3 h et tourne dans le sens des aiguilles d'une montre : la rotation de −90° le fait partir de midi.
    part = 100 * angle_xp(etat) / (2 * math.pi)
    couleur = "url(#mt-anneau-holo)" if etat.est_max else COULEUR_XP
    arc = ""
    if part > 0:
        bout = "butt" if part >= 100 else "round"  # bout arrondi, sauf sur un cercle complet (pas de jointure visible)
        arc = (f'<circle class="mt-arc" cx="{c}" cy="{c}" r="{r}" fill="none" stroke="{couleur}" '
               f'stroke-width="{PROFIL_TRAIT}" stroke-linecap="{bout}" pathLength="100" '
               f'stroke-dasharray="{part:.2f} 100" transform="rotate(-90 {c} {c})"/>')
    # Badge : sur le bord du grand cercle, à 45° vers le bas à droite (cos 45° = sin 45° = √2/2).
    bx = by = round(c + r * math.sqrt(2) / 2, 2)
    fond_badge, texte_badge = (COULEUR_VINYLES, "#1d1d1f") if etat.est_max else (COULEUR_XP, "#fff")
    taille = 14 if etat.niveau < 100 else 11
    icone = 56  # côté de l'icône, centrée dans le grand cercle
    svg = (
        f'<svg viewBox="0 0 120 120" role="img" aria-label="Niveau {etat.niveau}, '
        f'{"niveau maximum" if etat.est_max else f"{pourcentage(etat.part)} % du niveau"}">'
        + (_anneau_holo() if etat.est_max else "")
        + f'<circle cx="{c}" cy="{c}" r="{r - PROFIL_TRAIT / 2}" fill="{COULEUR_XP}" fill-opacity="0.12"/>'
        f'<circle cx="{c}" cy="{c}" r="{r}" fill="none" stroke="{PISTE_PROFIL}" stroke-width="{PROFIL_TRAIT}"/>'
        + arc
        + f'<svg x="{c - icone / 2}" y="{c - icone / 2}" width="{icone}" height="{icone}" viewBox="0 0 24 24" '
        f'fill="{COULEUR_XP}">{ICONE_JOUEUR}</svg>'
        f'<circle class="mt-badge-niveau" cx="{bx}" cy="{by}" r="{PROFIL_BADGE}" fill="{fond_badge}" '
        f'stroke="#fff" stroke-width="2.5"/>'
        f'<text x="{bx}" y="{by}" text-anchor="middle" dominant-baseline="central" font-size="{taille}" '
        f'font-weight="800" fill="{texte_badge}">{etat.niveau}</text></svg>'
    )
    if etat.est_max:
        xp = f"Niveau maximum · {nombre(etat.xp_totale)} XP"
    else:
        xp = f"{nombre(etat.xp_dans_niveau)} / {nombre(etat.xp_du_niveau)} XP vers le niveau {etat.niveau + 1}"
    classes = "mt-profil mt-profil-anime" if animer else "mt-profil"
    return (f'<div class="{classes}">{svg}<div class="mt-profil-pseudo">{html.escape(pseudo)}</div>'
            f'<div class="mt-profil-xp">{xp}</div></div>')


def texte_completion(part: float | None) -> str:
    """« 42 % » ; « — » quand il n'y a rien à compléter (catalogue vide)."""
    return "—" if part is None else texte_pourcentage(part)


def _chiffre(valeur: str, legende: str) -> str:
    return f'<div class="mt-chiffre"><b>{valeur}</b><span>{html.escape(legende)}</span></div>'


def chiffres_cles_html(stats: StatistiquesCollection) -> str:
    """Quatre cases : possédées, écoutées, créées et en double, avec complétion et copies en stock."""
    return '<div class="mt-chiffres">' + "".join([
        _chiffre(nombre(stats.possedees.possedees),
                 f"cartes possédées · {texte_completion(stats.possedees.completion)} du catalogue public"),
        _chiffre(nombre(stats.ecoutees.total),
                 f"cartes écoutées · {texte_completion(stats.ecoutees.completion)} possédées"),
        _chiffre(nombre(stats.creees), "cartes créées par vous"),
        _chiffre(nombre(stats.en_double), f"cartes en double · {nombre(stats.copies_en_stock)} copies en stock"),
    ]) + "</div>"


def _case(compte: Compte, avec_completion: bool = False) -> str:
    """« possédées/catalogue », avec la complétion en dessous pour les totaux."""
    texte = f"{nombre(compte.possedees)}/{nombre(compte.total)}"
    if avec_completion:
        texte += f"<small>{texte_completion(compte.completion)}</small>"
    return texte


def tableau_rarete_type_html(stats: StatistiquesCollection, reglages: dict) -> str:
    """Tableau croisé des cartes possédées / catalogue public : une ligne par rareté (dans sa couleur),
    une colonne par type ; complétion sur les totaux de ligne, de colonne et le total général."""
    types = list(stats.par_type)
    entete = "".join(f"<th>{PLURIELS[t]}</th>" for t in types)
    lignes = []
    for rarete in reglages["raretes"]["ordre"]:
        cases = "".join(f"<td>{_case(stats.par_rarete_type[(rarete, t)])}</td>" for t in types)
        lignes.append(
            f'<tr><td class="mt-rarete-nom" style="color:{COULEURS[rarete]}">{LIBELLES[rarete]}</td>{cases}'
            f'<td class="mt-total">{_case(stats.par_rarete[rarete], True)}</td></tr>'
        )
    totaux = "".join(f'<td class="mt-total">{_case(stats.par_type[t], True)}</td>' for t in types)
    lignes.append(f'<tr><td class="mt-total">Total</td>{totaux}'
                  f'<td class="mt-total">{_case(stats.possedees, True)}</td></tr>')
    return (f'<table class="mt-tableau"><thead><tr><th></th>{entete}<th>Total</th></tr></thead>'
            f'<tbody>{"".join(lignes)}</tbody></table>')


def paliers_html(par_palier: dict[str, int]) -> str:
    """Cartes possédées par palier de maîtrise, chaque palier écrit dans sa couleur (comme la légende)."""
    return '<div class="mt-paliers">' + "".join(
        f'<span class="mt-p-{p}"><strong>{PALIERS[p].split(" ", 1)[1]}</strong><b>{nombre(n)}</b></span>'
        for p, n in par_palier.items()
    ) + "</div>"


# --- Récapitulatif d'absence (`musytaste.recapitulatif`) ---

RECAP_CARTES_MAX = 8  # cartes montrées par section du récapitulatif (deux lignes sur téléphone) ; le reste : « Voir tout »
NOMS_SOURCES_XP = {"palier_maitrise": "paliers de maîtrise", "nouvelle_carte": "nouvelles cartes"}


def duree_restante(secondes: float) -> str:
    """« 2 h 15 », « 45 min », « moins d'une minute »."""
    minutes = max(0, int(secondes // 60))
    if minutes < 1:
        return "moins d'une minute"
    heures, minutes = divmod(minutes, 60)
    if not heures:
        return f"{minutes} min"
    return f"{heures} h {minutes:02d}" if minutes else f"{heures} h"


def legende_progression(p: CarteProgressee) -> str:
    """Sous une carte qui a progressé : « +12 % », « ⬆ Argent » (nom dans la couleur du palier), « ⬆ Or · +2
    paliers », ou « ✓ Holo » au dernier palier. Jamais de nombre de points."""
    nom = PALIERS[p.apres.palier].split(" ", 1)[1]
    palier = f'<span class="mt-p-{p.apres.palier}"><strong>{html.escape(nom)}</strong></span>'
    if p.paliers_gagnes:
        return f"⬆ {palier}" + (f" · +{p.paliers_gagnes} paliers" if p.paliers_gagnes > 1 else "")
    if p.gain_pct is None:
        return f"✓ {palier}"
    return f"+{p.gain_pct} %"


def case_recap_html(carte: str, legende: str = "") -> str:
    """Une case de la grille du récapitulatif : la carte (rendu de « Ma collection »), puis sa légende."""
    return f'<div class="mt-recap-case">{carte}<div class="mt-recap-gain">{legende}</div></div>'


def grille_recap_html(cases: list[str]) -> str:
    return f'<div class="mt-zone"><div class="mt-grille mt-collection mt-recap">{"".join(cases)}</div></div>'


def _pluriel(n: int, singulier: str, pluriel: str | None = None) -> str:
    return f"{nombre(n)} {singulier if n == 1 else (pluriel or singulier + 's')}"


def _autres(reste: int) -> str:
    return f'<div class="mt-recap-note">… et {_pluriel(reste, "autre", "autres")} dans « Ma collection »</div>' if reste else ""


def attente_html(boosters: BoostersPrets, maintenant: datetime) -> str:
    """« Ce qui vous attend » : boosters horaires prêts et réserve, prochaine recharge, boosters offerts, boosters
    d'écoute gagnés pendant l'absence et prêts (une fois débloqués)."""
    lignes = []
    if boosters.horaires:
        lignes.append(f"{_pluriel(boosters.horaires, 'booster horaire prêt', 'boosters horaires prêts')} "
                      f"(réserve : {nombre(boosters.reserve)})")
    else:
        lignes.append("Aucun booster horaire prêt")
    if boosters.prochain is not None:
        lignes.append(f"Prochaine recharge dans {duree_restante((boosters.prochain - maintenant).total_seconds())}")
    if boosters.offerts:
        lignes.append(_pluriel(boosters.offerts, "booster offert", "boosters offerts"))
    if boosters.reserve_ecoute:
        if boosters.ecoute_gagnes:
            lignes.append(f"🎵 {_pluriel(boosters.ecoute_gagnes, 'booster d’écoute gagné', 'boosters d’écoute gagnés')} "
                          "pendant votre absence")
        lignes.append(f"{_pluriel(boosters.ecoute, 'booster d’écoute prêt', 'boosters d’écoute prêts')} "
                      f"(réserve : {nombre(boosters.reserve_ecoute)})")
    return '<div class="mt-recap-titre">🎁 Ce qui vous attend</div>' + "".join(
        f'<div class="mt-recap-note">{html.escape(l)}</div>' for l in lignes)


def recapitulatif_html(
    recap: Recapitulatif, cases_creees: list[str], cases_progressees: list[str], maintenant: datetime,
    complete: bool = True, reste_creees: int = 0, reste_progressees: int = 0, retour: bool = False,
) -> str:
    """Corps de la fenêtre « Pendant votre absence ». `cases_*` : les cases déjà rendues (les plus marquantes,
    `RECAP_CARTES_MAX` au plus). Fenêtre réduite (`complete` faux) : le message d'import et les boosters.
    `retour` : rien de nouveau depuis la dernière visite ; le dit, puis montre ce qui attend le joueur."""
    blocs = []
    if retour:
        blocs.append('<div class="mt-recap-titre">🎧 Rien de nouveau depuis votre dernière visite</div>'
                     '<div class="mt-recap-note">Écoutez de la musique : vos cartes gagnent des points de maîtrise '
                     'et vos minutes d’écoute vous rapprochent du prochain booster.</div>')
    if recap.probleme_import:
        blocs.append(f'<div class="mt-recap-alerte">{html.escape(recap.probleme_import)}</div>')
    if complete and recap.ecoutes_importees:
        blocs.append(f'<div class="mt-recap-note">🎧 {_pluriel(recap.ecoutes_importees, "écoute importée", "écoutes importées")}</div>')
    if complete and recap.cartes_creees:
        possedees = len(recap.creees_possedees)
        blocs.append(
            f'<div class="mt-recap-titre">✨ {_pluriel(recap.cartes_creees, "carte créée", "cartes créées")} par vos écoutes</div>'
            f'<div class="mt-recap-note">{nombre(possedees)} dans votre collection · '
            f'{nombre(recap.cartes_creees - possedees)} à obtenir</div>{grille_recap_html(cases_creees)}{_autres(reste_creees)}'
        )
    if complete and recap.progressees:
        changent = sum(1 for p in recap.progressees if p.paliers_gagnes)
        detail = f' · {_pluriel(changent, "change", "changent")} de palier' if changent else ""
        blocs.append(
            f'<div class="mt-recap-titre">📈 {_pluriel(len(recap.progressees), "carte a progressé", "cartes ont progressé")}'
            f'{detail}</div>{grille_recap_html(cases_progressees)}{_autres(reste_progressees)}'
        )
    if complete and recap.inconnues_qui_progressent:
        blocs.append(f'<div class="mt-recap-note">🔒 {_pluriel(recap.inconnues_qui_progressent, "carte à obtenir progresse", "cartes à obtenir progressent")}</div>')
    if complete and recap.xp_totale:
        detail = " · ".join(f"{NOMS_SOURCES_XP.get(s, s)} : {nombre(m)}" for s, m in recap.xp.items() if m)
        blocs.append(f'<div class="mt-recap-titre">⭐ +{nombre(recap.xp_totale)} XP</div>'
                     f'<div class="mt-recap-note">{html.escape(detail)}</div>')
    if recap.boosters is not None and (complete or retour or recap.boosters.nouveaux):
        blocs.append(attente_html(recap.boosters, maintenant))
    return f'<div class="mt-recap-defile">{"".join(blocs)}</div>'
