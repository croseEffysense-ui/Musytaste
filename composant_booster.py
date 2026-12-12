"""Booster à ouvrir en glissant le doigt, puis cartes à retourner une à une.

Composant Streamlit (st.components.v2) écrit dans le code : HTML, CSS et JS, sans image ni fichier externe.
Le geste ne fait qu'envoyer un signal à Python : le tirage et la limite d'un booster par créneau de recharge
restent dans `musytaste/`.

Quatre états, choisis par `app.py` :
- « choix » : les deux boosters horaires côte à côte (même sur téléphone) ; un toucher en choisit un ;
- « ferme » : le paquet scellé, à déchirer en glissant le long des pointillés ;
- « ouvert » : les cartes face cachée, un toucher retourne une carte, ⏭️ les retourne toutes d'un coup ;
  la dernière peut être la carte des Vinyles gagnés, avec son propre dos. Une carte peut résister
  (section 4.5 : nombre de taps tiré par Python à l'ouverture) : chaque tap qui échoue la secoue, la
  fissure et la fait luire un peu plus, sans trahir sa rareté ; l'avance rapide ignore les taps. Chaque retournement envoie
  à Python la liste des cartes retournées (pour créditer leur XP mise de côté à l'ouverture) et
  prévient le bandeau (composant_bandeau, événement « musytaste-xp ») pour qu'il anime l'XP tout de suite ;
- « vide » : le paquet déjà ouvert et le compte à rebours jusqu'au prochain booster.

Chaque paquet a un thème (couleur) et des stickers collés sur son emballage, dessinés ici à partir des
données de `musytaste.stickers` : forme selon le type, icône du type, nom, couleur de la rareté, rotation.
"""

import streamlit as st

from interface import COULEURS, icone_svg
from musytaste.stickers import Sticker

# Dos des cartes (section 2.3) : égaliseur sur fond nuit, le même pour toutes les raretés.
# Le fond est étiré à la taille de la carte ; les barres et le nom gardent leurs proportions (SVG imbriqué).
_BARRES = "".join(
    f'<rect x="{x}" y="{y}" width="8" height="{95 - y}" rx="2"/>'
    for x, y in ((13, 70), (24, 52), (35, 38), (46, 58), (57, 44), (68, 64), (79, 54))
)
DOS_CARTE = (
    '<svg class="mb-motif" viewBox="0 0 100 140" preserveAspectRatio="none" aria-hidden="true">'
    '<defs><linearGradient id="mb-eq-fond" x1="0" y1="0" x2="0" y2="1">'
    '<stop offset="0" stop-color="#120d2a"/><stop offset="1" stop-color="#2a1360"/></linearGradient>'
    '<linearGradient id="mb-eq-barre" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="#1fb5a8"/>'
    '<stop offset=".55" stop-color="#2f6fd6"/><stop offset="1" stop-color="#b05be6"/></linearGradient></defs>'
    '<rect width="100" height="140" fill="url(#mb-eq-fond)"/>'
    '<g fill="#fff" fill-opacity=".05">'
    + "".join(f'<rect y="{y}" width="100" height=".6"/>' for y in (20, 40, 60, 80, 100, 120))
    + '</g><svg width="100" height="140" viewBox="0 0 100 140" preserveAspectRatio="xMidYMid meet">'
    f'<g fill="url(#mb-eq-barre)">{_BARRES}</g>'
    f'<g fill="url(#mb-eq-barre)" opacity=".18" transform="translate(0 190) scale(1 -1)">{_BARRES}</g>'
    '<text x="50" y="22" text-anchor="middle" font-size="5" letter-spacing="1.2" fill="#fff" fill-opacity=".55"'
    ' font-family="system-ui, sans-serif">● REC</text>'
    '<text x="50" y="124" text-anchor="middle" font-size="7.5" letter-spacing="2" fill="#fff" font-weight="700"'
    ' font-family="system-ui, sans-serif">MUSYTASTE</text></svg></svg>'
)

# Préfixe « mb- » : le composant n'isole pas ses styles (la face des cartes reprend ceux de interface.py).
CSS = """
.mb-scene { display: flex; flex-direction: column; align-items: center; gap: 10px; padding: 6px 0 4px; }
.mb-aide { font-size: 0.85rem; opacity: 0.75; text-align: center; }

/* Le paquet : un haut détachable (16 % de la hauteur) au-dessus du corps. */
.mb-paquet { position: relative; width: min(210px, 60vw); aspect-ratio: 5 / 7; user-select: none;
  -webkit-user-select: none; cursor: grab; outline: none; filter: drop-shadow(0 8px 16px rgba(0, 0, 0, 0.35));
  touch-action: pan-y; /* le glissement horizontal est pour nous, le défilement vertical reste à la page */ }
.mb-paquet:focus-visible { outline: 3px solid #d4a017; outline-offset: 4px; border-radius: 12px; }
.mb-haut, .mb-corps { position: absolute; left: 0; right: 0; overflow: hidden;
  background: linear-gradient(160deg, #5b2bd6 0%, #2f6fd6 55%, #1fb5a8 100%); }
.mb-haut { top: 0; height: 16%; border-radius: 10px 10px 2px 2px; background-size: 100% 625%;
  transform-origin: 100% 100%; transition: transform 0.25s, opacity 0.25s; }
.mb-corps { top: 16%; bottom: 0; border-radius: 2px 2px 10px 10px; background-size: 100% 119%;
  background-position: bottom; color: #fff; display: flex; flex-direction: column; align-items: center;
  justify-content: center; gap: 4px; text-align: center; }
/* Bords sertis du sachet : fines rayures en haut du paquet et en bas du corps. */
.mb-haut::before, .mb-corps::before { content: ""; position: absolute; left: 0; right: 0; height: 8px;
  background: repeating-linear-gradient(90deg, rgba(255, 255, 255, 0.28) 0 2px, transparent 2px 6px); }
.mb-haut::before { top: 0; }
.mb-corps::before { bottom: 0; }
/* Reflet métallisé qui traverse le paquet. */
.mb-corps::after { content: ""; position: absolute; inset: 0; pointer-events: none;
  background: linear-gradient(115deg, transparent 35%, rgba(255, 255, 255, 0.3) 50%, transparent 65%);
  background-size: 250% 100%; animation: mb-reflet 3.5s ease-in-out infinite; }
@keyframes mb-reflet { from { background-position: 150% 0; } to { background-position: -100% 0; } }
.mb-logo { font-size: 2.6rem; line-height: 1; }
.mb-titre { font-weight: 800; letter-spacing: 0.12em; font-size: 1rem; }
.mb-sous-titre { font-size: 0.8rem; opacity: 0.9; }
.mb-nombre { margin-top: 6px; font-size: 0.7rem; font-weight: 700; padding: 2px 10px; border-radius: 99px;
  background: rgba(255, 255, 255, 0.2); }
/* Ligne de découpe : pointillés, et trait lumineux qui suit le doigt. */
.mb-decoupe { position: absolute; left: 3%; right: 3%; top: 16%; z-index: 2; border-top: 2px dashed rgba(255, 255, 255, 0.85); }
.mb-progression { height: 3px; margin-top: -2.5px; width: 0; background: #fff; box-shadow: 0 0 8px #fff; }
.mb-actif .mb-haut { transition: none; }
.mb-ouvert .mb-haut { transform: translate(70%, -90%) rotate(28deg) !important; opacity: 0; transition: transform 0.45s, opacity 0.45s; }
.mb-ouvert .mb-decoupe { opacity: 0; transition: opacity 0.2s; }
.mb-ouvert .mb-corps { animation: mb-secousse 0.35s; }
@keyframes mb-secousse { 30% { transform: rotate(-2deg); } 60% { transform: rotate(2deg); } }
/* Paquet déjà ouvert : sans son haut, grisé, sans reflet. */
.mb-vide { cursor: default; filter: grayscale(1) opacity(0.5); }
.mb-vide .mb-corps::after { display: none; }

/* Thèmes : seul le dégradé change (taille et position restent celles de .mb-haut et .mb-corps, pour que
   le haut détaché prolonge le corps). « commun » et « demo » gardent le dégradé d'origine ; « ecoute » : booster d'écoute. */
.mb-theme-mon_catalogue .mb-haut, .mb-theme-mon_catalogue .mb-corps {
  background-image: linear-gradient(160deg, #b8195a 0%, #e0582a 55%, #f0a41c 100%); }
.mb-theme-ecoute .mb-haut, .mb-theme-ecoute .mb-corps {
  background-image: linear-gradient(160deg, #0b6e4f 0%, #12a27a 55%, #7bd389 100%); }

/* Stickers : posés en absolu sur le corps, sous le reflet (.mb-corps::after, dessiné après eux).
   Un liseré blanc (bordure) découpe l'autocollant ; l'anneau intérieur (ombre « inset ») prend la
   couleur de la rareté (--c) ; --r est l'inclinaison propre à chaque sticker. */
.mb-sticker { position: absolute; display: inline-flex; align-items: center; gap: 3px; max-width: 46%;
  box-sizing: border-box; padding: 2px 7px 2px 4px; font-size: 0.62rem; font-weight: 700; line-height: 1.3;
  color: #1d1d1f; background: #fffdf7; border: 2px solid #fff; transform: rotate(var(--r));
  box-shadow: inset 0 0 0 1.5px var(--c), 0 2px 4px rgba(0, 0, 0, 0.35); }
.mb-sticker svg { width: 1.2em; height: 1.2em; flex: none; color: var(--c); fill: currentColor; }
.mb-sticker-nom { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
/* Une forme par type : rond (artiste), carré (album), étiquette aux coins alternés (morceau). */
.mb-sticker-artiste { border-radius: 999px; }
.mb-sticker-album { border-radius: 3px; }
.mb-sticker-morceau { border-radius: 9px 2px 9px 2px; }
/* Carte « à obtenir » : nom caché, fond rayé comme dans la collection. */
.mb-sticker-masque { background: repeating-linear-gradient(135deg, #fffdf7 0 4px, #ece8df 4px 8px); }

/* Choix des deux boosters horaires : côte à côte, même sur téléphone (flex, pas de colonnes Streamlit). */
.mb-choix { display: flex; justify-content: center; align-items: flex-start; gap: 12px; width: 100%; }
.mb-option { flex: 1 1 0; max-width: 200px; display: flex; flex-direction: column; align-items: center; gap: 6px;
  padding: 4px; border: 0; background: none; color: inherit; font: inherit; cursor: pointer;
  -webkit-tap-highlight-color: transparent; }
.mb-option:focus-visible { outline: 3px solid #d4a017; outline-offset: 2px; border-radius: 12px; }
.mb-option:disabled { cursor: default; }
.mb-option:disabled .mb-paquet { filter: grayscale(1) opacity(0.5); }
.mb-option-nombre { font-weight: 700; font-size: 0.9rem; }
.mb-option-raison { font-size: 0.75rem; opacity: 0.8; text-align: center; }
/* Paquet réduit du choix : textes plus petits, pour laisser la place aux stickers en haut et en bas. */
.mb-mini { width: 100%; cursor: inherit; }
.mb-mini .mb-logo { font-size: 1.6rem; }
.mb-mini .mb-titre { font-size: 0.72rem; }
.mb-mini .mb-sous-titre { font-size: 0.68rem; font-weight: 700; }
.mb-mini .mb-sticker { font-size: 0.55rem; }

/* Cartes face cachée : dos et face superposés dans la même case de grille, retournés en 3D. */
.mb-entete { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; }
.mb-tout { font: inherit; font-size: 0.85rem; padding: 4px 10px; border-radius: 8px; cursor: pointer;
  border: 1px solid rgba(128, 128, 128, 0.5); background: transparent; color: inherit; }
/* minmax(0, 1fr) : sans colonne déclarée, la grille prendrait une colonne « auto », élargie jusqu'au texte
   le plus long qui ne passe pas à la ligne (album, artiste, phare, nom d'un doublon) ; la carte
   déborderait alors de sa case au lieu de tronquer ce texte comme dans la collection. */
.mb-carte { display: grid; grid-template-columns: minmax(0, 1fr); perspective: 700px; cursor: pointer; -webkit-tap-highlight-color: transparent; outline: none; }
.mb-carte > div { grid-area: 1 / 1; backface-visibility: hidden; -webkit-backface-visibility: hidden; transition: transform 0.5s; }
.mb-face { transform: rotateY(180deg); }
.mb-face .mt-carte { height: 100%; box-sizing: border-box; }
.mb-revelee { cursor: default; }
.mb-revelee .mb-face { transform: rotateY(0deg); }
.mb-revelee .mb-dos { transform: rotateY(-180deg); }
.mb-dos { border-radius: 12px; border: 3px solid rgba(255, 255, 255, 0.55); display: flex; align-items: center;
  justify-content: center; font-size: 2rem; background: linear-gradient(160deg, #5b2bd6 0%, #2f6fd6 55%, #1fb5a8 100%); }
.mb-dos svg { width: 2.2rem; height: 2.2rem; }
/* « .mb-dos » en plus, comme pour les fissures : le dessin du dos couvre toute la carte. */
.mb-dos .mb-motif { position: absolute; inset: 0; width: 100%; height: 100%; border-radius: 9px; }
.mb-carte:focus-visible .mb-dos { outline: 3px solid #d4a017; outline-offset: 2px; }

/* Carte qui résiste (section 4.5). --coups : taps déjà faits sans la retourner (posé par le JS).
   La lueur est la même pour toutes les raretés (blanc doré) : seule son intensité grandit. */
.mb-dos { position: relative; }
.mb-carte[data-coups] .mb-dos {
  --lueur: min(var(--coups), 5);
  box-shadow: 0 0 calc(var(--lueur) * 7px - 7px) calc(var(--lueur) * 2px - 2px) rgba(255, 226, 150, calc(var(--lueur) * 0.18)); }
/* À partir du 3e tap raté, la lueur pulse. */
.mb-carte[data-coups="3"] .mb-dos, .mb-carte[data-coups="4"] .mb-dos, .mb-carte[data-plus] .mb-dos {
  animation: mb-pulsation 0.9s ease-in-out infinite; }
@keyframes mb-pulsation { 50% { filter: brightness(1.25); } }
/* Fissures : tracés SVG cachés, un de plus à chaque tap raté (classe mb-visible posée par le JS). */
/* « .mb-dos » en plus : sinon la taille de l'icône du dos (.mb-dos svg) s'appliquerait aux fissures. */
.mb-dos .mb-fissures { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; }
.mb-fissures path { fill: none; stroke: rgba(255, 255, 255, 0.92); stroke-width: 2.2; stroke-linecap: round;
  stroke-linejoin: round; vector-effect: non-scaling-stroke; filter: drop-shadow(0 0 1.5px rgba(0, 0, 0, 0.9));
  opacity: 0; transition: opacity 0.15s; }
.mb-fissures path.mb-visible { opacity: 1; }
/* Secousse : --force grandit à chaque tap raté. Relancée par le JS (classe retirée puis remise). */
.mb-secoue { animation: mb-resiste 0.38s; }
@keyframes mb-resiste {
  20% { transform: translateX(calc(var(--force) * -3px)) rotate(calc(var(--force) * -1.5deg)); }
  45% { transform: translateX(calc(var(--force) * 3px)) rotate(calc(var(--force) * 1.5deg)); }
  70% { transform: translateX(calc(var(--force) * -1.5px)); } }
/* Retournement d'une carte qui a résisté : bref éclat de la couleur de sa rareté (--eclat), seulement là. */
.mb-eclat .mb-face { animation: mb-eclat 0.9s ease-out; }
@keyframes mb-eclat { 0% { box-shadow: 0 0 0 0 var(--eclat); } 35% { box-shadow: 0 0 22px 8px var(--eclat); }
  100% { box-shadow: 0 0 0 0 transparent; } }
@media (prefers-reduced-motion: reduce) {
  .mb-secoue, .mb-carte[data-coups] .mb-dos, .mb-eclat .mb-face { animation: none; } }
"""

JS = """
const SEUIL = 0.7;  // part de la largeur à parcourir pour déchirer le paquet
// Cartes déjà retournées, par booster : gardées si Streamlit réaffiche la page.
const revelees = (globalThis.__musytasteRevelees ||= {});
// Taps déjà faits sur les cartes qui résistent, par booster puis par position : gardés de même
// (pas en base : un rechargement de page ne réaffiche pas le booster).
const coupsFaits = (globalThis.__musytasteCoups ||= {});
// Fissures du dos, dans l'ordre où elles apparaissent (repère 100 × 140, étiré à la taille de la carte).
const FISSURES = [
  "M50 0 L46 20 L55 33 L47 52 M55 33 L66 38",
  "M100 58 L82 63 L73 79 L58 81 M73 79 L76 92",
  "M0 96 L17 90 L28 105 L45 100 M28 105 L24 118",
  "M62 140 L57 121 L65 108 L54 90 L47 52",
];

function texte(valeur) {
  const div = document.createElement("div");
  div.textContent = String(valeur);
  return div.innerHTML;
}

// Emplacements des stickers sur le corps du paquet (gauche %, haut %) : coins d'abord, puis bords,
// pour laisser lisibles le logo et le titre au centre.
const PLACES = [[4, 4], [52, 8], [5, 83], [50, 80], [2, 44], [62, 48]];

function stickersHtml(stickers) {
  return (stickers || []).slice(0, PLACES.length).map((s, i) => `
    <span class="mb-sticker mb-sticker-${texte(s.categorie)}${s.masque ? " mb-sticker-masque" : ""}" aria-hidden="true"
          style="--r: ${Number(s.rotation) || 0}deg; --c: ${texte(s.couleur)}; left: ${PLACES[i][0]}%; top: ${PLACES[i][1]}%">
      ${s.icone}<span class="mb-sticker-nom">${texte(s.nom)}</span>
    </span>`).join("");
}

// Le corps du paquet : stickers, logo, titre ; `nombre` est omis dans le choix (écrit sous le paquet).
function corpsHtml(data, nombre) {
  return `
    <div class="mb-corps">
      ${stickersHtml(data.stickers)}
      <div class="mb-logo">${texte(data.logo || "🎴")}</div>
      <div class="mb-titre">MUSYTASTE</div>
      <div class="mb-sous-titre">${texte(data.titre)}</div>
      ${nombre ? `<div class="mb-nombre">${texte(data.nombre)} cartes</div>` : ""}
    </div>`;
}

function choix(racine, data, setTriggerValue) {
  racine.innerHTML = `
    <div class="mb-scene">
      <div class="mb-aide">Choisissez votre booster horaire : l'autre attendra la prochaine recharge.</div>
      <div class="mb-choix">${data.options.map((o, i) => `
        <button class="mb-option" type="button" data-i="${i}" ${o.disponible ? "" : "disabled"}
                aria-label="${texte(`${o.titre}, ${o.nombre} cartes${o.disponible ? "" : `, indisponible : ${o.raison}`}`)}">
          <div class="mb-paquet mb-mini mb-theme-${texte(o.theme)}" aria-hidden="true">
            <div class="mb-haut"></div>
            ${corpsHtml(o, false)}
          </div>
          <span class="mb-option-nombre">${texte(o.nombre)} cartes</span>
          ${o.disponible ? "" : `<span class="mb-option-raison">${texte(o.raison)}</span>`}
        </button>`).join("")}
      </div>
    </div>`;
  racine.querySelectorAll(".mb-option:not(:disabled)").forEach((bouton) => {
    bouton.addEventListener("click", () => setTriggerValue("choisi", data.options[Number(bouton.dataset.i)].type));
  });
}

function paquetFerme(racine, data, setTriggerValue) {
  racine.innerHTML = `
    <div class="mb-scene">
      <div class="mb-paquet mb-theme-${texte(data.theme || "")}" role="button" tabindex="0" aria-label="Ouvrir le booster : glissez le long des pointillés">
        <div class="mb-haut"></div>
        <div class="mb-decoupe"><div class="mb-progression"></div></div>
        ${corpsHtml(data, true)}
      </div>
      <div class="mb-aide">Glissez le long des pointillés →</div>
    </div>`;
  const paquet = racine.querySelector(".mb-paquet");
  const haut = racine.querySelector(".mb-haut");
  const trait = racine.querySelector(".mb-progression");
  let depart = null, largeur = 1, fini = false;

  const suivre = (p) => {
    trait.style.width = `${p * 100}%`;
    haut.style.transform = `rotate(${-p * 8}deg) translateY(${-p * 6}px)`;
  };
  const avancement = (e) => Math.min(1, Math.max(0, (e.clientX - depart) / largeur));
  const ouvrir = () => {
    if (fini) return;
    fini = true;
    suivre(1);
    paquet.classList.add("mb-ouvert");
    setTimeout(() => setTriggerValue("ouvert", true), 450);  // laisse le haut s'envoler
  };

  paquet.addEventListener("pointerdown", (e) => {
    if (fini) return;
    depart = e.clientX;
    largeur = paquet.getBoundingClientRect().width;
    paquet.setPointerCapture(e.pointerId);
    paquet.classList.add("mb-actif");
  });
  paquet.addEventListener("pointermove", (e) => { if (depart !== null) suivre(avancement(e)); });
  const relacher = (e, annule) => {
    if (depart === null) return;
    const p = annule ? 0 : avancement(e);
    depart = null;
    paquet.classList.remove("mb-actif");
    if (p >= SEUIL) ouvrir(); else suivre(0);
  };
  paquet.addEventListener("pointerup", (e) => relacher(e, false));
  paquet.addEventListener("pointercancel", (e) => relacher(e, true));
  paquet.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); ouvrir(); }
  });
}

function duree(secondes) {
  if (secondes < 60) return "moins d'une minute";
  const h = Math.floor(secondes / 3600), min = Math.floor((secondes % 3600) / 60);
  return h ? `${h} h ${String(min).padStart(2, "0")}` : `${min} min`;
}

function paquetVide(racine, data, setTriggerValue) {
  racine.innerHTML = `
    <div class="mb-scene">
      <div class="mb-paquet mb-vide mb-theme-${texte(data.theme || "")}" aria-hidden="true">
        <div class="mb-corps">
          <div class="mb-logo">${texte(data.logo || "🎴")}</div>
          <div class="mb-titre">MUSYTASTE</div>
          <div class="mb-sous-titre">Déjà ouvert</div>
        </div>
      </div>
      ${data.choix ? `<div class="mb-aide">Booster horaire : <b>${texte(data.choix)}</b></div>` : ""}
      <div class="mb-aide">Prochain booster dans <b class="mb-compte"></b></div>
    </div>`;
  const compte = racine.querySelector(".mb-compte");
  const fin = Date.now() + data.secondes * 1000;
  const minuteur = setInterval(() => maj(), 15000);
  function maj() {
    if (!compte.isConnected) return clearInterval(minuteur);
    const reste = Math.round((fin - Date.now()) / 1000);
    if (reste <= 0) {
      clearInterval(minuteur);
      compte.textContent = "un instant…";
      setTriggerValue("disponible", true);  // Python réaffiche l'écran avec le nouveau paquet
      return;
    }
    compte.textContent = duree(reste);
  }
  maj();
}

function cartesARetourner(racine, data, setStateValue) {
  const vues = (revelees[data.booster_id] ||= []);
  const coups = (coupsFaits[data.booster_id] ||= {});
  const fissures = `<svg class="mb-fissures" viewBox="0 0 100 140" preserveAspectRatio="none">${
    FISSURES.map((d) => `<path d="${d}"/>`).join("")}</svg>`;
  racine.innerHTML = `
    <div class="mb-entete">
      <span class="mb-aide">Touchez une carte pour la retourner : certaines résistent</span>
      <button class="mb-tout" type="button">⏭️ Tout révéler</button>
    </div>
    <div class="mt-grille">${data.cartes.map((carte, i) => `
      <div class="mb-carte${vues.includes(i) ? " mb-revelee" : ""}" data-i="${i}" role="button" tabindex="0"
           aria-label="${texte((data.libelles || [])[i] || `Retourner la carte ${i + 1}`)}">
        <div class="mb-dos" aria-hidden="true">${(data.dos || [])[i] || data.dos_defaut}${fissures}</div>
        <div class="mb-face">${carte}</div>
      </div>`).join("")}
    </div>`;
  const entete = racine.querySelector(".mb-entete");
  const tout = racine.querySelector(".mb-tout");
  const cachees = () => [...racine.querySelectorAll(".mb-carte:not(.mb-revelee)")];
  // Aspect d'une carte qui a résisté `n` fois : fissures, lueur (CSS, via --coups) et texte lu.
  const marquer = (carte, n) => {
    carte.dataset.coups = String(n);
    carte.style.setProperty("--coups", n);
    if (n > 4) carte.dataset.plus = "";  // la lueur continue de pulser au-delà de 4 taps
    carte.querySelectorAll(".mb-fissures path").forEach((p, k) => p.classList.toggle("mb-visible", k < n));
    carte.setAttribute("aria-label", "La carte résiste : touchez-la encore");
  };
  // Tap qui ne retourne pas la carte : secousse de plus en plus forte. La classe est retirée puis remise
  // (après un calcul de mise en page forcé) pour relancer l'animation à chaque tap.
  const resister = (carte, n) => {
    marquer(carte, n);
    carte.style.setProperty("--force", Math.min(n, 4));
    carte.classList.remove("mb-secoue");
    void carte.offsetWidth;
    carte.classList.add("mb-secoue");
  };
  // Rend la position de la carte si elle vient d'être retournée, sinon null.
  const retourner = (carte) => {
    const i = Number(carte.dataset.i);
    if (carte.classList.contains("mb-revelee")) return null;
    if (coups[i]) {  // elle a résisté : éclat de la couleur de sa rareté au retournement
      carte.style.setProperty("--eclat", (data.couleurs || [])[i] || "#ffe296");
      carte.classList.add("mb-eclat");
    }
    carte.classList.add("mb-revelee");
    carte.removeAttribute("role");
    if (!vues.includes(i)) vues.push(i);
    if (!cachees().length) entete.hidden = true;
    return i;
  };
  // XP des cartes retournées (montants calculés par Python à l'ouverture) : le bandeau l'anime tout de
  // suite. Python reçoit seulement les positions, toutes à chaque fois (un envoi perdu ne perd rien),
  // et crédite l'XP mise de côté en base, sans jamais se fier à un montant venu d'ici.
  const signaler = (positions) => {
    if (!data.suivre || !positions.length) return;
    const xp = positions.reduce((total, i) => total + ((data.xp || [])[i] || 0), 0);
    const cartes = positions.filter((i) => (data.nouvelles || [])[i]).length;
    if (xp || cartes) window.dispatchEvent(new CustomEvent("musytaste-xp", { detail: { xp, cartes } }));
    setStateValue("retournees", { booster: data.booster_id, positions: [...vues] });
  };
  racine.querySelectorAll(".mb-carte").forEach((carte) => {
    const i = Number(carte.dataset.i);
    if (coups[i] && !vues.includes(i)) marquer(carte, coups[i]);  // réaffichage : fissures déjà faites
    // Un tap : tant que la carte n'a pas reçu ses `taps[i]` taps, elle résiste ; le dernier la retourne.
    const choisir = () => {
      if (carte.classList.contains("mb-revelee")) return;
      const faits = (coups[i] || 0) + 1;
      if (faits < ((data.taps || [])[i] || 1)) { coups[i] = faits; resister(carte, faits); return; }
      const r = retourner(carte);
      if (r !== null) signaler([r]);
    };
    carte.addEventListener("click", choisir);
    carte.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); choisir(); }
    });
  });
  // Avance rapide : toutes les cartes restantes d'un coup, sans tenir compte des taps, un seul
  // « +N XP » pour leur total.
  tout.addEventListener("click", () => signaler(cachees().map(retourner)));
  if (!cachees().length) entete.hidden = true;  // tout est déjà révélé : plus d'aide ni de bouton
}

export default function (composant) {
  const { data, parentElement, setTriggerValue, setStateValue } = composant;
  let racine = parentElement.querySelector(".mb-racine");
  if (!racine) {
    racine = document.createElement("div");
    racine.className = "mb-racine";
    parentElement.appendChild(racine);
  }
  // Même état qu'à l'affichage précédent : on ne touche à rien (animation ou cartes retournées en cours).
  const cle = `${data.etat}:${data.booster_id || ""}:${data.vue || ""}`;
  if (racine.dataset.cle === cle) return;
  racine.dataset.cle = cle;
  if (data.etat === "choix") choix(racine, data, setTriggerValue);
  else if (data.etat === "ferme") paquetFerme(racine, data, setTriggerValue);
  else if (data.etat === "vide") paquetVide(racine, data, setTriggerValue);
  else cartesARetourner(racine, data, setStateValue);
}
"""

_booster = st.components.v2.component("musytaste_booster", css=CSS, js=JS, isolate_styles=False)


def _monter(data: dict, cle: str = "booster_paquet"):
    # Les rappels vides déclarent les signaux que le JS peut envoyer : « ouvert », « disponible » et
    # « choisi » (déclencheurs), « retournees » (état gardé : les cartes retournées du booster affiché).
    return _booster(
        data=data, key=cle, on_ouvert_change=lambda: None, on_disponible_change=lambda: None,
        on_choisi_change=lambda: None, on_retournees_change=lambda: None,
    )


def donnees_stickers(stickers: list[Sticker]) -> list[dict]:
    """Ce que le navigateur reçoit d'un sticker : jamais d'identifiant de carte, seulement de quoi le dessiner."""
    return [
        {"categorie": s.categorie, "nom": s.nom, "masque": s.masque, "rotation": s.rotation,
         "couleur": COULEURS[s.rarete], "icone": icone_svg(s.categorie, "mb-sticker-icone")}
        for s in stickers
    ]


def choix_boosters(options: list[dict], vue: str) -> str | None:
    """Les boosters horaires côte à côte ; rend le type choisi au toucher, sinon None.
    `options` : {type, titre, logo, theme, nombre, stickers (donnees_stickers), disponible, raison}.
    `vue` : change quand les options changent (sinon le navigateur garde l'affichage)."""
    return _monter({"etat": "choix", "options": options, "vue": vue}).choisi or None


def paquet_ferme(
    titre: str, nombre: int, theme: str = "", logo: str = "🎴", stickers: list[dict] = (), vue: str = ""
) -> bool:
    """Le paquet scellé ; vrai quand le joueur vient de le déchirer."""
    return bool(_monter({"etat": "ferme", "titre": titre, "nombre": nombre, "theme": theme, "logo": logo,
                         "stickers": list(stickers), "vue": vue}).ouvert)


def paquet_vide(secondes: int, choix: str = "", theme: str = "", logo: str = "🎴") -> bool:
    """Le paquet déjà ouvert (le booster choisi dans ce créneau) et le compte à rebours ; vrai quand le compte
    à rebours arrive à zéro."""
    return bool(_monter({"etat": "vide", "secondes": secondes, "choix": choix, "theme": theme, "logo": logo,
                         "vue": choix}).disponible)


def cartes_a_retourner(
    booster_id: str, cartes_html: list[str], dos_html: list[str] | None = None, libelles: list[str] | None = None,
    xp: list[int] | None = None, nouvelles: list[bool] | None = None, taps: list[int] | None = None,
    couleurs: list[str] | None = None,
) -> list[int]:
    """Les cartes du booster, face cachée ; `cartes_html` vient de interface (déjà échappé).
    `dos_html` : dos particulier de certaines cartes (sinon, ou vide : `DOS_CARTE`) ; `libelles` : texte lu par les lecteurs d'écran.
    `xp` et `nouvelles` (joueur connecté) : XP de chaque carte et cartes nouvelles, pour animer le bandeau.
    `taps` : taps pour retourner chaque carte (1 par défaut) ; `couleurs` : couleur de la rareté de chaque
    carte, montrée seulement au retournement d'une carte qui a résisté.

    Rend les positions des cartes déjà retournées de ce booster (liste vide au début)."""
    suivre = xp is not None
    etat = _monter(
        {"etat": "ouvert", "booster_id": booster_id, "cartes": cartes_html, "dos": dos_html or [], "dos_defaut": DOS_CARTE,
         "libelles": libelles or [], "suivre": suivre, "xp": xp or [], "nouvelles": nouvelles or [],
         "taps": taps or [], "couleurs": couleurs or []},
        "booster_cartes",
    ).retournees
    if isinstance(etat, dict) and etat.get("booster") == booster_id and isinstance(etat.get("positions"), list):
        return etat["positions"]
    return []
