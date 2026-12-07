"""Démo Musytaste : ouvrir un booster quotidien."""

import html
import random

import streamlit as st

from musytaste.booster import tirer_booster
from musytaste.catalogue import catalogue_demo
from musytaste.reglages import charger

st.set_page_config(page_title="Musytaste – booster", page_icon="🎴", layout="centered")

REGLAGES = charger()
CATALOGUE = catalogue_demo(REGLAGES)

COULEURS = {
    "commune": "#8a8f98",
    "peu_commune": "#2e9e5b",
    "rare": "#2f6fd6",
    "epique": "#8e44c9",
    "legendaire": "#d4a017",
}
LIBELLES = {
    "commune": "Commune",
    "peu_commune": "Peu commune",
    "rare": "Rare",
    "epique": "Épique",
    "legendaire": "Légendaire",
}


def carte_html(carte) -> str:
    couleur = COULEURS[carte.rarete]
    initiales = "".join(mot[0] for mot in carte.nom.split()[:2]).upper()
    return (
        f'<div style="border:3px solid {couleur};border-radius:14px;padding:16px 10px;'
        f'text-align:center;margin-bottom:12px;background:{couleur}1a">'
        f'<div style="font-size:2.4rem;font-weight:700;color:{couleur}">{html.escape(initiales)}</div>'
        f'<div style="font-weight:600;margin-top:6px">{html.escape(carte.nom)}</div>'
        f'<div style="font-size:0.85rem;opacity:0.75">{html.escape(carte.categorie_label)}</div>'
        f'<div style="font-size:0.75rem;font-weight:700;color:{couleur};text-transform:uppercase;'
        f'margin-top:8px">{LIBELLES[carte.rarete]}</div></div>'
    )


st.title("🎴 Booster quotidien")
st.caption("Démo : catalogue fictif, taux de tirage lus dans config/reglages.json.")

if st.button("Ouvrir un booster", type="primary"):
    st.session_state["booster"] = tirer_booster("quotidien", CATALOGUE, REGLAGES, random.Random())

booster = st.session_state.get("booster")
if booster:
    for debut in range(0, len(booster), 3):
        colonnes = st.columns(3)
        for colonne, carte in zip(colonnes, booster[debut:debut + 3]):
            with colonne:
                st.markdown(carte_html(carte), unsafe_allow_html=True)
