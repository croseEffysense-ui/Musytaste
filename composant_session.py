"""Cookie de session lu et écrit directement dans le navigateur (composant Streamlit invisible).

Sur Streamlit Community Cloud, l'app tourne dans un cadre (iframe) derrière un relais : on ne compte
pas seulement sur `st.context.cookies` (cookies reçus par le serveur) ni sur un script `st.html`.
Le navigateur lit lui-même le cookie et transmet le jeton à Python ; il l'écrit aussi lui-même.
"""

import uuid

import streamlit as st

from musytaste.sessions import NOM_COOKIE

JS = """
// Une seule lecture et une seule écriture par chargement de page (évite une boucle de réaffichages).
const deja = (globalThis.__musytasteCookie ||= { envoye: undefined, ecrits: new Set() });

function lire(nom) {
  const trouve = document.cookie.split("; ").find((c) => c.startsWith(nom + "="));
  return trouve ? decodeURIComponent(trouve.slice(nom.length + 1)) : "";
}

export default function ({ data, setStateValue }) {
  if (data.mode === "lire") {
    const jeton = lire(data.nom);
    // Pas de cookie au premier affichage : rien à envoyer, Python n'attend rien.
    if (jeton !== deja.envoye && (jeton || deja.envoye !== undefined)) {
      deja.envoye = jeton;
      setStateValue("jeton", jeton);
    }
  } else if (data.mode === "ecrire" && !deja.ecrits.has(data.id)) {
    deja.ecrits.add(data.id);
    const secure = location.protocol === "https:" ? "; Secure" : "";
    document.cookie = `${data.nom}=${encodeURIComponent(data.valeur)}; path=/; max-age=${data.duree}; SameSite=Lax${secure}`;
  }
}
"""

_cookie = st.components.v2.component("musytaste_cookie", js=JS)


def jeton_du_navigateur() -> str | None:
    """Jeton lu dans le navigateur. Vide au tout premier affichage : le navigateur le renvoie aussitôt."""
    resultat = _cookie(data={"mode": "lire", "nom": NOM_COOKIE}, key="cookie_lecture", on_jeton_change=lambda: None)
    return resultat.jeton or None


def ecrire_cookie(valeur: str, duree_s: int) -> None:
    """Écrit le cookie de session ; une durée de 0 l'efface."""
    _cookie(
        data={"mode": "ecrire", "nom": NOM_COOKIE, "valeur": valeur, "duree": duree_s, "id": uuid.uuid4().hex},
        key="cookie_ecriture",
    )
