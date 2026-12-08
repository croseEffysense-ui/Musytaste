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
export default function ({ data, parentElement, setTriggerValue }) {
  let grille = parentElement.querySelector(".mt-grille");
  if (!grille) {
    // Zone autour de la grille : sa largeur règle le nombre de colonnes de la collection (interface.STYLE).
    const zone = document.createElement("div");
    zone.className = "mt-zone";
    grille = document.createElement("div");
    zone.appendChild(grille);
    parentElement.appendChild(zone);
  }
  grille.className = data.classe;
  // Cartes (interface.carte_html) et identifiants déjà échappés côté Python.
  grille.innerHTML = data.cartes.map((c) => `
    <div class="mg-carte" role="button" tabindex="0" data-id="${c.id}" aria-label="Voir le détail">${c.html}</div>`).join("");
  grille.querySelectorAll(".mg-carte").forEach((carte) => {
    const choisir = () => setTriggerValue("carte", carte.dataset.id);
    carte.addEventListener("click", choisir);
    carte.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); choisir(); }
    });
  });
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
