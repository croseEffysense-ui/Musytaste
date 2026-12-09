"""Affichage des cartes en HTML : grille à 3 colonnes (booster), grille de collection à 4 ou 8 colonnes
et icônes provisoires.

Sans dépendance à Streamlit : `app.py` injecte STYLE une fois, puis affiche le HTML de `grille_html`.
"""

import html
from collections.abc import Callable
from datetime import datetime
from urllib.parse import quote
from zoneinfo import ZoneInfo

from musytaste.catalogue import Carte, Entite
from musytaste.maitrise import Maitrise
from musytaste.progression import EtatNiveau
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
# st.html retire les <svg> : dans le bandeau, la même icône est une image de fond en « data: » (écrite ici, pas
# téléchargée).
ICONE_VINYLE_CSS = "url(\"data:image/svg+xml," + quote(
    ICONE_VINYLE.replace('class="mt-vinyle" ', 'xmlns="http://www.w3.org/2000/svg" ')
) + "\")"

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
/* Carte étroite : on garde icône, nom et artiste ; album, rareté écrite et nom du palier passent
   dans la fiche au toucher. */
@container (max-width: 719px) {
  .mt-collection .mt-icone { width: 26px; height: 26px; }
  .mt-collection .mt-nom { font-size: 0.68rem; }
  .mt-collection .mt-lien { font-size: 0.6rem; }
  .mt-collection .mt-lien-album, .mt-collection .mt-rarete, .mt-collection .mt-palier-nom { display: none; }
  .mt-collection .mt-badge { font-size: 0.6rem; }
}
@container (min-width: 720px) {
  .mt-grille.mt-collection { grid-template-columns: repeat(8, minmax(0, 1fr)); gap: 10px; }
}
/* Bandeau du joueur, au-dessus de la navigation : une seule ligne à toutes les largeurs.
   `.st-key-bandeau` est le conteneur horizontal, `.st-key-bandeau_pseudo` le bouton du pseudo. */
.st-key-bandeau { flex-wrap: nowrap; gap: 0.6rem; min-height: 0; }
.st-key-bandeau_pseudo { flex-shrink: 1; min-width: 0; }
.st-key-bandeau_pseudo button { min-height: 0; padding: 0; max-width: 100%; }
.st-key-bandeau_pseudo button p { font-weight: 600; font-size: 0.85rem; max-width: 7.5rem;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.mt-bandeau { display: flex; align-items: center; gap: 8px; font-size: 0.8rem; line-height: 1.2; white-space: nowrap; }
.mt-niveau { font-weight: 700; display: inline-block; }
.mt-barre { flex: 1; min-width: 40px; height: 6px; border-radius: 3px; background: rgba(128, 128, 128, 0.25); overflow: hidden; }
.mt-barre > span { display: block; height: 100%; border-radius: 3px; background: #3b7ddd; }
.mt-xp { font-size: 0.72rem; opacity: 0.8; font-variant-numeric: tabular-nums; }
.mt-xp-unite { display: none; }
/* Solde de Vinyles : ne rétrécit jamais, le pseudo et la barre cèdent la place. */
.mt-solde { display: inline-flex; align-items: center; gap: 3px; flex-shrink: 0; font-weight: 700;
  font-variant-numeric: tabular-nums; }
.mt-vinyle { width: 1.15em; height: 1.15em; flex-shrink: 0; }
.mt-solde .mt-vinyle { display: inline-block; background: ICONE_VINYLE_CSS center / contain no-repeat; }
@keyframes mt-gagne { 50% { transform: scale(1.25); color: #b7860b; } }
.mt-solde.mt-gagne { animation: mt-gagne 0.6s ease-in-out 2; }
/* Carte des Vinyles du booster : total, puis une ligne par origine (nom tronqué, montant à droite). */
.mt-carte-vinyles .mt-vinyle { width: 30px; height: 30px; }
.mt-vinyles-total { font-weight: 800; font-size: 1.1rem; margin-top: 4px; }
.mt-vinyles-lignes { width: 100%; margin-top: 4px; display: flex; flex-direction: column; gap: 1px; }
.mt-vinyles-titre { font-size: 0.6rem; font-weight: 700; text-transform: uppercase; opacity: 0.7; margin-top: 3px; }
.mt-vinyles-ligne { display: flex; gap: 4px; font-size: 0.68rem; text-align: left; }
.mt-vinyles-ligne span { flex: 1; min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.mt-vinyles-ligne b { flex-shrink: 0; font-variant-numeric: tabular-nums; }
.mt-invite { font-size: 0.75rem; opacity: 0.75; overflow: hidden; text-overflow: ellipsis; }
/* Montée de niveau : le niveau grossit deux fois, en doré. */
@keyframes mt-monte { 50% { transform: scale(1.3); } }
.mt-niveau.mt-monte { color: #b7860b; animation: mt-monte 0.6s ease-in-out 2; }
/* Téléphone étroit : pseudo et barre plus courts, pour que le solde de Vinyles tienne sur la ligne. */
@media (max-width: 399px) {
  .st-key-bandeau_pseudo button p { max-width: 6rem; }
  .mt-bandeau { gap: 6px; }
  .mt-barre { min-width: 28px; }
}
@media (min-width: 640px) {
  .st-key-bandeau_pseudo button p { max-width: 16rem; }
  .mt-bandeau { font-size: 0.85rem; }
  .mt-xp-unite { display: inline; }
}
/* Composants invisibles qui lisent et écrivent le cookie de session : aucune place à l'écran. */
.st-key-cookie_lecture, .st-key-cookie_ecriture { display: none; }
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
</style>""".replace("ICONE_VINYLE_CSS", ICONE_VINYLE_CSS)


def icone_svg(categorie: str, classe: str = "mt-icone") -> str:
    forme = FORMES.get(categorie, FORME_PAR_DEFAUT)
    return f'<svg class="{classe}" viewBox="0 0 24 24" aria-hidden="true">{forme}</svg>'


def liens(carte: Carte) -> list[tuple[str, str]]:
    """(catégorie, nom) des éléments liés : album puis artiste pour un morceau, artiste pour un album."""
    return [(cat, nom) for cat, nom in (("album", carte.album), ("artiste", carte.sous_titre)) if nom]


def comment_gagner(categorie: str, reglages: dict) -> str:
    """Comment une carte gagne des points de maîtrise, avec les chiffres des réglages."""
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
    plafond = PALIERS[conf["pre_maitrise_plafond"]]
    avant = f"Les points gagnés avant d'avoir la carte sont gardés ({plafond} au maximum)."
    return f"{textes.get(categorie, '')} {avant}".strip()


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


def carte_html(
    carte: Carte, possedee: bool = True, premier: bool = False, exemplaires: int = 1, maitrise: Maitrise | None = None
) -> str:
    """Une carte ; grisée si le joueur ne la possède pas encore."""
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
        f'<div class="mt-rarete" style="color:{couleur}">{LIBELLES[carte.rarete]}</div>{badges}</div>'
    )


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


def solde_html(vinyles: int, gagne: bool = False) -> str:
    """Solde de Vinyles du bandeau ; `gagne` : il vient d'augmenter (courte animation)."""
    classe = "mt-solde mt-gagne" if gagne else "mt-solde"
    return (
        f'<span class="{classe}" title="{nombre(vinyles)} Vinyles" aria-label="{nombre(vinyles)} Vinyles">'
        f'<span class="mt-vinyle" aria-hidden="true"></span>{nombre_court(vinyles)}</span>'
    )


def bandeau_html(etat: EtatNiveau | None, monte: bool = False, vinyles: int | None = None, gagne: bool = False) -> str:
    """Niveau, barre de progression et solde de Vinyles du bandeau ; `None` pour un visiteur sans compte.
    `monte` : le joueur vient de monter de niveau ; `gagne` : il vient de gagner des Vinyles (courtes animations)."""
    if etat is None:
        return '<div class="mt-bandeau"><span class="mt-invite">Connectez-vous pour gagner de l\'XP</span></div>'
    pct = round(etat.part * 100, 1)
    if etat.est_max:
        xp = "MAX"
    else:
        xp = f"{nombre(etat.xp_dans_niveau)}/{nombre(etat.xp_du_niveau)}<span class=\"mt-xp-unite\"> XP</span>"
    classe = "mt-niveau mt-monte" if monte else "mt-niveau"
    return (
        f'<div class="mt-bandeau" title="{nombre(etat.xp_totale)} XP au total">'
        f'<span class="{classe}">Niv. {etat.niveau}</span>'
        f'<span class="mt-barre" role="progressbar" aria-label="Progression vers le niveau suivant" '
        f'aria-valuenow="{pct}" aria-valuemin="0" aria-valuemax="100"><span style="width: {pct}%"></span></span>'
        f'<span class="mt-xp">{xp}</span>'
        f'{"" if vinyles is None else solde_html(vinyles, gagne)}</div>'
    )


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
