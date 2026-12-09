"""Bandeau du joueur, en haut de tous les écrans : pseudo, niveau, cartes, Vinyles et barre d'XP animée.

Composant Streamlit (st.components.v2) écrit dans le code : HTML, CSS, SVG et JS, sans image externe.
Ligne 1 : pseudo (ouvre l'écran Compte) et niveau à gauche ; cartes différentes et Vinyles à droite.
Ligne 2 : la barre vers le niveau suivant, une onde sonore dont le curseur est une note de musique.

Un gain d'XP fait avancer la barre (en passant de niveau en niveau si besoin) et affiche « +N XP »
au-dessus de la note. Deux origines :
- Python : `donnees["gain"]` quand l'XP lue en base a augmenté depuis le dernier affichage ;
- les cartes du booster : l'événement navigateur « musytaste-xp » envoyé par composant_booster au
  retournement d'une carte, sans attendre Python (l'XP est créditée en base en arrière-plan).
Le bandeau et les cartes sont dans la même page (pas d'iframe) : l'événement passe par `window`.

Animation : l'onde défile et vibre pendant un gain et `DUREES_ANIMATION_MS["calme"]` après, puis
s'aplatit et s'arrête (économie de batterie, lecture tranquille). Rien ne bouge si le système demande
de réduire les animations (prefers-reduced-motion).
"""

from typing import Callable
from urllib.parse import quote

import streamlit as st

from interface import ICONE_VINYLE

# Durées des animations du bandeau, en millisecondes (interface seulement, pas des règles de jeu).
DUREES_ANIMATION_MS = {
    "remplissage": 600,  # la barre avance jusqu'à sa nouvelle position (ou jusqu'au bout avant un niveau)
    "pause_niveau": 250,  # barre pleine : petite pause avant de repartir de zéro au niveau suivant
    "gain": 1400,         # « +N XP » monte au-dessus de la note puis s'efface
    "calme": 4000,        # après le dernier gain, l'onde continue ce temps-là, puis s'aplatit
    "periode_onde": 1200,  # temps pour que l'onde défile d'une longueur d'onde
}

LONGUEUR_ONDE_PX = 24  # une période de l'onde dessinée ci-dessous

# Une période de l'onde (24 × 12 px) : deux demi-arcs quadratiques, assez proches d'une sinusoïde.
# Répétée horizontalement en image de fond ; deux couleurs : partie vide (grise) et partie remplie.
_ONDE = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="12" viewBox="0 0 24 12">'
    '<path d="M0 6 Q6 0 12 6 T24 6" fill="none" stroke="{couleur}" stroke-width="3" stroke-linecap="round"/></svg>'
)
ONDE_VIDE = "url(\"data:image/svg+xml," + quote(_ONDE.format(couleur="rgba(128,128,128,0.45)")) + "\")"
ONDE_PLEINE = "url(\"data:image/svg+xml," + quote(_ONDE.format(couleur="#6c4ee6")) + "\")"

ICONE_PERSONNE = (
    '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="8" r="4" fill="currentColor"/>'
    '<path d="M4 20c0-4 3.6-6 8-6s8 2 8 6" fill="currentColor"/></svg>'
)
# Deux cartes à jouer décalées : la collection.
ICONE_CARTES = (
    '<svg viewBox="0 0 24 24" aria-hidden="true">'
    '<rect x="3" y="5" width="11" height="15" rx="2" fill="none" stroke="currentColor" stroke-width="1.8" '
    'transform="rotate(-10 8.5 12.5)"/>'
    '<rect x="9" y="3.5" width="11" height="15" rx="2" fill="currentColor" opacity="0.85"/></svg>'
)
ICONE_NOTE = (
    '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 4.5 19 2.5v12.2a3 3 0 1 1-2-2.8V6.4l-6 1.3v9a3 3 0 1 1-2-2.8z" '
    'fill="currentColor"/></svg>'
)

# Préfixe « mx- » : le composant n'isole pas ses styles (comme les autres composants de l'app).
CSS = """
/* --mx-amp : amplitude de l'onde (0,6 au calme, 1 pendant un gain). Déclarée avec @property pour
   pouvoir être animée en douceur : l'onde et la note s'aplatissent ensemble. L'écrasement amincit
   aussi le trait : en dessous de 0,6, l'onde au repos devient trop fine pour être vue. */
@property --mx-amp { syntax: "<number>"; inherits: true; initial-value: 0.6; }
.mx-bandeau { --mx-amp: 0.6; --mx-part: 0%; --mx-transition: 0ms; transition: --mx-amp 0.8s ease-out;
  font-size: 0.85rem; line-height: 1.2; user-select: none; -webkit-user-select: none; }
.mx-bandeau.mx-joue { --mx-amp: 1; }
.mx-ligne { display: flex; align-items: center; gap: 8px; white-space: nowrap; min-width: 0; }
.mx-pseudo { display: inline-flex; align-items: center; gap: 4px; min-width: 0; flex-shrink: 1; padding: 0;
  border: none; background: none; color: inherit; font: inherit; font-weight: 600; cursor: pointer; }
.mx-pseudo:focus-visible { outline: 2px solid #d4a017; outline-offset: 2px; border-radius: 4px; }
.mx-pseudo svg { width: 1.15em; height: 1.15em; flex-shrink: 0; opacity: 0.8; }
.mx-nom { overflow: hidden; text-overflow: ellipsis; max-width: 38vw; }
.mx-niveau { font-weight: 700; flex-shrink: 0; display: inline-block; }
.mx-invite { font-size: 0.75rem; opacity: 0.75; overflow: hidden; text-overflow: ellipsis; }
/* Compteurs à droite : ne rétrécissent jamais, le pseudo cède la place. */
.mx-compteurs { margin-left: auto; display: inline-flex; gap: 10px; flex-shrink: 0; }
.mx-compteur { display: inline-flex; align-items: center; gap: 3px; font-weight: 700; font-variant-numeric: tabular-nums; }
.mx-compteur svg { width: 1.15em; height: 1.15em; flex-shrink: 0; }
@keyframes mx-saute { 50% { transform: scale(1.25); color: #b7860b; } }
.mx-gagne { animation: mx-saute 0.6s ease-in-out 2; }
.mx-niveau.mx-monte { animation: mx-saute 0.6s ease-in-out 2; }  /* doré pendant le saut seulement */

/* Ligne 2 : la piste de l'onde (hauteur fixe) et le compteur d'XP du niveau. */
.mx-ligne-xp { display: flex; align-items: center; gap: 8px; margin-top: 10px; }
.mx-piste { position: relative; flex: 1; height: 16px; min-width: 60px; }
.mx-xp { font-size: 0.72rem; opacity: 0.8; font-variant-numeric: tabular-nums; white-space: nowrap; }
/* Deux couches d'onde superposées : la vide sur toute la largeur, la pleine coupée à --mx-part. */
.mx-onde { position: absolute; inset: 0; overflow: hidden; }
.mx-plein { clip-path: inset(0 calc(100% - var(--mx-part)) 0 0);
  transition: clip-path var(--mx-transition) ease-out; }
/* L'amplitude écrase l'onde verticalement ; la vibration la fait légèrement respirer pendant un gain. */
.mx-amplitude, .mx-vibration { position: absolute; inset: 0; }
.mx-amplitude { transform: scaleY(var(--mx-amp)); }
.mx-vibration { animation: mx-vibre 0.45s ease-in-out infinite alternate paused; }
@keyframes mx-vibre { from { transform: scaleY(0.8); } to { transform: scaleY(1.15); } }
/* La vague est plus large que la piste d'une longueur d'onde : elle glisse de cette longueur vers
   la gauche puis recommence, sans raccord visible (motif périodique). transform : rien à redessiner,
   la carte graphique s'en charge, donc peu coûteux sur téléphone. */
.mx-vague { position: absolute; top: 0; bottom: 0; left: 0; right: calc(-1 * LONGUEUR_ONDEpx);
  background: ONDE_VIDE repeat-x 0 50% / LONGUEUR_ONDEpx 12px;
  animation: mx-defile var(--mx-periode) linear infinite paused; }
.mx-plein .mx-vague { background-image: ONDE_PLEINE; }
@keyframes mx-defile { to { transform: translateX(calc(-1 * LONGUEUR_ONDEpx)); } }
.mx-joue .mx-vague, .mx-joue .mx-vibration, .mx-joue .mx-flotte { animation-play-state: running; }

/* Curseur au bout de la partie remplie : la note, et au-dessus le « +N XP ». */
.mx-curseur { position: absolute; top: 0; bottom: 0; left: var(--mx-part); width: 0;
  transition: left var(--mx-transition) ease-out; }
/* La note monte et descend avec la même période que l'onde ; son décalage (--mx-phase, posé par le JS
   selon sa position) la cale sur la crête qui passe sous elle. Hauteur multipliée par --mx-amp. */
.mx-flotte { position: absolute; left: -9px; top: -3px; width: 18px; height: 18px; color: #6c4ee6;
  animation: mx-flotte calc(var(--mx-periode) / 2) ease-in-out var(--mx-phase, 0ms) infinite alternate paused; }
@keyframes mx-flotte {
  from { transform: translateY(calc(var(--mx-amp) * -3px)); }
  to { transform: translateY(calc(var(--mx-amp) * 3px)); }
}
.mx-flotte svg { width: 100%; height: 100%; filter: drop-shadow(0 1px 1px rgba(0, 0, 0, 0.25)); }
.mx-gain { position: absolute; bottom: 100%; left: 0; transform: translateX(-50%); margin-bottom: 2px;
  font-size: 0.72rem; font-weight: 800; color: #6c4ee6; white-space: nowrap; opacity: 0; pointer-events: none; }
.mx-gain.mx-visible { animation: mx-gain var(--mx-duree-gain) ease-out forwards; }
@keyframes mx-gain {
  0% { opacity: 0; transform: translate(-50%, 4px); }
  15% { opacity: 1; transform: translate(-50%, 0); }
  70% { opacity: 1; }
  100% { opacity: 0; transform: translate(-50%, -12px); }
}
@keyframes mx-gain-fondu { 0%, 100% { opacity: 0; } 15%, 70% { opacity: 1; } }

/* Réduire les animations : pas d'onde qui bouge, pas de vibration, la barre change d'un coup,
   le « +N XP » apparaît puis s'efface sans bouger. */
@media (prefers-reduced-motion: reduce) {
  .mx-bandeau { transition: none; }
  .mx-vague, .mx-vibration, .mx-flotte, .mx-gagne, .mx-niveau.mx-monte { animation: none !important; }
  .mx-plein, .mx-curseur { transition: none !important; }
  .mx-gain.mx-visible { animation-name: mx-gain-fondu; }
}
""".replace("LONGUEUR_ONDE", str(LONGUEUR_ONDE_PX)).replace("ONDE_VIDE", ONDE_VIDE).replace("ONDE_PLEINE", ONDE_PLEINE)

JS = """
// État gardé entre deux affichages de la page (Streamlit relance le script, pas le navigateur).
const ETAT = (globalThis.__musytasteBandeau ||= { xp: null, joueur: null, gains: new Set(), file: Promise.resolve(),
                                                  version: 0, calme: null, racine: null, data: null });
const REDUIRE = window.matchMedia("(prefers-reduced-motion: reduce)");
const attendre = (ms) => new Promise((ok) => setTimeout(ok, ms));

function texte(valeur) {
  const div = document.createElement("div");
  div.textContent = String(valeur);
  return div.innerHTML;
}

// Même règle que interface.nombre (espace fine insécable) et interface.nombre_court (« 12,3 k »).
function nombre(n) { return Math.round(n).toLocaleString("fr-FR").replace(/[\\s\\u00a0\\u202f]/g, "\\u202f"); }
function court(n) {
  const decimal = (x) => x.toFixed(1).replace(/\\.0$/, "").replace(".", ",");
  if (n >= 1000000) return `${decimal(n / 1000000)} M`;
  if (n >= 10000) return `${decimal(n / 1000)} k`;
  return nombre(n);
}

// Même calcul que progression.etat_niveau : seuils[i] = XP totale pour atteindre le niveau i + 1.
function etatNiveau(xp, seuils) {
  let niveau = 1;
  while (niveau < seuils.length && xp >= seuils[niveau]) niveau++;
  const debut = seuils[niveau - 1];
  if (niveau === seuils.length) return { niveau, dans: xp - debut, du: 0, part: 1, max: true };
  const du = seuils[niveau] - debut;
  return { niveau, dans: xp - debut, du, part: (xp - debut) / du, max: false };
}

function construire(racine, data, setTriggerValue) {
  const d = data.durees;
  racine.style.setProperty("--mx-periode", `${d.periode_onde}ms`);
  racine.style.setProperty("--mx-duree-gain", `${d.gain}ms`);
  if (data.invite) {
    racine.innerHTML = `
      <div class="mx-ligne">
        <button class="mx-pseudo" type="button" title="Mon compte">${data.icones.personne}<span class="mx-nom">${texte(data.libelle)}</span></button>
        <span class="mx-invite">${texte(data.message)}</span>
      </div>`;
  } else {
    racine.innerHTML = `
      <div class="mx-ligne">
        <button class="mx-pseudo" type="button" title="Paramètres du compte">${data.icones.personne}<span class="mx-nom"></span></button>
        <span class="mx-niveau"></span>
        <span class="mx-compteurs">
          <span class="mx-compteur mx-cartes">${data.icones.cartes}<b></b></span>
          <span class="mx-compteur mx-solde">${data.icones.vinyle}<b></b></span>
        </span>
      </div>
      <div class="mx-ligne-xp">
        <div class="mx-piste" role="progressbar" aria-label="Progression vers le niveau suivant"
             aria-valuemin="0" aria-valuemax="100">
          <div class="mx-onde mx-vide"><div class="mx-amplitude"><div class="mx-vibration"><div class="mx-vague"></div></div></div></div>
          <div class="mx-onde mx-plein"><div class="mx-amplitude"><div class="mx-vibration"><div class="mx-vague"></div></div></div></div>
          <div class="mx-curseur"><span class="mx-gain" aria-live="polite"></span><span class="mx-flotte">${data.icones.note}</span></div>
        </div>
        <span class="mx-xp"></span>
      </div>`;
  }
  racine.querySelector(".mx-pseudo").addEventListener("click", () => setTriggerValue("compte", true));
}

// Place la barre, le niveau et le compteur d'XP pour cette XP totale ; `duree` : temps pour y aller.
function poser(xp, duree) {
  const racine = ETAT.racine, data = ETAT.data;
  if (!racine || !racine.isConnected || data.invite) return;
  const e = etatNiveau(xp, data.seuils);
  racine.style.setProperty("--mx-transition", `${REDUIRE.matches ? 0 : duree}ms`);
  racine.style.setProperty("--mx-part", `${(e.part * 100).toFixed(2)}%`);
  racine.querySelector(".mx-niveau").textContent = `Niv. ${e.niveau}`;
  racine.querySelector(".mx-xp").textContent = e.max ? "MAX" : `${nombre(e.dans)}/${nombre(e.du)}`;
  const piste = racine.querySelector(".mx-piste");
  piste.setAttribute("aria-valuenow", (e.part * 100).toFixed(1));
  piste.title = `${nombre(xp)} XP au total`;
  // Phase de la note : sa position dans la période de l'onde (voir le CSS de .mx-flotte).
  // Le motif monte d'abord : la crête est à un quart de période, d'où le + 0,75.
  const x = e.part * piste.clientWidth;
  const phase = ((x / data.longueur_onde + 0.75) % 1) * data.durees.periode_onde;
  racine.style.setProperty("--mx-phase", `${-phase}ms`);
  return e;
}

// L'onde joue pendant un gain, puis se calme (s'aplatit et s'arrête) un peu plus tard.
function jouer() {
  const racine = ETAT.racine;
  racine.classList.add("mx-joue");
  clearTimeout(ETAT.calme);
  ETAT.calme = setTimeout(() => racine.classList.remove("mx-joue"), ETAT.data.durees.calme);
}

function montrerGain(montant) {
  const etiquette = ETAT.racine.querySelector(".mx-gain");
  etiquette.textContent = `+${nombre(montant)} XP`;
  etiquette.classList.remove("mx-visible");
  void etiquette.offsetWidth;  // relance l'animation même si la précédente n'est pas finie
  etiquette.classList.add("mx-visible");
}

// Fait avancer la barre de `depuis` à `vers`, niveau par niveau. Les gains s'enchaînent dans une file.
function animer(depuis, vers) {
  const version = ETAT.version, d = ETAT.data.durees, seuils = ETAT.data.seuils;
  montrerGain(vers - depuis);
  jouer();
  ETAT.file = ETAT.file.then(async () => {
    let xp = depuis;
    while (!REDUIRE.matches && version === ETAT.version) {
      const e = etatNiveau(xp, seuils);
      const suivant = e.max ? Infinity : seuils[e.niveau];
      if (vers < suivant) break;
      // Montée de niveau : la barre se remplit, puis repart de zéro au niveau suivant.
      ETAT.racine.style.setProperty("--mx-transition", `${d.remplissage}ms`);
      ETAT.racine.style.setProperty("--mx-part", "100%");
      await attendre(d.remplissage + d.pause_niveau);
      if (version !== ETAT.version) return;
      xp = suivant;
      poser(xp, 0);
      const niveau = ETAT.racine.querySelector(".mx-niveau");
      niveau.classList.remove("mx-monte");
      void niveau.offsetWidth;
      niveau.classList.add("mx-monte");
      await attendre(30);  // laisse la barre revenir à zéro avant de repartir
    }
    if (version !== ETAT.version) return;
    poser(vers, d.remplissage);
    await attendre(d.remplissage);
  });
}

function compteurCartes(n) {
  const b = ETAT.racine.querySelector(".mx-cartes b");
  b.textContent = court(n);
  b.parentElement.title = `${nombre(n)} cartes différentes`;
}

// Carte retournée dans le booster : son XP et, si elle est nouvelle, une carte de plus.
function surCarteRetournee(evenement) {
  if (!ETAT.racine || !ETAT.racine.isConnected || ETAT.data.invite || ETAT.xp === null) return;
  const { xp = 0, cartes = 0 } = evenement.detail || {};
  if (cartes) compteurCartes((ETAT.cartes += cartes));
  if (xp > 0) {
    const depuis = ETAT.xp;
    ETAT.xp += xp;
    animer(depuis, ETAT.xp);
  }
}

export default function (composant) {
  const { data, parentElement, setTriggerValue } = composant;
  let racine = parentElement.querySelector(".mx-bandeau");
  const qui = data.invite ? `invite:${data.libelle}` : data.joueur;
  if (!racine || racine.dataset.qui !== qui) {
    racine = racine || parentElement.appendChild(document.createElement("div"));
    racine.className = "mx-bandeau";
    racine.dataset.qui = qui;
    construire(racine, data, setTriggerValue);
    if (ETAT.joueur !== qui) { ETAT.xp = null; ETAT.version++; }
    ETAT.joueur = qui;
  }
  ETAT.racine = racine;
  ETAT.data = data;
  if (!globalThis.__musytasteEcouteXp) {
    globalThis.__musytasteEcouteXp = true;
    window.addEventListener("musytaste-xp", surCarteRetournee);
  }
  if (data.invite) return;

  racine.querySelector(".mx-nom").textContent = data.pseudo;
  ETAT.cartes = data.cartes;
  compteurCartes(data.cartes);
  const solde = racine.querySelector(".mx-solde");
  solde.querySelector("b").textContent = data.vinyles_texte;
  solde.title = `${nombre(data.vinyles)} Vinyles`;
  if (data.vinyles_gagnes) { solde.classList.remove("mx-gagne"); void solde.offsetWidth; solde.classList.add("mx-gagne"); }

  // `gain` : Python a vu l'XP monter depuis le dernier affichage. Son identifiant évite de le rejouer.
  const gain = data.gain && !ETAT.gains.has(data.gain.id) ? data.gain : null;
  if (gain) ETAT.gains.add(gain.id);
  const depuis = ETAT.xp ?? (gain ? gain.depuis : data.xp);
  if (ETAT.xp === null || racine.style.getPropertyValue("--mx-part") === "") poser(depuis, 0);
  if (depuis < data.xp) {
    // XP gagnée ailleurs que dans les cartes (booster du jour, outil de test, palier après un import…).
    ETAT.xp = data.xp;
    animer(depuis, data.xp);
  } else if (depuis !== data.xp) {
    // Baisse (outil de test) ou XP montrée d'avance par les cartes mais pas encore créditée : on suit la base.
    ETAT.version++;
    ETAT.xp = data.xp;
    poser(data.xp, 0);
  } else {
    ETAT.xp = data.xp;
  }
}
"""

_bandeau = st.components.v2.component("musytaste_bandeau", css=CSS, js=JS, isolate_styles=False)


def afficher(donnees: dict, au_toucher_pseudo: Callable[[], None]) -> None:
    """Le bandeau ; `donnees` vient de interface.donnees_bandeau. Toucher le pseudo appelle `au_toucher_pseudo`
    (avant que la page soit réaffichée, comme le rappel d'un bouton)."""
    _bandeau(
        data={
            **donnees,
            "durees": DUREES_ANIMATION_MS,
            "longueur_onde": LONGUEUR_ONDE_PX,
            "icones": {"personne": ICONE_PERSONNE, "cartes": ICONE_CARTES, "vinyle": ICONE_VINYLE, "note": ICONE_NOTE},
        },
        key="bandeau",
        on_compte_change=au_toucher_pseudo,
    )
