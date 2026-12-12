"""Grille de cartes où un toucher sur une carte prévient Python (composant Streamlit).

Même rendu que interface.grille_html (styles .mt-*), mais chaque carte est un bouton :
la grille HTML simple de st.markdown ne peut pas signaler un toucher.
"""

import html

import streamlit as st

CSS = """
.mg-carte { display: grid; cursor: pointer; border-radius: 12px; outline: none;
  -webkit-tap-highlight-color: transparent; transition: transform 0.1s; }
.mg-carte:active { transform: scale(0.96); }
.mg-carte:focus-visible { outline: 3px solid #d4a017; outline-offset: 2px; }
.mg-carte .mt-carte { height: 100%; box-sizing: border-box; }
"""

JS = """
// Défilement des textes trop longs (nom, album, morceau) des cartes de la collection : le CSS
// (interface.STYLE, « Défilement ») anime les lignes marquées mt-defile ; ici, on décide lesquelles.
const VITESSE = 30;         // px par seconde : lent, lisible
const PART_LECTURE = 0.6;   // part de l'animation où le texte avance (keyframes mt-defile : 15 % → 75 %)
const DUREE_MIN = 4;        // s : un petit débordement garde des pauses assez longues pour lire
const MOINS_D_ANIMATIONS = window.matchMedia("(prefers-reduced-motion: reduce)");

function mesurer(grille) {
  if (!grille.classList.contains("mt-collection")) return;
  const lignes = [...grille.querySelectorAll(".mt-nom, .mt-ligne")];
  // Trois passes (retirer, mesurer, écrire) : une seule mise en page pour toute la grille, au lieu
  // d'une par ligne si on alternait lecture et écriture.
  lignes.forEach((l) => l.classList.remove("mt-defile"));
  if (MOINS_D_ANIMATIONS.matches) return;  // texte coupé par « … », sans mouvement
  const decalages = lignes.map((l) => l.scrollWidth - l.clientWidth);
  lignes.forEach((l, i) => {
    if (decalages[i] <= 1) return;  // texte court : il ne bouge pas
    l.style.setProperty("--decalage", `${decalages[i]}px`);
    l.style.setProperty("--duree", `${Math.max(DUREE_MIN, decalages[i] / VITESSE / PART_LECTURE).toFixed(1)}s`);
    l.classList.add("mt-defile");
  });
}

export default function ({ data, parentElement, setTriggerValue }) {
  let grille = parentElement.querySelector(".mt-grille");
  if (!grille) {
    // Zone autour de la grille : sa largeur règle le nombre de colonnes de la collection (interface.STYLE).
    const zone = document.createElement("div");
    zone.className = "mt-zone";
    grille = document.createElement("div");
    zone.appendChild(grille);
    parentElement.appendChild(zone);
    // Nouvelle mesure quand la largeur change (rotation du téléphone, fenêtre redimensionnée) ou quand le
    // réglage « moins d'animations » change ; le ResizeObserver fait aussi la première mesure.
    const remesurer = () => requestAnimationFrame(() => mesurer(grille));
    new ResizeObserver(remesurer).observe(grille);
    MOINS_D_ANIMATIONS.addEventListener("change", remesurer);
    document.fonts.ready.then(remesurer);  // la police chargée après coup change la largeur des textes
    // Cartes hors de l'écran : leur texte s'arrête de défiler (classe mt-hors-ecran).
    grille.visibles = new IntersectionObserver((entrees) => entrees.forEach(
      (e) => e.target.classList.toggle("mt-hors-ecran", !e.isIntersecting)));
  }
  grille.className = data.classe;
  // Cartes (interface.carte_html) et identifiants déjà échappés côté Python.
  grille.innerHTML = data.cartes.map((c) => `
    <div class="mg-carte" role="button" tabindex="0" data-id="${c.id}" aria-label="Voir le détail">${c.html}</div>`).join("");
  grille.visibles.disconnect();
  grille.querySelectorAll(".mg-carte").forEach((carte) => {
    const choisir = () => setTriggerValue("carte", carte.dataset.id);
    carte.addEventListener("click", choisir);
    carte.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); choisir(); }
    });
    grille.visibles.observe(carte);
  });
  requestAnimationFrame(() => mesurer(grille));  // nouvelles cartes, même largeur : le ResizeObserver ne dirait rien
}
"""

_grille = st.components.v2.component("musytaste_grille", css=CSS, js=JS, isolate_styles=False)


def grille_cliquable(cartes_html: list[tuple[str, str]], cle: str, classe: str = "mt-grille") -> str | None:
    """Affiche les cartes (identifiant, HTML) ; rend l'identifiant de la carte touchée, s'il y en a une.

    `classe` : « mt-grille » (3 colonnes), « mt-grille mt-liees » (jusqu'à 5 colonnes)
    ou « mt-grille mt-collection » (4 colonnes, 8 sur un écran large)."""
    resultat = _grille(
        # Identifiant échappé pour l'attribut data-id ; le navigateur le rend tel quel via dataset.id.
        data={
            "classe": classe,
            "cartes": [{"id": html.escape(carte_id), "html": code} for carte_id, code in cartes_html],
        },
        key=cle,
        on_carte_change=lambda: None,
    )
    return resultat.carte
