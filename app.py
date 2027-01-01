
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

    # --------------------------------------------------
    # ANALYSE AVANCEE DES PERFORMANCES
    # --------------------------------------------------

    st.divider()
    st.header("🔎 Analyse avancée des performances")

    tracked_stats = ["PTS", "REB", "AST", "3PM"]
    stat_labels = {
        "PTS": "Points",
        "REB": "Rebonds",
        "AST": "Passes décisives",
        "3PM": "Paniers à 3 points réussis"
    }

    st.subheader("Moyennes sur 5, 10 et 20 matchs")

    average_rows = []
    for stat_name in tracked_stats:
        values = stats[stat_name].dropna()
        average_rows.append({
            "Statistique": stat_labels[stat_name],
            "5 matchs": round(values.head(5).mean(), 1) if len(values.head(5)) else "N/A",
            "10 matchs": round(values.head(10).mean(), 1) if len(values.head(10)) else "N/A",
            "20 matchs": round(values.head(20).mean(), 1) if len(values.head(20)) else "N/A",
            "Matchs disponibles": len(values.head(20))
        })

    st.dataframe(
        pd.DataFrame(average_rows),
        use_container_width=True,
        hide_index=True
    )
    st.caption(
        "Les moyennes utilisent les matchs les plus récents disponibles pour chaque statistique."
    )

    st.subheader("Régularité des performances")
    selected_regularity_stat = st.selectbox(
        "Statistique à analyser pour la régularité",
        tracked_stats,
        format_func=lambda value: stat_labels[value],
        key="regularity_stat"
    )
    regularity_values = stats[selected_regularity_stat].dropna().head(10)

    if len(regularity_values) >= 2:
        regularity_mean = regularity_values.mean()
        regularity_std = regularity_values.std(ddof=0)
        coefficient = (
            regularity_std / regularity_mean * 100
            if regularity_mean != 0 else None
        )

        if coefficient is None:
            regularity_label = "Non déterminable"
        elif coefficient < 15:
            regularity_label = "Très régulière"
        elif coefficient < 30:
            regularity_label = "Régulière"
        elif coefficient < 50:
            regularity_label = "Variable"
        else:
            regularity_label = "Très variable"

        reg_col1, reg_col2, reg_col3 = st.columns(3)
        reg_col1.metric("Moyenne (10 derniers matchs)", round(regularity_mean, 1))
        reg_col2.metric("Écart-type", round(regularity_std, 1))
        reg_col3.metric(
            "Coefficient de variation",
            f"{coefficient:.1f} %" if coefficient is not None else "N/A"
        )
        st.info(f"Régularité observée : **{regularity_label}**")
        st.caption(
            "Repères descriptifs : ils mesurent la dispersion des résultats récents "
            "et ne constituent pas une prédiction."
        )
    else:
        st.info("Pas assez de matchs disponibles pour mesurer la régularité.")

    st.subheader("Tendance récente")
    selected_trend_stat = st.selectbox(
        "Statistique à analyser pour la tendance",
        tracked_stats,
        format_func=lambda value: stat_labels[value],
        key="trend_stat"
    )
    trend_values = stats[selected_trend_stat].dropna().head(10)

    if len(trend_values) >= 10:
        recent_mean = trend_values.head(5).mean()
        previous_mean = trend_values.iloc[5:10].mean()
        difference = recent_mean - previous_mean

        if difference > 0.5:
            trend_label = "En hausse"
        elif difference < -0.5:
            trend_label = "En baisse"
        else:
            trend_label = "Stable"

        trend_col1, trend_col2, trend_col3 = st.columns(3)
        trend_col1.metric("5 matchs les plus récents", round(recent_mean, 1))
        trend_col2.metric("5 matchs précédents", round(previous_mean, 1))
        trend_col3.metric(
            "Écart par match",
            f"{difference:+.1f}",
            delta=f"{difference:+.1f}"
        )
        st.write(f"**Tendance observée : {trend_label}**")
    else:
        st.info("Il faut au moins 10 matchs avec cette statistique pour calculer la tendance.")

    st.subheader("Fréquence de dépassement d'un seuil")
    threshold_stat = st.selectbox(
        "Statistique",
        tracked_stats,
        format_func=lambda value: stat_labels[value],
        key="threshold_stat"
    )
    default_thresholds = {"PTS": 20.0, "REB": 8.0, "AST": 5.0, "3PM": 2.0}
    threshold = st.number_input(
        f"Seuil de {stat_labels[threshold_stat].lower()}",
        min_value=0.0,
        value=default_thresholds[threshold_stat],
        step=1.0,
        key=f"threshold_{threshold_stat}"
    )
    threshold_values = stats[threshold_stat].dropna().head(20)

    if len(threshold_values):
        exceeded = int((threshold_values > threshold).sum())
        total = len(threshold_values)
        rate = exceeded / total * 100
        threshold_col1, threshold_col2, threshold_col3 = st.columns(3)
        threshold_col1.metric("Matchs au-dessus du seuil", f"{exceeded}/{total}")
        threshold_col2.metric("Fréquence", f"{rate:.1f} %")
        threshold_col3.metric("Seuil choisi", threshold)
        st.caption(
            "Le calcul compte les matchs strictement au-dessus du seuil (et non ceux égaux au seuil)."
        )
    else:
        st.info("Aucune donnée disponible pour cette statistique.")

    st.subheader("Graphique des 20 derniers matchs")
    chart_stat = st.selectbox(
        "Statistique à afficher",
        tracked_stats,
        format_func=lambda value: stat_labels[value],
        key="advanced_chart_stat"
    )
    chart_data = stats.dropna(subset=[chart_stat]).head(20).copy()
    if not chart_data.empty:
        chart_data = chart_data.iloc[::-1].copy()
        chart_data["Match"] = range(1, len(chart_data) + 1)
        chart_data["Date affichée"] = chart_data["Date"].astype(str)
        fig_advanced = px.bar(
            chart_data,
            x="Match",
            y=chart_stat,
            hover_data=["Date affichée", "Adversaire"],
            title=f"{stat_labels[chart_stat]} par match (20 derniers matchs)"
        )
        st.plotly_chart(fig_advanced, use_container_width=True)
    else:
        st.info("Aucune donnée disponible pour construire ce graphique.")

    # --------------------------------------------------
    # MODULE DE PREDICTION INDIVIDUELLE (BASELINE STATISTIQUE)
    # --------------------------------------------------

    st.divider()
    st.header("🔮 Prédiction des performances — prochain match")
    st.write(
        "Estimations statistiques construites à partir des performances récentes. "
        "Elles ne tiennent pas encore compte de l'adversaire, du temps de jeu prévu, "
        "des blessures ou des compositions confirmées."
    )

    prediction_stats = ["PTS", "REB", "AST", "3PM"]
    prediction_labels = {
        "PTS": "Points",
        "REB": "Rebonds",
        "AST": "Passes décisives",
        "3PM": "Tirs à 3 points réussis"
    }

    def estimate_next_game(frame, stat):
        """Estimation pondérée des moyennes récentes, sans modèle entraîné."""
        values = frame[stat].dropna().head(20)
        if values.empty:
            return None, 0, None

        windows = [(5, 0.50), (10, 0.30), (20, 0.20)]
        weighted_total = 0.0
        weight_total = 0.0
        for window, weight in windows:
            window_values = values.head(window)
            if not window_values.empty:
                weighted_total += float(window_values.mean()) * weight
                weight_total += weight

        estimate = weighted_total / weight_total if weight_total else None
        recent = values.head(10)
        sample_size = len(recent)
        mean_value = float(recent.mean()) if sample_size else 0.0
        std_value = float(recent.std(ddof=0)) if sample_size else 0.0

        if sample_size >= 2 and mean_value > 0:
            coefficient = std_value / mean_value
        else:
            coefficient = None

        # Indice descriptif de stabilité (pas une probabilité de réussite).
        sample_score = min(sample_size / 10, 1.0) * 60
        if coefficient is None:
            stability_score = 20.0
        else:
            stability_score = 40 * max(0.0, 1.0 - min(coefficient, 1.0))
        confidence_index = round(sample_score + stability_score)

        return estimate, confidence_index, coefficient

    prediction_rows = []
    for stat in prediction_stats:
        estimate, confidence_index, coefficient = estimate_next_game(stats, stat)
        if estimate is not None:
            if confidence_index >= 75:
                confidence_label = "Indice de stabilité élevé"
            elif confidence_index >= 50:
                confidence_label = "Indice de stabilité moyen"
            else:
                confidence_label = "Indice de stabilité faible"

            prediction_rows.append({
                "Statistique": prediction_labels[stat],
                "Estimation prochain match": round(estimate, 1),
                "Indice de stabilité /100": confidence_index,
                "Lecture": confidence_label
            })

    if prediction_rows:
        prediction_col1, prediction_col2, prediction_col3, prediction_col4 = st.columns(4)
        prediction_by_stat = {row["Statistique"]: row for row in prediction_rows}
        prediction_columns = [prediction_col1, prediction_col2, prediction_col3, prediction_col4]
        for column, stat in zip(prediction_columns, prediction_stats):
            label = prediction_labels[stat]
            row = prediction_by_stat.get(label)
            with column:
                if row:
                    unit_label = "pts" if stat == "PTS" else "reb" if stat == "REB" else "passes" if stat == "AST" else "3PM"
                    st.metric(label, f"{row['Estimation prochain match']:.1f} {unit_label}")
                    st.caption(row["Lecture"])
                else:
                    st.metric(label, "N/D")

        st.subheader("Détail des estimations")
        st.dataframe(
            pd.DataFrame(prediction_rows),
            use_container_width=True,
            hide_index=True
        )

        st.subheader("Estimer la fréquence de dépassement d'un seuil")
        probability_stat = st.selectbox(
            "Statistique à étudier",
            prediction_stats,
            format_func=lambda value: prediction_labels[value],
            key="prediction_probability_stat"
        )
        probability_values = stats[probability_stat].dropna().head(20)
        default_prediction_thresholds = {"PTS": 20.0, "REB": 8.0, "AST": 5.0, "3PM": 2.0}
        probability_threshold = st.number_input(
            "Seuil à dépasser",
            min_value=0.0,
            value=default_prediction_thresholds[probability_stat],
            step=1.0,
            key=f"prediction_probability_threshold_{probability_stat}"
        )

        if not probability_values.empty:
            historical_hits = int((probability_values > probability_threshold).sum())
            historical_rate = historical_hits / len(probability_values) * 100
            st.metric(
                "Fréquence observée sur les 20 derniers matchs disponibles",
                f"{historical_rate:.1f} %",
                help="Fréquence historique brute : ce n'est pas une probabilité prédictive calibrée pour le prochain match."
            )
            st.caption(
                f"Le joueur a dépassé ce seuil lors de {historical_hits} match(s) sur "
                f"{len(probability_values)}. Les matchs exactement au seuil ne sont pas comptés."
            )
        else:
            st.info("Pas assez de données pour calculer cette fréquence.")

        st.info(
            "Méthode actuelle : moyenne pondérée des moyennes des 5, 10 et 20 derniers matchs "
            "(poids respectifs : 50 %, 30 % et 20 %). L'indice de stabilité est un repère "
            "descriptif basé sur le volume de données et leur dispersion ; ce n'est pas une "
            "probabilité de justesse. Cette première version ne remplace pas un modèle "
            "entraîné et validé sur des saisons historiques."
        )
    else:
        st.info("Pas assez de statistiques disponibles pour produire une estimation.")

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
