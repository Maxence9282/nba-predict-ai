
import streamlit as st
import pandas as pd

# Configuration de la page
st.set_page_config(
    page_title="NBA PREDICT AI",
    page_icon="🏀",
    layout="wide"
)

# Style et titre
st.title("🏀 NBA PREDICT AI")
st.subheader("Intelligence artificielle dédiée à l'analyse NBA")

st.info(
    "Bienvenue ! Notre plateforme d'analyse NBA est en construction."
)

# Menu latéral
st.sidebar.title("NAVIGATION")
page = st.sidebar.radio(
    "Choisir une section",
    [
        "Accueil",
        "Matchs NBA",
        "Analyse des joueurs",
        "Pronostics IA",
        "Value Bets",
        "Performances IA"
    ]
)

# Page accueil
if page == "Accueil":

    st.header("Tableau de bord")

    col1, col2, col3 = st.columns(3)

    col1.metric("Matchs analysés", "0")
    col2.metric("Pronostics générés", "0")
    col3.metric("Modèle IA", "En préparation")

    st.divider()

    st.subheader("Nos objectifs")

    st.write("""
    - Analyser les rencontres NBA.
    - Étudier les statistiques des joueurs.
    - Prédire les performances individuelles.
    - Estimer les probabilités de victoire.
    - Détecter les éventuelles value bets.
    - Mesurer les performances de notre intelligence artificielle.
    """)

    st.warning(
        "Les données réelles NBA et le moteur prédictif "
        "seront intégrés dans les prochaines étapes."
    )

# Page matchs
elif page == "Matchs NBA":

    st.header("📅 Matchs NBA")

    st.write(
        "Cette section affichera le calendrier NBA, "
        "les équipes et les analyses des rencontres."
    )

    st.info("Connexion aux données NBA à venir.")

# Analyse joueurs
elif page == "Analyse des joueurs":

    st.header("👤 Analyse des joueurs")

    joueur = st.text_input(
        "Nom du joueur NBA",
        placeholder="Exemple : LeBron James"
    )

    if joueur:
        st.write("Joueur sélectionné :", joueur)
        st.info("Les statistiques du joueur seront chargées prochainement.")

# Pronostics
elif page == "Pronostics IA":

    st.header("🎯 Pronostics IA")

    st.write(
        "Notre futur modèle estimera les probabilités "
        "de victoire et les performances individuelles."
    )

    st.info("Moteur prédictif en cours de construction.")

# Value bets
elif page == "Value Bets":

    st.header("📈 Détection des Value Bets")

    st.write(
        "Nous comparerons les probabilités estimées par notre IA "
        "avec les probabilités implicites des cotes."
    )

    st.info("Module de comparaison des cotes à venir.")

# Performances
elif page == "Performances IA":

    st.header("📊 Performances de notre IA")

    st.write(
        "Nous suivrons les résultats historiques, "
        "la calibration des probabilités et le rendement simulé."
    )

    st.info("Historique des performances à venir.")

# Pied de page
st.divider()
st.caption(
    "NBA PREDICT AI | Version 0.1 | Projet en développement"
)
