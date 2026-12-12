"""Filtres de « Ma collection » en boutons-icônes (composant Streamlit) : une ligne par filtre (Type,
Rareté, Palier), un seul bouton coché par ligne.

Le HTML des lignes vient de `interface.ligne_filtres_html` (styles .mt-filtre*) ; ce composant affiche ce
HTML et signale à Python le bouton touché : (filtre, valeur), où `filtre` est la clé de session à changer.
"""

import streamlit as st

JS = """
export default function ({ data, parentElement, setTriggerValue }) {
  let racine = parentElement.querySelector(".mt-filtres");
  if (!racine) {
    racine = document.createElement("div");
    racine.className = "mt-filtres";
    parentElement.appendChild(racine);
  }
  racine.innerHTML = data.html;
  racine.querySelectorAll(".mt-filtre").forEach((bouton) => {
    bouton.addEventListener("click", () => {
      const ligne = bouton.closest(".mt-filtres-ligne");
      // Coché tout de suite, sans attendre que Python réaffiche la page ; un seul par ligne.
      ligne.querySelectorAll(".mt-filtre").forEach((b) => b.setAttribute("aria-checked", String(b === bouton)));
      setTriggerValue("choix", { filtre: ligne.dataset.filtre, valeur: bouton.dataset.valeur });
    });
  });
}
"""

_filtres = st.components.v2.component("musytaste_filtres", js=JS, isolate_styles=False)


def boutons_filtres(lignes_html: str, cle: str, choisir) -> None:
    """Affiche les lignes de filtres. Au toucher, `choisir` est appelé avant le nouvel affichage de la
    page ; le choix se lit dans `choix_touche(cle)`."""
    _filtres(data={"html": lignes_html}, key=cle, on_choix_change=choisir)


def choix_touche(cle: str) -> tuple[str, str] | None:
    """(filtre, valeur) du bouton qui vient d'être touché, ou None."""
    choix = (st.session_state.get(cle) or {}).get("choix")
    if isinstance(choix, dict) and isinstance(choix.get("filtre"), str) and isinstance(choix.get("valeur"), str):
        return choix["filtre"], choix["valeur"]
    return None
