"""Bouton-lien vers Spotify qui s'ouvre dans le MÊME onglet (composant Streamlit, st.components.v2).

`st.link_button` ouvre toujours un nouvel onglet (target="_blank") : l'app se retrouvait en double, et le
premier onglet restait sur l'ancien état. Ici le lien vise la fenêtre du haut (target="_top") : sur
Streamlit Community Cloud l'app tourne dans un cadre, et Spotify refuse de s'afficher dans un cadre.
Spotify ramène ensuite le joueur sur l'adresse de l'app, dans ce même onglet.
"""

import streamlit as st

CSS = """
.mt-lien-spotify {
  display: flex; align-items: center; justify-content: center; gap: .5rem; box-sizing: border-box;
  width: 100%; min-height: 2.5rem; padding: .4rem .9rem; border-radius: .5rem;
  background: var(--st-primary-color, #ff4b4b); color: #fff !important; font-weight: 600;
  text-decoration: none !important; font-family: inherit;
}
.mt-lien-spotify:hover { filter: brightness(1.08); }
.mt-lien-spotify:focus-visible { outline: 2px solid currentColor; outline-offset: 2px; }
"""

JS = """
export default function ({ data, parentElement }) {
  let lien = parentElement.querySelector(".mt-lien-spotify");
  if (!lien) {
    lien = document.createElement("a");
    lien.className = "mt-lien-spotify";
    lien.target = "_top";
    lien.rel = "noopener";
    parentElement.appendChild(lien);
  }
  lien.href = data.url;
  lien.textContent = data.texte;
}
"""

_lien = st.components.v2.component("musytaste_lien_spotify", css=CSS, js=JS, isolate_styles=False)


def lien_meme_onglet(texte: str, url: str, cle: str) -> None:
    """Affiche le bouton. Rien n'est renvoyé à Python : le navigateur quitte l'app pour Spotify."""
    _lien(data={"texte": texte, "url": url}, key=cle)
