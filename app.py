
import streamlit as st
import pandas as pd
import requests
import plotly.express as px
from datetime import date

# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

st.set_page_config(
    page_title="NBA PREDICT AI",
    page_icon="🏀",
    layout="wide"
)

BASE_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba"
WEB_URL = "https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba"

HEADERS = {
    "User-Agent": "Mozilla/5.0"
}


# --------------------------------------------------
# OUTILS
# --------------------------------------------------

def get_json(url):
    try:
        response = requests.get(
            url,
            headers=HEADERS,
            timeout=15
        )
        response.raise_for_status()
        return response.json()
    except Exception:
        return {}


def number_value(value):
    try:
        if value is None or value == "":
            return None
        return float(str(value).replace("%", "").replace(",", "."))
    except (ValueError, TypeError):
        return None


# --------------------------------------------------
# MATCHS NBA
# --------------------------------------------------

@st.cache_data(ttl=300)
def get_nba_games(game_date=None):

    if game_date is None:
        game_date = date.today()

    date_string = game_date.strftime("%Y%m%d")

    data = get_json(
        f"{BASE_URL}/scoreboard?dates={date_string}"
    )

    games = []

    for event in data.get("events", []):
        competitions = event.get("competitions", [])

        if not competitions:
            continue

        competition = competitions[0]
        competitors = competition.get("competitors", [])

        home = {}
        away = {}

        for team in competitors:
            team_info = team.get("team", {})

            details = {
                "name": team_info.get(
                    "displayName",
                    "Équipe inconnue"
                ),
                "score": team.get("score", "-"),
                "winner": team.get("winner", False)
            }

            if team.get("homeAway") == "home":
                home = details
            else:
                away = details

        games.append({
            "Date": event.get("date", ""),
            "Match": (
                f"{away.get('name', 'Équipe extérieure')} "
                f"vs {home.get('name', 'Équipe domicile')}"
            ),
            "Équipe extérieure": away.get("name", ""),
            "Score extérieur": away.get("score", "-"),
            "Équipe domicile": home.get("name", ""),
            "Score domicile": home.get("score", "-"),
            "Statut": competition.get(
                "status", {}
            ).get("type", {}).get("detail", "")
        })

    return pd.DataFrame(games)


# --------------------------------------------------
# ÉQUIPES NBA
# --------------------------------------------------


# --------------------------------------------------
# EQUIPES NBA
# --------------------------------------------------

@st.cache_data(ttl=3600)
def get_nba_teams():

    data = get_json(f"{BASE_URL}/teams")

    teams = []

    sports = data.get("sports", [])

    for sport in sports:
        for league in sport.get("leagues", []):
            for team in league.get("teams", []):

                info = team.get("team", team)

                if info.get("id"):
                    teams.append({
                        "id": str(info["id"]),
                        "name": info.get(
                            "displayName",
                            "Équipe inconnue"
                        )
                    })

    return sorted(
        teams,
        key=lambda x: x["name"]
    )


# --------------------------------------------------
# CLASSEMENT NBA - 30 EQUIPES
# --------------------------------------------------

@st.cache_data(ttl=3600)
def get_nba_standings():

    url = "https://site.api.espn.com/apis/v2/sports/basketball/nba/standings"

    data = get_json(url)

    rows = []

    def get_stat(stats, *names):
        for stat in stats:
            if stat.get("name") in names:
                return (
                    stat.get("displayValue")
                    or stat.get("value")
                    or "—"
                )
        return "—"

    def explore(node, conference=""):

        if not isinstance(node, dict):
            return

        name = node.get("name", conference)

        if "eastern" in name.lower():
            conference = "Est"
        elif "western" in name.lower():
            conference = "Ouest"

        standings = node.get("standings", {})
        entries = standings.get("entries", [])

        for rank, entry in enumerate(entries, start=1):

            team = entry.get("team", {})
            stats = entry.get("stats", [])

            if not isinstance(stats, list):
                stats = []

            rows.append({
                "Conférence": conference or "NBA",
                "Rang": rank,
                "Équipe": team.get(
                    "displayName",
                    "Équipe inconnue"
                ),
                "Victoires": get_stat(stats, "wins"),
                "Défaites": get_stat(stats, "losses"),
                "Pourcentage": get_stat(stats, "winPercent"),
                "Matchs de retard": get_stat(
                    stats, "gamesBehind"
                ),
                "Série": get_stat(stats, "streak"),
                "10 derniers matchs": get_stat(
                    stats, "Last Ten Games",
                    "last10Games"
                )
            })

        for child in node.get("children", []):
            explore(child, conference)

    explore(data)

    return pd.DataFrame(rows)



# --------------------------------------------------
# EFFECTIF D'UNE ÉQUIPE
# --------------------------------------------------

@st.cache_data(ttl=3600)
def get_team_roster(team_id):
    data = get_json(f"{BASE_URL}/teams/{team_id}/roster")

    players = []

    def extract_players(obj):
        if isinstance(obj, dict):
            if obj.get("id") and (
                obj.get("fullName") or obj.get("displayName")
            ):
                players.append({
                    "id": str(obj["id"]),
                    "name": obj.get("fullName") or obj.get("displayName")
                })

            for value in obj.values():
                extract_players(value)

        elif isinstance(obj, list):
            for item in obj:
                extract_players(item)

    extract_players(data)

    # Évite les doublons
    unique_players = {
        player["id"]: player for player in players
    }

    return sorted(
        unique_players.values(),
        key=lambda x: x["name"]
    )


# --------------------------------------------------
# STATISTIQUES DES JOUEURS
# --------------------------------------------------


@st.cache_data(ttl=1800)
def get_player_gamelog(player_id):
    url = f"{WEB_URL}/athletes/{player_id}/gamelog"
    data = get_json(url)

    if not data:
        return pd.DataFrame()

    # ESPN utilise généralement "names" pour les statistiques.
    labels = data.get("names") or data.get("labels") or []

    # Informations générales des matchs, indexées par ID.
    game_metadata = data.get("events", {})

    rows = []

    # Les statistiques sont rangées dans seasonTypes/categories/events.
    for season in data.get("seasonTypes", []):
        for category in season.get("categories", []):
            for game in category.get("events", []):

                event_id = str(game.get("eventId", ""))
                metadata = (
                    game_metadata.get(event_id, {})
                    if isinstance(game_metadata, dict)
                    else {}
                )

                raw_stats = game.get("stats", [])

                if isinstance(raw_stats, list):
                    values = dict(zip(labels, raw_stats))
                elif isinstance(raw_stats, dict):
                    values = raw_stats
                else:
                    values = {}

                def find_stat(*names):
                    for name in names:
                        if name in values:
                            return number_value(values[name])
                    return None

                # Certaines versions ESPN regroupent les tirs réussis
                # et tentés dans une seule valeur, par exemple 3-8.
                three_made = find_stat(
                    "threePointFieldGoalsMade",
                    "3PM"
                )
                three_attempted = find_stat(
                    "threePointFieldGoalsAttempted",
                    "3PA"
                )

                combined = (
                    values.get(
                        "threePointFieldGoalsMade-threePointFieldGoalsAttempted"
                    )
                    or values.get("3PT")
                    or values.get("3P")
                )

                if combined and "-" in str(combined):
                    try:
                        made, attempted = str(combined).split("-", 1)
                        if three_made is None:
                            three_made = number_value(made)
                        if three_attempted is None:
                            three_attempted = number_value(attempted)
                    except ValueError:
                        pass

                opponent = metadata.get("opponent", {})
                if isinstance(opponent, dict):
                    opponent_name = (
                        opponent.get("displayName")
                        or opponent.get("abbreviation")
                        or ""
                    )
                else:
                    opponent_name = str(opponent or "")

                game_date = (
                    metadata.get("gameDate")
                    or metadata.get("date")
                    or game.get("gameDate")
                    or game.get("date")
                    or ""
                )

                rows.append({
                    "Date": game_date,
                    "Adversaire": opponent_name,
                    "PTS": find_stat("points", "PTS"),
                    "REB": find_stat("totalRebounds", "rebounds", "REB"),
                    "AST": find_stat("assists", "AST"),
                    "MIN": find_stat("minutes", "MIN"),
                    "3PM": three_made,
                    "3PA": three_attempted
                })

    df = pd.DataFrame(rows)

    if df.empty:
        return df

    df = df.drop_duplicates(
        subset=["Date"],
        keep="first"
    )

    return df.sort_values(
        "Date",
        ascending=False
    ).reset_index(drop=True)



# --------------------------------------------------
# INTERFACE
# --------------------------------------------------

st.title("🏀 NBA PREDICT AI")
st.caption("Plateforme d'analyse et de statistiques NBA")

st.sidebar.title("Navigation")

page = st.sidebar.radio(
    "Choisir une section",
    [
        "Accueil",
        "Matchs NBA",
        "Équipes NBA",
        "Analyse des joueurs"
    ]
)


# --------------------------------------------------
# ACCUEIL
# --------------------------------------------------

if page == "Accueil":

    st.header("Bienvenue sur NBA PREDICT AI")

    st.write(
        "Analyse les matchs NBA, consulte les équipes "
        "et étudie les performances individuelles des joueurs."
    )

    st.info(
        "Les statistiques et analyses sont fournies à titre "
        "informatif. Elles ne garantissent aucun résultat."
    )

    games = get_nba_games()

    col1, col2 = st.columns(2)

    with col1:
        st.metric("Matchs récupérés", len(games))

    with col2:
        st.metric("Équipes NBA disponibles", len(get_nba_teams()))

    st.subheader("Matchs NBA")

    if not games.empty:
        st.dataframe(
            games,
            use_container_width=True,
            hide_index=True
        )
    else:
        st.warning("Impossible de récupérer les matchs pour le moment.")


# --------------------------------------------------
# MATCHS NBA
# --------------------------------------------------

elif page == "Matchs NBA":

    st.header("📅 Matchs NBA")

    st.write("Choisis la date des matchs à consulter.")

    selected_date = st.date_input(
        "Date des matchs NBA",
        value=date.today(),
        format="DD/MM/YYYY"
    )

    if st.button("Actualiser les matchs"):
        get_nba_games.clear()

    games = get_nba_games(selected_date)

    if not games.empty:
        st.success(
            f"{len(games)} match(s) trouvé(s) "
            f"pour le {selected_date.strftime('%d/%m/%Y')}."
        )

        st.dataframe(
            games,
            use_container_width=True,
            hide_index=True
        )

    else:
        st.info(
            "Aucun match trouvé pour cette date. "
            "Essaie une autre journée."
        )


# --------------------------------------------------
# ÉQUIPES NBA
# --------------------------------------------------


# --------------------------------------------------
# CLASSEMENT NBA
# --------------------------------------------------


# --------------------------------------------------
# CLASSEMENT GENERAL NBA
# --------------------------------------------------

elif page == "Équipes NBA":

    st.header("🏆 Classement général NBA")

    st.caption(
        "Les 30 équipes NBA réunies dans un classement unique."
    )

    if st.button("🔄 Actualiser le classement"):

        get_nba_standings.clear()
        st.rerun()

    standings = get_nba_standings()

    if standings.empty:

        st.error(
            "Le classement NBA est momentanément indisponible."
        )

    else:

        # Conversion du pourcentage en valeur numérique
        def convert_percentage(value):
            try:
                value = str(value).replace("%", "").strip()
                number = float(value)

                if number > 1:
                    number = number / 100

                return number
            except (ValueError, TypeError):
                return None

        standings["Pourcentage_tri"] = (
            standings["Pourcentage"].apply(convert_percentage)
        )

        # Classement de toutes les équipes ensemble
        standings = standings.sort_values(
            by="Pourcentage_tri",
            ascending=False,
            na_position="last"
        ).reset_index(drop=True)

        standings["Rang"] = range(1, len(standings) + 1)

        # Affichage du classement
        display_columns = [
            "Rang",
            "Équipe",
            "Conférence",
            "Victoires",
            "Défaites",
            "Pourcentage",
            "Matchs de retard",
            "Série",
            "10 derniers matchs"
        ]

        st.success(
            f"{len(standings)} équipes dans le classement général."
        )

        st.dataframe(
            standings[display_columns],
            use_container_width=True,
            hide_index=True
        )

        st.caption(
            "Classement trié par pourcentage de victoires. "
            "Les égalités seront à départager selon les critères officiels NBA."
        )



# --------------------------------------------------
# ANALYSE DES JOUEURS
# --------------------------------------------------

elif page == "Analyse des joueurs":

    st.header("📊 Analyse des joueurs NBA")

    teams = get_nba_teams()

    if not teams:
        st.error("Impossible de récupérer les équipes NBA.")
        st.stop()

    team_names = [team["name"] for team in teams]

    selected_team_name = st.selectbox(
        "Choisir une équipe",
        team_names
    )

    selected_team = next(
        team for team in teams
        if team["name"] == selected_team_name
    )

    roster = get_team_roster(selected_team["id"])

    if not roster:
        st.warning("Aucun joueur disponible pour cette équipe.")
        st.stop()

    player_names = [player["name"] for player in roster]

    selected_player_name = st.selectbox(
        "Choisir un joueur",
        player_names
    )

    selected_player = next(
        player for player in roster
        if player["name"] == selected_player_name
    )

    st.subheader(f"Statistiques de {selected_player_name}")

    stats = get_player_gamelog(selected_player["id"])

    if stats.empty:
        st.warning(
            "Les statistiques de ce joueur ne sont pas disponibles "
            "ou le format de réponse ESPN n'a pas été reconnu."
        )
        st.stop()

    # Conversion des colonnes numériques
    numeric_columns = [
        "PTS", "REB", "AST", "MIN", "3PM", "3PA"
    ]

    for column in numeric_columns:
        stats[column] = pd.to_numeric(
            stats[column],
            errors="coerce"
        )

    # Pourcentage à 3 points calculé à partir
    # des tirs réussis et tentés.
    stats["3P%"] = (
        stats["3PM"] / stats["3PA"] * 100
    ).where(stats["3PA"] > 0)

    stats = stats.sort_values(
        "Date",
        ascending=False
    ).reset_index(drop=True)

    last_5 = stats.head(5)
    last_10 = stats.head(10)

    st.subheader("Moyennes sur les derniers matchs")

    col1, col2, col3, col4 = st.columns(4)

    with col1:
        st.metric(
            "Points — 5 matchs",
            round(last_5["PTS"].mean(), 1)
            if last_5["PTS"].notna().any() else "N/A"
        )

    with col2:
        st.metric(
            "Rebonds — 5 matchs",
            round(last_5["REB"].mean(), 1)
            if last_5["REB"].notna().any() else "N/A"
        )

    with col3:
        st.metric(
            "Passes — 5 matchs",
            round(last_5["AST"].mean(), 1)
            if last_5["AST"].notna().any() else "N/A"
        )

    with col4:
        st.metric(
            "Minutes — 5 matchs",
            round(last_5["MIN"].mean(), 1)
            if last_5["MIN"].notna().any() else "N/A"
        )

    st.subheader("Tirs à 3 points")

    col1, col2, col3 = st.columns(3)

    def three_point_percentage(frame):
        made = frame["3PM"].sum(min_count=1)
        attempted = frame["3PA"].sum(min_count=1)

        if pd.isna(made) or pd.isna(attempted) or attempted == 0:
            return None

        return round(made / attempted * 100, 1)

    with col1:
        value = last_5["3PM"].mean()
        st.metric(
            "3 points réussis / match — 5 matchs",
            round(value, 1) if pd.notna(value) else "N/A"
        )

    with col2:
        value = last_5["3PA"].mean()
        st.metric(
            "3 points tentés / match — 5 matchs",
            round(value, 1) if pd.notna(value) else "N/A"
        )

    with col3:
        value = three_point_percentage(last_5)
        st.metric(
            "Réussite à 3 points — 5 matchs",
            f"{value} %" if value is not None else "N/A"
        )

    col1, col2, col3 = st.columns(3)

    with col1:
        value = last_10["3PM"].mean()
        st.metric(
            "3 points réussis / match — 10 matchs",
            round(value, 1) if pd.notna(value) else "N/A"
        )

    with col2:
        value = last_10["3PA"].mean()
        st.metric(
            "3 points tentés / match — 10 matchs",
            round(value, 1) if pd.notna(value) else "N/A"
        )

    with col3:
        value = three_point_percentage(last_10)
        st.metric(
            "Réussite à 3 points — 10 matchs",
            f"{value} %" if value is not None else "N/A"
        )

    st.subheader("Évolution des points")

    points_data = stats.dropna(subset=["PTS"]).copy()

    if not points_data.empty:
        points_data = points_data.sort_values("Date")

        fig = px.line(
            points_data,
            x="Date",
            y="PTS",
            markers=True,
            title="Points marqués par match"
        )

        st.plotly_chart(
            fig,
            use_container_width=True
        )

    st.subheader("Évolution des tirs à 3 points")

    three_point_data = stats.dropna(
        subset=["3PM", "3PA"]
    ).copy()

    if not three_point_data.empty:
        three_point_data = three_point_data.sort_values("Date")

        fig = px.line(
            three_point_data,
            x="Date",
            y=["3PM", "3PA"],
            markers=True,
            title="Tirs à 3 points réussis et tentés"
        )

        st.plotly_chart(
            fig,
            use_container_width=True
        )
    else:
        st.info("Données de tirs à 3 points non disponibles.")

    st.subheader("Historique des matchs")

    st.dataframe(
        stats,
        use_container_width=True,
        hide_index=True
    )


# --------------------------------------------------
# PIED DE PAGE
# --------------------------------------------------

st.divider()

st.caption(
    "NBA PREDICT AI — Outil d'analyse statistique. "
    "Les données dépendent de leur disponibilité auprès d'ESPN."
)
