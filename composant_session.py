"""Cookies lus et écrits directement dans le navigateur (composant Streamlit invisible) : la session
du joueur, et la demande de compte d'un visiteur (`musytaste.demandes.NOM_COOKIE`).

Sur Streamlit Community Cloud, l'app tourne dans un cadre (iframe) derrière un relais : on ne compte
pas seulement sur `st.context.cookies` (cookies reçus par le serveur) ni sur un script `st.html`.
Le navigateur lit lui-même le cookie et transmet le jeton à Python ; il l'écrit aussi lui-même.
"""

import uuid

import streamlit as st

from musytaste.sessions import NOM_COOKIE

JS = """
// Une seule lecture et une seule écriture par chargement de page et par cookie (évite une boucle de réaffichages).
const tous = (globalThis.__musytasteCookies ||= {});

function lire(nom) {
  const trouve = document.cookie.split("; ").find((c) => c.startsWith(nom + "="));
  return trouve ? decodeURIComponent(trouve.slice(nom.length + 1)) : "";
}

export default function ({ data, setStateValue }) {
  const deja = (tous[data.nom] ||= { envoye: undefined, ecrits: new Set() });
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


def _suffixe(nom: str) -> str:
    """Clés des composants : « cookie_lecture » pour la session (inchangée), suffixée pour un autre cookie."""
    return "" if nom == NOM_COOKIE else f"_{nom}"


def jeton_du_navigateur(nom: str = NOM_COOKIE) -> str | None:
    """Jeton lu dans le navigateur. Vide au tout premier affichage : le navigateur le renvoie aussitôt."""
    resultat = _cookie(data={"mode": "lire", "nom": nom}, key=f"cookie_lecture{_suffixe(nom)}", on_jeton_change=lambda: None)
    return resultat.jeton or None


def ecrire_cookie(valeur: str, duree_s: int, nom: str = NOM_COOKIE) -> None:
    """Écrit le cookie (de session par défaut) ; une durée de 0 l'efface."""
    _cookie(
        data={"mode": "ecrire", "nom": nom, "valeur": valeur, "duree": duree_s, "id": uuid.uuid4().hex},
        key=f"cookie_ecriture{_suffixe(nom)}",
    )
