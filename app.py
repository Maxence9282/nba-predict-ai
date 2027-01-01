
import streamlit as st
import pandas as pd
import requests
from datetime import date

# --------------------------------
# CONFIGURATION
# --------------------------------

st.set_page_config(
    page_title="NBA PREDICT AI",
    page_icon="🏀",
    layout="wide"
)

API_URL = (
    "https://site.api.espn.com/apis/site/v2/"
    "sports/basketball/nba/scoreboard"
)

# --------------------------------
# STYLE ET TITRE
# --------------------------------

st.title("🏀 NBA PREDICT AI")
st.caption("Advanced NBA Analytics & Predictions")

st.info(
    "Notre plateforme récupère maintenant "
    "les calendriers et résultats NBA."
)

# --------------------------------
# RECUPERATION DES DONNEES
# --------------------------------

@st.cache_data(ttl=300)
def get_nba_games(selected_date):

    response = requests.get(
        API_URL,
        params={"dates": selected_date},
        timeout=20
    )

    response.raise_for_status()
    data = response.json()

    games = []

    for event in data.get("events", []):

        competition = event.get(
            "competitions", [{}]
        )[0]

        competitors = competition.get(
            "competitors", []
        )

        home = next(
            (team for team in competitors
             if team.get("homeAway") == "home"),
            {}
        )

        away = next(
            (team for team in competitors
             if team.get("homeAway") == "away"),
            {}
        )

        status = event.get(
            "status", {}
        ).get("type", {})

        games.append({
            "Date": event.get("date", ""),
            "Domicile": home.get("team", {}).get(
                "displayName", "Inconnu"
            ),
            "Extérieur": away.get("team", {}).get(
                "displayName", "Inconnu"
            ),
            "Score domicile": home.get("score", "-"),
            "Score extérieur": away.get("score", "-"),
            "Statut": status.get(
                "description", "Inconnu"
            ),
        })

    return games


# --------------------------------
# MENU
# --------------------------------

st.sidebar.title("🏀 NAVIGATION")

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

# --------------------------------
# PAGE ACCUEIL
# --------------------------------

if page == "Accueil":

    st.header("Tableau de bord")

    col1, col2, col3 = st.columns(3)

    col1.metric("Ligue", "NBA")
    col2.metric("Source de données", "ESPN")
    col3.metric("Moteur IA", "En préparation")

    st.divider()

    st.subheader("Bienvenue sur NBA PREDICT AI")

    st.write("""
    Notre plateforme va progressivement intégrer :

    - Le calendrier NBA.
    - Les scores en direct.
    - Les statistiques des équipes.
    - Les statistiques individuelles.
    - Les prédictions et probabilités.
    - La détection des value bets.
    - Le suivi des performances.
    """)

# --------------------------------
# PAGE MATCHS NBA
# --------------------------------

elif page == "Matchs NBA":

    st.header("📅 Calendrier et résultats NBA")

    selected_date = st.date_input(
        "Choisir une date",
        value=date.today()
    )

    if st.button("🔄 Actualiser les matchs"):

        get_nba_games.clear()

    try:

        date_api = selected_date.strftime("%Y%m%d")

        with st.spinner("Récupération des données NBA..."):

            games = get_nba_games(date_api)

        if games:

            st.success(
                f"{len(games)} match(s) trouvé(s)"
            )

            df = pd.DataFrame(games)

            st.dataframe(
                df,
                use_container_width=True,
                hide_index=True
            )

            st.caption(
                "Données fournies par ESPN. "
                "Les scores peuvent avoir un léger retard."
            )

        else:

            st.info(
                "Aucun match trouvé pour cette date."
            )

    except requests.RequestException as error:

        st.error(
            "Impossible de récupérer les données NBA."
        )

        st.caption(str(error))

    except (ValueError, KeyError, IndexError) as error:

        st.error(
            "Le format des données reçues est inattendu."
        )

        st.caption(str(error))

# --------------------------------
# ANALYSE DES JOUEURS
# --------------------------------

elif page == "Analyse des joueurs":

    st.header("👤 Analyse des joueurs")

    joueur = st.text_input(
        "Nom du joueur NBA",
        placeholder="Exemple : LeBron James"
    )

    if joueur:

        st.write("Joueur sélectionné :", joueur)

        st.info(
            "Le module de statistiques individuelles "
            "sera développé dans la prochaine étape."
        )

# --------------------------------
# PRONOSTICS IA
# --------------------------------

elif page == "Pronostics IA":

    st.header("🎯 Pronostics IA")

    st.info(
        "Le moteur prédictif sera développé "
        "après la collecte des statistiques historiques."
    )

# --------------------------------
# VALUE BETS
# --------------------------------

elif page == "Value Bets":

    st.header("📈 Détection des Value Bets")

    st.info(
        "Nous comparerons les probabilités calculées "
        "par notre modèle aux cotes des bookmakers."
    )

# --------------------------------
# PERFORMANCES
# --------------------------------

elif page == "Performances IA":

    st.header("📊 Performances de notre IA")

    st.info(
        "Nous mesurerons la précision, "
        "la calibration et le rendement simulé."
    )

# --------------------------------
# FOOTER
# --------------------------------

st.divider()

st.caption(
    "NBA PREDICT AI | Version 0.2 | "
    "Données NBA en cours d'intégration"
)
