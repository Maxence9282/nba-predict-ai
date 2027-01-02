
import streamlit as st
import pandas as pd
import requests
import re
import unicodedata
import plotly.express as px
from datetime import date, timedelta
import math
import sqlite3
import json
import os
from pathlib import Path
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor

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
def get_player_gamelog(player_id, include_opponent_details=False):
    url = f"{WEB_URL}/athletes/{player_id}/gamelog"
    data = get_json(url)
    return parse_player_gamelog(data, include_opponent_details)


def parse_player_gamelog(data, include_opponent_details=False):
    """Parseur partagé par la fiche individuelle et les lots du tableau du jour."""
    if not isinstance(data,dict) or not data:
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

                opponent = metadata.get("opponent") or game.get("opponent") or {}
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
                if include_opponent_details:
                    opponent_info = opponent if isinstance(opponent, dict) else {}
                    nested = opponent_info.get("team")
                    if isinstance(nested, dict):
                        opponent_info = {**opponent_info, **nested}
                    rows[-1].update({
                        "_event_id": event_id,
                        "_venue": parse_player_venue(metadata, game),
                        "_opponent_id": str(opponent_info.get("id") or ""),
                        "_opponent_aliases": tuple(
                            str(opponent_info[key])
                            for key in ("displayName", "shortDisplayName", "name",
                                        "abbreviation")
                            if opponent_info.get(key)
                        )
                    })
                    if not rows[-1]["Adversaire"]:
                        rows[-1]["Adversaire"] = (
                            opponent_info.get("displayName")
                            or opponent_info.get("abbreviation") or ""
                        )

    df = pd.DataFrame(rows)

    if df.empty:
        return df

    if include_opponent_details:
        # Un identifiant de rencontre est plus précis que la seule date.
        with_id = df[df["_event_id"] != ""].drop_duplicates("_event_id")
        without_id = df[df["_event_id"] == ""].drop_duplicates(["Date", "Adversaire"])
        df = pd.concat([with_id, without_id], ignore_index=True)
    else:
        df = df.drop_duplicates(
            subset=["Date"],
            keep="first"
        )

    return df.sort_values(
        "Date",
        ascending=False
    ).reset_index(drop=True)




# --------------------------------------------------
# ADVERSAIRE AUTOMATIQUE ET PROFIL DEFENSIF
# --------------------------------------------------

@st.cache_data(ttl=1800)
def get_team_next_game(team_id):
    """Cherche le prochain match non terminé dans le calendrier ESPN de l'équipe."""
    data = get_json(f"{BASE_URL}/teams/{team_id}/schedule")
    events = data.get("events", []) if isinstance(data, dict) else []

    now = pd.Timestamp.now(tz="UTC")
    upcoming = []

    for event in events:
        event_date = pd.to_datetime(event.get("date"), utc=True, errors="coerce")
        if pd.isna(event_date) or event_date < now:
            continue

        competitions = event.get("competitions", [])
        if not competitions:
            continue

        competition = competitions[0]
        status_type = competition.get("status", {}).get("type", {})
        if status_type.get("completed") is True:
            continue

        competitors = competition.get("competitors", [])
        opponent = None
        selected_id = str(team_id)
        if not any(str(c.get("team", {}).get("id", "")) == selected_id
                   for c in competitors):
            continue

        for competitor in competitors:
            team_info = competitor.get("team", {})
            competitor_id = str(team_info.get("id", ""))
            if competitor_id and competitor_id != selected_id:
                opponent = team_info
                break

        if opponent:
            upcoming.append({
                "date": event_date,
                "event_id": str(event.get("id") or ""),
                "opponent": opponent.get("displayName") or opponent.get("name") or "Adversaire inconnu",
                "opponent_abbreviation": opponent.get("abbreviation", ""),
                "opponent_id": str(opponent.get("id") or ""),
                "opponent_aliases": tuple(
                    str(opponent[key])
                    for key in ("displayName", "shortDisplayName", "name",
                                "abbreviation")
                    if opponent.get(key)
                ),
                "home_away": (
                    "neutral" if is_neutral_site(event, competition) else
                    next(
                        (normalize_venue(c.get("homeAway")) for c in competitors
                         if str(c.get("team", {}).get("id", "")) == selected_id),
                        ""
                    )
                ),
                "event_name": event.get("name", "")
            })

    if not upcoming:
        return None

    upcoming.sort(key=lambda item: item["date"])
    return upcoming[0]


@st.cache_data(ttl=21600, show_spinner=False)
def get_nba_defensive_team_stats():
    """Récupère les statistiques adverses par équipe depuis NBA Stats.

    Les paramètres complets et les en-têtes NBA Stats sont importants :
    l'API peut refuser une requête si certains paramètres attendus manquent.
    """
    current_year = date.today().year
    season_start = current_year if date.today().month >= 10 else current_year - 1
    season = f"{season_start}-{str(season_start + 1)[-2:]}"

    url = "https://stats.nba.com/stats/leaguedashteamstats"
    params = {
        "Conference": "",
        "DateFrom": "",
        "DateTo": "",
        "Division": "",
        "GameScope": "",
        "GameSegment": "",
        "LastNGames": "0",
        "LeagueID": "00",
        "Location": "",
        "MeasureType": "Opponent",
        "Month": "0",
        "OpponentTeamID": "0",
        "Outcome": "",
        "PORound": "0",
        "PaceAdjust": "N",
        "PerMode": "PerGame",
        "Period": "0",
        "PlayerExperience": "",
        "PlayerPosition": "",
        "PlusMinus": "N",
        "Rank": "N",
        "Season": season,
        "SeasonSegment": "",
        "SeasonType": "Regular Season",
        "ShotClockRange": "",
        "StarterBench": "",
        "TeamID": "0",
        "TwoWay": "",
        "VsConference": "",
        "VsDivision": ""
    }
    headers = {
        "Host": "stats.nba.com",
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "en-US,en;q=0.9",
        "Accept-Encoding": "gzip, deflate, br",
        "Connection": "keep-alive",
        "Referer": "https://www.nba.com/",
        "Origin": "https://www.nba.com",
        "x-nba-stats-origin": "stats",
        "x-nba-stats-token": "true"
    }

    try:
        response = requests.get(
            url,
            params=params,
            headers=headers,
            timeout=(10, 30)
        )
        response.raise_for_status()
        payload = response.json()

        # L'API peut renvoyer un message d'erreur dans un JSON HTTP 200.
        result_sets = payload.get("resultSets", [])
        if isinstance(result_sets, dict):
            result_sets = [result_sets]
        if not result_sets:
            return pd.DataFrame()

        result = result_sets[0]
        columns = result.get("headers", [])
        rows = result.get("rowSet", [])
        if not columns or not rows:
            return pd.DataFrame()

        frame = pd.DataFrame(rows, columns=columns)

        # Vérifie que l'endpoint a bien renvoyé les données d'opposition.
        if "TEAM_NAME" not in frame.columns:
            return pd.DataFrame()

        return frame

    except (requests.RequestException, ValueError, KeyError, TypeError):
        return pd.DataFrame()


def get_team_defensive_profile(team_name):
    """Retourne les valeurs défensives de l'adversaire et les moyennes NBA."""
    frame = get_nba_defensive_team_stats()
    if frame.empty or "TEAM_NAME" not in frame.columns:
        return None, None

    matched = frame[
        frame["TEAM_NAME"].astype(str).str.casefold() == str(team_name).casefold()
    ]
    if matched.empty:
        # Correspondance souple pour les différences mineures de nom.
        matched = frame[
            frame["TEAM_NAME"].astype(str).str.contains(
                re.escape(str(team_name)), case=False, na=False
            )
        ]
    if matched.empty:
        return None, None

    row = matched.iloc[0]
    metrics = {
        "Points encaissés": "OPP_PTS",
        "Rebonds concédés": "OPP_REB",
        "Passes concédées": "OPP_AST",
        "3 points encaissés": "OPP_FG3M",
        "Réussite adverse à 3 points": "OPP_FG3_PCT",
        "Points dans la raquette encaissés": "OPP_PTS_PAINT"
    }

    profile = {}
    league_averages = {}
    for label, column in metrics.items():
        if column in frame.columns:
            value = pd.to_numeric(pd.Series([row.get(column)]), errors="coerce").iloc[0]
            average = pd.to_numeric(frame[column], errors="coerce").mean()
            if pd.notna(value) and pd.notna(average) and average > 0:
                profile[label] = float(value)
                league_averages[label] = float(average)

    if not profile:
        return None, None
    return profile, league_averages


def adjust_projection_for_defense(base_estimate, stat, profile, league_averages):
    """Ajustement modéré selon les statistiques adverses disponibles."""
    if base_estimate is None or not profile or not league_averages:
        return base_estimate, "Aucun ajustement défensif disponible"

    metric_map = {
        "PTS": ["Points dans la raquette encaissés", "Points encaissés"],
        "REB": ["Rebonds concédés"],
        "AST": ["Passes concédées"],
        "3PM": ["3 points encaissés", "Réussite adverse à 3 points"]
    }
    available = [
        key for key in metric_map.get(stat, [])
        if key in profile and key in league_averages and league_averages[key] > 0
    ]
    if not available:
        return base_estimate, "Données défensives indisponibles pour cette statistique"

    ratios = [profile[key] / league_averages[key] for key in available]
    ratio = sum(ratios) / len(ratios)
    factor = max(0.90, min(1.10, 1 + (ratio - 1) * 0.35))
    adjusted = base_estimate * factor

    if factor > 1.005:
        note = "Adversaire plus permissif que la moyenne NBA"
    elif factor < 0.995:
        note = "Adversaire plus solide que la moyenne NBA"
    else:
        note = "Défense proche de la moyenne NBA"
    return adjusted, note


# --------------------------------------------------
# HISTORIQUE DES CONFRONTATIONS
# --------------------------------------------------

def normalize_team_name(value):
    """Correspondance exacte après normalisation, sans recherche partielle."""
    value = unicodedata.normalize("NFKD", str(value or "").casefold())
    return "".join(char for char in value if char.isalnum())


def get_head_to_head(frame, next_game, limit=5):
    """Derniers matchs joués contre l'adversaire identifié par ESPN."""
    if frame.empty or not next_game or "Adversaire" not in frame:
        return frame.iloc[0:0].copy()

    target_id = str(next_game.get("opponent_id") or "")
    aliases = {
        normalize_team_name(name)
        for name in (
            next_game.get("opponent"),
            next_game.get("opponent_abbreviation"),
            *next_game.get("opponent_aliases", ())
        )
        if name
    }
    # Ne pas utiliser des noms de ville ambigus (Los Angeles, New York...).
    # Les noms courts, sigles et noms complets restent autorisés.
    aliases -= {"losangeles", "la", "newyork", "ny"}

    def is_opponent(row):
        row_id = str(row.get("_opponent_id") or "")
        if target_id and row_id:
            return target_id == row_id
        row_aliases = {
            normalize_team_name(name)
            for name in (row.get("Adversaire"), *row.get("_opponent_aliases", ()))
            if name
        }
        return bool(row_aliases & aliases)

    matches = frame.loc[frame.apply(is_opponent, axis=1)].copy()
    if matches.empty:
        return matches
    matches["_played_at"] = matches["Date"].apply(
        lambda value: pd.to_datetime(value, utc=True, errors="coerce")
    )
    now = pd.Timestamp.now(tz="UTC")
    played = matches["_played_at"].notna() & (matches["_played_at"] < now)
    stat_cols = [col for col in ("PTS", "REB", "AST", "3PM") if col in matches]
    if not stat_cols:
        return matches.iloc[0:0]
    played &= matches[stat_cols].notna().any(axis=1)
    if "MIN" in matches:
        # Exclure les matchs explicitement sans temps de jeu, mais garder
        # ceux dont le temps de jeu n'est pas renseigné.
        played &= matches["MIN"].isna() | (matches["MIN"] > 0) | (
            matches[stat_cols].fillna(0).gt(0).any(axis=1)
        )
    return matches.loc[played].sort_values(
        "_played_at", ascending=False
    ).head(limit).reset_index(drop=True)


def adjust_projection_for_head_to_head(base, defense_adjusted, confrontations, stat):
    """Signal historique limité : au moins 3 observations, variation max 5 %."""
    if stat not in confrontations:
        return defense_adjusted, "Historique insuffisant"
    values = confrontations[stat].dropna()
    if len(values) < 3 or base <= 0:
        return defense_adjusted, "Historique insuffisant pour ajuster" if len(values) < 3 else "Base nulle : pas d’ajustement"
    ratio = float(values.mean()) / base
    factor = max(0.95, min(1.05, 1 + 0.20 * (ratio - 1)))
    return defense_adjusted * factor, f"{(factor - 1)*100:+.1f} % ({len(values)} matchs)"



# --------------------------------------------------
# ANALYSE DOMICILE / EXTERIEUR
# --------------------------------------------------

def normalize_venue(value):
    """Normalise uniquement les valeurs explicites du lieu de jeu."""
    raw = str(value or "").strip().casefold().rstrip(".")
    return {
        "home": "home", "vs": "home", "v": "home", "domicile": "home",
        "away": "away", "@": "away", "at": "away", "exterieur": "away",
        "extérieur": "away", "neutral": "neutral", "neutral site": "neutral"
    }.get(raw, "")


def is_neutral_site(*objects):
    return any(
        str(obj.get("neutralSite", "")).strip().lower() in {"true", "1"}
        for obj in objects if isinstance(obj, dict)
    )


def parse_player_venue(metadata, game):
    """Lieu du point de vue du joueur, sans déductions à partir du nom adverse."""
    if is_neutral_site(metadata, game):
        return "neutral"
    reported = {
        normalize_venue(obj.get(key))
        for obj in (metadata, game) if isinstance(obj, dict)
        for key in ("homeAway", "atVs")
    } - {""}
    if "neutral" in reported:
        return "neutral"
    if len(reported) > 1:
        return "conflict"
    return next(iter(reported), "")


@st.cache_data(ttl=1800, show_spinner=False)
def get_team_venue_lookup(team_id):
    """Secours : calendrier ESPN de l'équipe actuelle, indexé par match."""
    data = get_json(f"{BASE_URL}/teams/{team_id}/schedule")
    result = {}
    for event in data.get("events", []):
        event_id = str(event.get("id") or "")
        if not event_id:
            continue
        competitions = event.get("competitions", [])
        if not competitions:
            continue
        competition = competitions[0]
        competitors = competition.get("competitors", [])
        own = [c for c in competitors if str(c.get("team", {}).get("id") or "") == str(team_id)]
        other = [c for c in competitors if str(c.get("team", {}).get("id") or "") and
                 str(c.get("team", {}).get("id")) != str(team_id)]
        if len(own) != 1 or len(other) != 1:
            continue
        opponent = other[0]["team"]
        result[event_id] = (
            str(opponent.get("id") or ""),
            "neutral" if is_neutral_site(event, competition) else normalize_venue(own[0].get("homeAway"))
        )
    return result


def fill_missing_venues(frame, lookup):
    """Ne reprend le calendrier d'équipe que si l'adversaire et le match concordent."""
    frame = frame.copy()
    for idx, row in frame.iterrows():
        if row.get("_venue") != "":
            continue
        record = lookup.get(str(row.get("_event_id") or ""))
        opponent_id = str(row.get("_opponent_id") or "")
        if record and opponent_id and opponent_id == record[0]:
            frame.at[idx, "_venue"] = record[1]
    return frame


def get_venue_splits(frame, limit=10):
    """Jusqu'à 10 matchs joués de chaque côté, hors terrain neutre et lieu inconnu."""
    empty = frame.iloc[0:0].copy()
    if frame.empty or "_venue" not in frame or "Date" not in frame:
        return {"home": empty, "away": empty}, 0, 0
    played = frame.copy()
    played["_played_at"] = played["Date"].apply(
        lambda value: pd.to_datetime(value, utc=True, errors="coerce")
    )
    stat_cols = [col for col in ("PTS", "REB", "AST", "3PM") if col in played]
    if not stat_cols:
        return {"home": empty, "away": empty}, 0, 0
    valid = played["_played_at"].notna() & (played["_played_at"] < pd.Timestamp.now(tz="UTC"))
    valid &= played[stat_cols].notna().any(axis=1)
    if "MIN" in played:
        valid &= played["MIN"].isna() | played["MIN"].gt(0) | played[stat_cols].fillna(0).gt(0).any(axis=1)
    played = played.loc[valid].sort_values("_played_at", ascending=False)
    splits = {
        venue: played.loc[played["_venue"].eq(venue)].head(limit).reset_index(drop=True)
        for venue in ("home", "away")
    }
    unknown = int((~played["_venue"].isin(["home", "away", "neutral"])).sum())
    neutral = int(played["_venue"].eq("neutral").sum())
    return splits, unknown, neutral


def adjust_projection_for_venue(previous, splits, stat, venue):
    """Signal descriptif : 25 % de l'écart relatif au milieu des deux moyennes.
    Minimum 5 valeurs de chaque côté, plafonné à ±5 %.
    """
    if venue not in ("home", "away"):
        return previous, "Lieu inconnu ou terrain neutre"
    home = splits["home"][stat].dropna() if stat in splits["home"] else pd.Series(dtype=float)
    away = splits["away"][stat].dropna() if stat in splits["away"] else pd.Series(dtype=float)
    if len(home) < 5 or len(away) < 5:
        return previous, "Historique insuffisant (5 + 5 requis)"
    home_mean, away_mean = float(home.mean()), float(away.mean())
    midpoint = (home_mean + away_mean) / 2
    if midpoint <= 0:
        return previous, "Moyennes nulles : pas d'ajustement"
    location_mean = home_mean if venue == "home" else away_mean
    factor = max(0.95, min(1.05, 1 + 0.25 * (location_mean / midpoint - 1)))
    return previous * factor, f"{(factor - 1)*100:+.1f} % ({len(home)} D / {len(away)} E)"



# --------------------------------------------------
# BLESSURES ET ABSENCES
# --------------------------------------------------

def injury_text(value):
    if isinstance(value, dict):
        return str(value.get("description") or value.get("name") or value.get("abbreviation") or "")
    return str(value or "")


def normalize_injury_status(value):
    """Statut actuel communiqué par la source, pas un pronostic médical."""
    status = re.sub(r"[^a-z0-9]+", " ", injury_text(value).casefold()).strip()
    if status in {"out", "o", "inactive", "injured reserve", "ir", "suspended",
                  "out for season", "out for the season"}:
        return "out"
    if status in {"doubtful", "d"}:
        return "doubtful"
    if status in {"questionable", "q", "day to day", "dtd", "game time decision", "gtd"}:
        return "questionable"
    if status in {"probable", "p"}:
        return "probable"
    if status in {"available", "active", "healthy"}:
        return "available"
    return "unknown"


INJURY_LABELS = {
    "out": "Absent (statut actuel)",
    "doubtful": "Très incertain",
    "questionable": "Incertain",
    "probable": "Probable",
    "available": "Disponible selon ESPN",
    "unknown": "Statut indéterminé",
    "unlisted": "Non signalé chez ESPN"
}


def parse_injury_report(data):
    """Analyse les groupes identifiés par équipe ; distingue absence de données et liste vide."""
    if not isinstance(data, dict) or not isinstance(data.get("injuries"), list):
        return None
    groups = {}
    any_valid_group = False
    for group in data["injuries"]:
        if not isinstance(group, dict) or not isinstance(group.get("injuries"), list):
            continue
        team = group.get("team") or {}
        if not isinstance(team, dict):
            team = {}
        team_id = str(team.get("id") or group.get("id") or "").strip()
        if not team_id:
            continue
        any_valid_group = True
        rows = groups.setdefault(team_id, [])
        for item in group["injuries"]:
            if not isinstance(item, dict):
                continue
            athlete = item.get("athlete") or {}
            if not isinstance(athlete, dict):
                continue
            player_id = str(athlete.get("id") or "").strip()
            name = athlete.get("displayName") or athlete.get("fullName") or athlete.get("shortName")
            if not player_id and not name:
                continue
            raw_status = injury_text(item.get("status")) or injury_text(item.get("type"))
            details = item.get("details") or {}
            if not isinstance(details, dict):
                details = {}
            reason = (
                details.get("type") or item.get("shortComment")
                or details.get("detail") or item.get("longComment") or ""
            )
            timestamp = pd.to_datetime(item.get("date"), utc=True, errors="coerce")
            rows.append({
                "player_id": player_id, "name": name or f"Joueur {player_id}",
                "status": normalize_injury_status(raw_status),
                "raw_status": raw_status or "Non renseigné",
                "reason": injury_text(reason) or "Non précisé",
                "date": timestamp
            })
    if data["injuries"] and not any_valid_group:
        return None
    # Dédupliquer par joueur ; priorité à la date la plus récente, statut
    # indéterminé si des entrées contemporaines sont contradictoires.
    for team_id, rows in groups.items():
        by_player = {}
        for row in rows:
            key = row["player_id"] or normalize_team_name(row["name"])
            prev = by_player.get(key)
            if prev is None:
                by_player[key] = row
                continue
            a,b = row["date"],prev["date"]
            if pd.notna(a) and (pd.isna(b) or a>b):
                by_player[key] = row
            elif (pd.isna(a) and pd.isna(b) or a==b) and row["status"]!=prev["status"]:
                by_player[key] = {**prev, "status":"unknown", "raw_status":"Statuts contradictoires"}
        groups[team_id] = list(by_player.values())
    return groups


@st.cache_data(ttl=600, show_spinner=False)
def get_nba_injury_report():
    payload = get_json(f"{BASE_URL}/injuries")
    return parse_injury_report(payload), pd.Timestamp.now(tz="UTC")


def find_player_injury(rows, player):
    for row in rows:
        if row["player_id"] and row["player_id"] == str(player["id"]):
            return row
    # Ne pas faire correspondre deux identifiants contradictoires.
    possible = [row for row in rows if not row["player_id"] and
                normalize_team_name(row["name"]) == normalize_team_name(player["name"])]
    return possible[0] if len(possible)==1 else None


def injury_table(rows):
    order = {"out":0, "doubtful":1, "questionable":2, "probable":3, "unknown":4, "available":5}
    return pd.DataFrame([
        {"Joueur":row["name"], "Statut":INJURY_LABELS[row["status"]],
         "Libellé ESPN":row["raw_status"], "Motif signalé":row["reason"],
         "Date source":row["date"].strftime("%d/%m/%Y") if pd.notna(row["date"]) else "N/D"}
        for row in sorted(rows,key=lambda row:(order.get(row["status"],9),row["name"]))
    ])


def parse_boxscore_participation(payload, team_id):
    """Se limite aux joueurs explicitement renseignés dans le boxscore de l'équipe."""
    result = {}
    if not isinstance(payload, dict):
        return result
    competitions = payload.get("header",{}).get("competitions",[])
    if competitions and competitions[0].get("status",{}).get("type",{}).get("completed") is False:
        return result
    for block in payload.get("boxscore",{}).get("players",[]):
        if str(block.get("team",{}).get("id") or "") != str(team_id):
            continue
        for group in block.get("statistics",[]):
            labels = group.get("labels") or group.get("names") or group.get("keys") or []
            minute_idx = next((i for i,k in enumerate(labels) if str(k).casefold() in {"min","minutes"}),None)
            for item in group.get("athletes",[]):
                athlete = item.get("athlete") or {}
                pid = str(athlete.get("id") or "")
                if not pid:
                    continue
                if item.get("didNotPlay") is True:
                    if pid not in result:
                        result[pid] = ("absent", None)
                    continue
                values = item.get("stats") or []
                if minute_idx is None or minute_idx >= len(values):
                    continue
                value = str(values[minute_idx]).strip()
                if ":" in value:
                    try:
                        m,sec = value.split(":",1)
                        minutes = float(m)+float(sec)/60
                    except ValueError:
                        minutes = None
                else:
                    minutes = number_value(value)
                if minutes is not None and 0<minutes<=70:
                    result[pid] = ("played", minutes)
    return result


@st.cache_data(ttl=3600, show_spinner=False)
def get_recent_boxscores(team_id, event_ids):
    """Requêtes bornées, parallèles ; aucune absence n'est déduite d'un joueur non listé."""
    def fetch(event_id):
        return parse_boxscore_participation(get_json(f"{BASE_URL}/summary?event={event_id}"),team_id)
    with ThreadPoolExecutor(max_workers=4) as executor:
        return list(executor.map(fetch,event_ids[:12]))


def get_recent_played_event_ids(frame, limit=12):
    if frame.empty or "_event_id" not in frame or "MIN" not in frame:
        return ()
    dates=frame["Date"].apply(lambda value:pd.to_datetime(value,utc=True,errors="coerce"))
    eligible=frame.loc[dates.notna() & dates.lt(pd.Timestamp.now(tz="UTC")) & frame["MIN"].gt(0)].copy()
    eligible["_parsed_date"]=dates.loc[eligible.index]
    eligible=eligible.sort_values("_parsed_date",ascending=False)
    return tuple(dict.fromkeys(str(v) for v in eligible["_event_id"] if str(v).isdigit()))[:limit]


def teammate_minutes_signal(boxscores, player_id, teammate_id):
    with_player,without_player=[],[]
    for game in boxscores:
        target=game.get(str(player_id))
        teammate=game.get(str(teammate_id))
        if not target or target[0]!="played" or not teammate:
            continue
        if teammate[0]=="played":
            with_player.append(target[1])
        elif teammate[0]=="absent":
            without_player.append(target[1])
    with_mean=sum(with_player)/len(with_player) if with_player else None
    without_mean=sum(without_player)/len(without_player) if without_player else None
    factor=None
    if len(with_player)>=3 and len(without_player)>=3:
        pooled=(sum(with_player)+sum(without_player))/(len(with_player)+len(without_player))
        if pooled>0:
            factor=max(.95,min(1.05,1+.25*(without_mean/pooled-1)))
    return {"with_n":len(with_player),"without_n":len(without_player),
            "with_mean":with_mean,"without_mean":without_mean,"factor":factor}



# --------------------------------------------------
# DEFENSE RECENTE - SOURCE ESPN (SANS NBA STATS)
# --------------------------------------------------

DEFENSE_METRICS = {
    "Points encaissés": "points",
    "Points dans la raquette encaissés": "paint",
    "Rebonds concédés": "rebounds",
    "Passes concédées": "assists",
    "3 points encaissés": "three_made",
    "Tirs à 3 points tentés par l'adversaire": "three_attempted",
    "Réussite adverse à 3 points": "three_pct"
}


def fetch_defense_json(url):
    # Requêtes en lecture seule et délais courts pour éviter de bloquer Streamlit.
    try:
        response = requests.get(url, headers=HEADERS, timeout=(3, 7))
        response.raise_for_status()
        data = response.json()
        return data if isinstance(data, dict) else {}
    except (requests.RequestException, ValueError):
        return {}


def defense_number(value):
    if isinstance(value, dict):
        value = value.get("value", value.get("displayValue"))
    n = number_value(value)
    return float(n) if n is not None and math.isfinite(n) and n >= 0 else None


def collect_completed_nba_games(events, allowed_team_ids):
    """Matchs NBA terminés, identifiés par évènement et par équipe."""
    games = {}
    now = pd.Timestamp.now(tz="UTC")
    allowed = {str(x) for x in allowed_team_ids}
    for event in events:
        if not isinstance(event, dict):
            continue
        event_id = str(event.get("id") or "")
        when = pd.to_datetime(event.get("date"), utc=True, errors="coerce")
        if not event_id.isdigit() or pd.isna(when) or when >= now:
            continue
        season_type = (event.get("season") or {}).get("type")
        if season_type is not None and str(season_type) not in {"2", "3"}:
            continue
        competitions = event.get("competitions") or []
        if not competitions:
            continue
        comp = competitions[0]
        status = (comp.get("status") or event.get("status") or {}).get("type", {})
        if status.get("completed") is not True:
            continue
        if status.get("name") in {"STATUS_CANCELED", "STATUS_POSTPONED", "STATUS_FORFEIT"}:
            continue
        scores = {}
        for competitor in comp.get("competitors", []):
            team_id = str(competitor.get("team", {}).get("id") or "")
            if team_id in allowed:
                scores[team_id] = defense_number(competitor.get("score"))
        if len(scores) != 2 or any(v is None or v <= 0 for v in scores.values()):
            continue
        games[event_id] = {"id":event_id, "date":when, "scores":scores}
    return sorted(games.values(), key=lambda g:g["date"], reverse=True)


def parse_team_offensive_totals(summary):
    """Les totaux offensifs d'une équipe sont les chiffres concédés par l'autre."""
    result = {}
    if not isinstance(summary, dict):
        return result
    for block in (summary.get("boxscore") or {}).get("teams", []):
        team_id = str(block.get("team", {}).get("id") or "")
        if not team_id:
            continue
        values = {}
        for stat in block.get("statistics", []):
            if not isinstance(stat, dict):
                continue
            raw = stat.get("displayValue")
            if raw is None or raw == "":
                raw = stat.get("value")
            for key in ("name", "label", "displayName", "abbreviation"):
                name = stat.get(key)
                if name:
                    values[normalize_team_name(name)] = raw

        def pick(*aliases):
            for alias in aliases:
                n = defense_number(values.get(normalize_team_name(alias)))
                if n is not None:
                    return n
            return None

        made = pick("threePointFieldGoalsMade","threePointersMade","3PM")
        attempted = pick("threePointFieldGoalsAttempted","threePointersAttempted","3PA")
        for key in ("threePointFieldGoalsMade-threePointFieldGoalsAttempted",
                    "threePointFieldGoals","3PT","3PT FG","3P"):
            raw = values.get(normalize_team_name(key))
            if isinstance(raw, str):
                pair = re.fullmatch(r"\s*(\d+)\s*[-–/]\s*(\d+)\s*", raw)
                if pair:
                    m,a = map(int,pair.groups())
                    if 0 <= m <= a:
                        if made is None: made = float(m)
                        if attempted is None: attempted = float(a)
                    break
        if made is not None and attempted is not None and made>attempted:
            made,attempted=None,None
        result[team_id] = {
            "paint":pick("pointsInPaint","paintPoints","Points in Paint","PTS in Paint"),
            "rebounds":pick("totalRebounds","rebounds","REB","Total Rebounds"),
            "assists":pick("assists","AST"),
            "three_made":made,
            "three_attempted":attempted
        }
    return result


def defense_rows_for_game(game, summary):
    teams=list(game["scores"])
    totals=parse_team_offensive_totals(summary)
    rows=[]
    for own,other in ((teams[0],teams[1]),(teams[1],teams[0])):
        stats=totals.get(other,{})
        rows.append({
            "event_id":game["id"],"team_id":own,"date":game["date"],
            "points":game["scores"][other],
            "paint":stats.get("paint"),"rebounds":stats.get("rebounds"),
            "assists":stats.get("assists"),"three_made":stats.get("three_made"),
            "three_attempted":stats.get("three_attempted")
        })
    return rows


@st.cache_data(ttl=3600, show_spinner=False)
def get_espn_defense_sample(allowed_team_ids):
    """Fenêtre récente de 10 jours, au maximum 80 rencontres, cache partagé entre joueurs."""
    today=pd.Timestamp.now(tz="America/New_York").date()
    start=today-timedelta(days=9)
    url=f"{BASE_URL}/scoreboard?dates={start:%Y%m%d}-{today:%Y%m%d}&limit=200"
    data=fetch_defense_json(url)
    events=data.get("events") or []
    # Certaines réponses du calendrier par intervalle peuvent être vides.
    if not events:
        days=[start+timedelta(days=i) for i in range(10)]
        def day_events(day):
            return fetch_defense_json(f"{BASE_URL}/scoreboard?dates={day:%Y%m%d}&limit=100").get("events") or []
        with ThreadPoolExecutor(max_workers=5) as executor:
            events=[event for batch in executor.map(day_events,days) for event in batch]
    games=collect_completed_nba_games(events,allowed_team_ids)
    games=[g for g in games if start <= g["date"].tz_convert("America/New_York").date() <= today] if games else []
    selected=games[:80]
    def fetch(game):
        summary=fetch_defense_json(f"{BASE_URL}/summary?event={game['id']}")
        return defense_rows_for_game(game,summary)
    with ThreadPoolExecutor(max_workers=8) as executor:
        rows=[row for batch in executor.map(fetch,selected) for row in batch]
    frame=pd.DataFrame(rows)
    return frame, {"start":start,"end":today,"games":len(selected),"eligible":len(games)}


def summarize_defense_sample(frame, team_id):
    """Moyennes par équipe-match, comparaison dans le même échantillon NBA."""
    if frame.empty or "team_id" not in frame:
        return [], {}, {}
    frame=frame.copy()
    for col in ("points","paint","rebounds","assists","three_made","three_attempted"):
        if col in frame:
            frame[col]=pd.to_numeric(frame[col],errors="coerce")
    own=frame.loc[frame["team_id"].astype(str)==str(team_id)].copy()
    table=[]; profile={}; league={}
    def metric_values(part, metric):
        if metric=="three_pct":
            if not {"three_made","three_attempted"}.issubset(part.columns):
                return None,0,0
            valid=part.loc[part["three_made"].notna() & part["three_attempted"].notna() &
                           part["three_attempted"].gt(0) &
                           part["three_made"].le(part["three_attempted"])]
            if valid.empty:
                return None,0,0
            value=100*valid["three_made"].sum()/valid["three_attempted"].sum()
        else:
            if metric not in part:
                return None,0,0
            valid=part.loc[part[metric].notna()]
            if valid.empty:
                return None,0,0
            value=valid[metric].mean()
        return float(value),len(valid),valid["team_id"].nunique()

    for label,metric in DEFENSE_METRICS.items():
        av,n,_=metric_values(own,metric)
        ref,m,team_count=metric_values(frame,metric)
        if av is None and ref is None:
            continue
        adequate=av is not None and ref is not None and ref>0 and n>=3 and m>=20 and team_count>=15
        difference=(av/ref-1)*100 if av is not None and ref is not None and ref>0 else None
        table.append({
            "Indicateur":label+(" (%)" if metric=="three_pct" else ""),
            "Adversaire":round(av,2) if av is not None else None,
            "Moyenne NBA (échantillon)":round(ref,2) if ref is not None else None,
            "Écart relatif":f"{difference:+.1f} %" if difference is not None else "N/D",
            "Matchs adversaire":n,"Observations NBA":m,"Équipes NBA":team_count,
            "Calcul": "Exploitable" if adequate else "Échantillon insuffisant"
        })
        if adequate:
            profile[label]=av
            league[label]=ref
    return table,profile,league



# --------------------------------------------------
# SUIVI DES PREDICTIONS - JOURNAL AVANT MATCH
# --------------------------------------------------

TRACKING_MODEL = "ESPN-defense-h2h-lieu-v1"
TRACKING_STATS = ("PTS","REB","AST","3PM")
TRACKING_STAGES = ("base","defense","confrontations","final")
TRACKING_COLUMNS = {
    "base":"Projection de base", "defense":"Après défense",
    "confrontations":"Après confrontations", "final":"Projection ajustée"
}
TRACKING_DB = os.environ.get(
    "NBA_PREDICT_DB_PATH",
    str(Path(__file__).resolve().with_name("nba_predictions.sqlite3"))
)


def tracking_number(value):
    # Valeur manquante ou non finie : elle ne doit jamais être convertie en 0.
    if isinstance(value,bool):
        return None
    try:
        n=float(value)
        return n if math.isfinite(n) and n>=0 else None
    except (ValueError,TypeError):
        return None


def tracking_timestamp(value):
    try:
        t=pd.to_datetime(value,utc=True,errors="coerce")
        return t if isinstance(t,pd.Timestamp) and pd.notna(t) else None
    except (TypeError,ValueError,OverflowError):
        return None


def validate_tracking_snapshot(raw):
    """Validation de schéma/chronologie. Un fichier importé n'est pas une preuve d'horodatage."""
    if not isinstance(raw,dict):
        raise ValueError("Format de prédiction invalide.")
    ids={}
    for key in ("event_id","player_id","team_id","opponent_id"):
        value=str(raw.get(key) or "")
        if not value.isdigit() or len(value)>20:
            raise ValueError("Identifiant ESPN invalide.")
        ids[key]=value
    if ids["team_id"]==ids["opponent_id"]:
        raise ValueError("Les équipes doivent être distinctes.")
    saved=tracking_timestamp(raw.get("saved_at"))
    game=tracking_timestamp(raw.get("game_at"))
    if saved is None or game is None or saved>=game or saved>pd.Timestamp.now(tz="UTC"):
        raise ValueError("La prédiction doit être horodatée avant le match.")
    forecasts={}
    for stat,stage_values in (raw.get("forecasts") or {}).items() if isinstance(raw.get("forecasts"),dict) else ():
        if stat not in TRACKING_STATS or not isinstance(stage_values,dict):
            continue
        stages={key:tracking_number(stage_values.get(key)) for key in TRACKING_STAGES}
        if all(v is not None and v<=300 for v in stages.values()):
            forecasts[stat]=stages
    if not forecasts:
        raise ValueError("Aucune projection exploitable.")
    return {**ids, "saved_at":saved.isoformat(),"game_at":game.isoformat(),
            "player":str(raw.get("player") or ids["player_id"])[:150],
            "team":str(raw.get("team") or ids["team_id"])[:150],
            "opponent":str(raw.get("opponent") or ids["opponent_id"])[:150],
            "model":str(raw.get("model") or "inconnu")[:100],
            "forecasts":forecasts}


def verify_pregame_schedule(payload,event_id,team_id,opponent_id,expected_date,now=None):
    """Vérification fraîche du calendrier à l'enregistrement, jamais après le début."""
    now=now if now is not None else pd.Timestamp.now(tz="UTC")
    expected=tracking_timestamp(expected_date)
    if expected is None or now>=expected:
        return False
    if not isinstance(payload,dict):
        return False
    for event in payload.get("events") or []:
        if str(event.get("id") or "")!=str(event_id):
            continue
        when=tracking_timestamp(event.get("date"))
        if when is None or when!=expected or when<=now:
            return False
        for competition in event.get("competitions") or []:
            status=(competition.get("status") or event.get("status") or {}).get("type") or {}
            ids={str(c.get("team",{}).get("id") or "") for c in competition.get("competitors",[])}
            is_pre=status.get("state")=="pre" or status.get("name")=="STATUS_SCHEDULED"
            blocked=status.get("name") in {"STATUS_POSTPONED","STATUS_CANCELED","STATUS_SUSPENDED","STATUS_DELAYED"}
            if ids=={str(team_id),str(opponent_id)} and is_pre and not blocked and status.get("completed") is not True:
                return True
    return False


def create_prediction_snapshot(next_game,team,player,rows,labels,pregame_payload,now=None):
    now=now if now is not None else pd.Timestamp.now(tz="UTC")
    if not next_game or not verify_pregame_schedule(
            pregame_payload,next_game.get("event_id"),team["id"],
            next_game.get("opponent_id"),next_game.get("date"),now):
        raise ValueError("Impossible de confirmer que ce match n'a pas commencé (ou que l'horaire est inchangé). Réactualise le calendrier.")
    by_label={row["Statistique"]:row for row in rows}
    forecasts={}
    for stat,label in labels.items():
        row=by_label.get(label)
        if row:
            forecasts[stat]={stage:row.get(col) for stage,col in TRACKING_COLUMNS.items()}
    return validate_tracking_snapshot({
        "event_id":next_game["event_id"],"player_id":player["id"],"team_id":team["id"],
        "opponent_id":next_game["opponent_id"],"saved_at":now.isoformat(),
        "game_at":next_game["date"],"player":player["name"],"team":team["name"],
        "opponent":next_game["opponent"],"model":TRACKING_MODEL,"forecasts":forecasts
    })


def tracking_connection(path=None):
    conn=sqlite3.connect(path or TRACKING_DB,timeout=10)
    try:
        conn.execute("""CREATE TABLE IF NOT EXISTS predictions (
            event_id TEXT NOT NULL, player_id TEXT NOT NULL, snapshot TEXT NOT NULL,
            result TEXT, source TEXT NOT NULL DEFAULT 'local',
            PRIMARY KEY (event_id, player_id)
        )""")
        conn.commit()
        return conn
    except Exception:
        conn.close()
        raise


def save_tracking_snapshot(snapshot,path=None,source="local"):
    snap=validate_tracking_snapshot(snapshot)
    # Premier enregistrement conservé : aucune réécriture après connaissance du résultat.
    with closing(tracking_connection(path)) as conn,conn:
        cursor=conn.execute(
            "INSERT OR IGNORE INTO predictions(event_id,player_id,snapshot,source) VALUES(?,?,?,?)",
            (snap["event_id"],snap["player_id"],json.dumps(snap,ensure_ascii=False,allow_nan=False),source)
        )
        return cursor.rowcount==1


def load_tracking_records(path=None):
    with closing(tracking_connection(path)) as conn:
        return [{"snapshot":json.loads(raw),"result":json.loads(result) if result else None,"source":source}
                for raw,result,source in conn.execute(
                    "SELECT snapshot,result,source FROM predictions ORDER BY rowid DESC")]


def save_tracking_result(snapshot,result,path=None):
    with closing(tracking_connection(path)) as conn, conn:
        conn.execute("UPDATE predictions SET result=? WHERE event_id=? AND player_id=? AND result IS NULL",
                     (json.dumps(result,ensure_ascii=False,allow_nan=False),snapshot["event_id"],snapshot["player_id"]))


def export_tracking_backup(records):
    # Les résultats sont inclus pour consultation, mais seront revérifiés après restauration.
    return json.dumps({"schema":1,"records":records},ensure_ascii=False,indent=2,allow_nan=False)


def import_tracking_backup(contents,path=None):
    if len(contents)>4_000_000:
        raise ValueError("Sauvegarde trop volumineuse (4 Mo maximum).")
    payload=json.loads(contents)
    if not isinstance(payload,dict) or payload.get("schema")!=1 or not isinstance(payload.get("records"),list):
        raise ValueError("Format de sauvegarde non reconnu.")
    if len(payload["records"])>5000:
        raise ValueError("Sauvegarde limitée à 5 000 prédictions.")
    snapshots=[validate_tracking_snapshot(row.get("snapshot")) for row in payload["records"] if isinstance(row,dict)]
    if len(snapshots)!=len(payload["records"]):
        raise ValueError("Entrée de sauvegarde non reconnue.")
    # Import atomique ; ne jamais écraser une prédiction existante ni faire confiance à un résultat importé.
    with closing(tracking_connection(path)) as conn,conn:
        inserted=0
        for snap in snapshots:
            cur=conn.execute(
                "INSERT OR IGNORE INTO predictions(event_id,player_id,snapshot,source) VALUES(?,?,?,'imported')",
                (snap["event_id"],snap["player_id"],json.dumps(snap,ensure_ascii=False,allow_nan=False))
            )
            inserted+=cur.rowcount
    return inserted,len(snapshots)-inserted


def parse_tracking_result(payload,snapshot):
    """Résultat du match exact, seulement s'il est terminé et joueur explicitement joué/DNP."""
    if not isinstance(payload,dict):
        return None
    header=payload.get("header") or {}
    event_id=str(header.get("id") or "")
    if event_id and event_id!=snapshot["event_id"]:
        return None
    comps=header.get("competitions") or []
    if not comps:
        return None
    comp=comps[0]
    comp_id=str(comp.get("id") or "")
    if not event_id and comp_id and comp_id!=snapshot["event_id"]:
        return None
    ids={str(c.get("team",{}).get("id") or c.get("id") or "") for c in comp.get("competitors",[])}
    if ids and ids!={snapshot["team_id"],snapshot["opponent_id"]}:
        return None
    status=(comp.get("status") or {}).get("type") or {}
    if status.get("name") in {"STATUS_CANCELED","STATUS_CANCELLED"}:
        return {"status":"cancelled","actuals":{}}
    if status.get("completed") is not True:
        return None
    if status.get("name") in {"STATUS_POSTPONED","STATUS_FORFEIT","STATUS_SUSPENDED"}:
        return None
    actuals={};played=False;dnp=False
    for block in (payload.get("boxscore") or {}).get("players",[]):
        if str(block.get("team",{}).get("id") or "")!=snapshot["team_id"]:
            continue
        for group in block.get("statistics",[]):
            labels=group.get("labels") or group.get("names") or group.get("keys") or []
            for athlete in group.get("athletes",[]):
                if str((athlete.get("athlete") or {}).get("id") or "")!=snapshot["player_id"]:
                    continue
                if athlete.get("didNotPlay") is True:
                    dnp=True
                    continue
                values={normalize_team_name(key):v for key,v in zip(labels,athlete.get("stats") or [])}
                def lookup(*keys):
                    for key in keys:
                        val=tracking_number(values.get(normalize_team_name(key)))
                        if val is not None:
                            return val
                    return None
                minutes=lookup("MIN","minutes")
                raw_min=values.get("min") or values.get("minutes")
                if minutes is None and isinstance(raw_min,str) and ":" in raw_min:
                    try:
                        mm,ss=raw_min.split(":",1)
                        minutes=float(mm)+float(ss)/60
                    except ValueError:
                        minutes=None
                stats={"PTS":lookup("PTS","points"),
                       "REB":lookup("REB","totalRebounds","rebounds"),
                       "AST":lookup("AST","assists"),
                       "3PM":lookup("3PM","threePointFieldGoalsMade")}
                if stats["3PM"] is None:
                    for key in ("3PT","3P","threePointFieldGoalsMade-threePointFieldGoalsAttempted"):
                        raw=values.get(normalize_team_name(key))
                        if isinstance(raw,str):
                            pair=re.fullmatch(r"\s*(\d+)\s*[-–/]\s*(\d+)\s*",raw)
                            if pair:
                                made,attempted=map(int,pair.groups())
                                if made<=attempted:
                                    stats["3PM"]=float(made)
                                break
                if (minutes is not None and minutes>0) or any(v is not None and v>0 for v in stats.values()):
                    played=True
                actuals.update({k:v for k,v in stats.items() if v is not None})
    if played:
        # Réévaluer plus tard les feuilles incomplètes ; ne figer que les statistiques nécessaires.
        if all(stat in actuals for stat in snapshot["forecasts"]):
            return {"status":"played","actuals":actuals}
        return None
    if dnp:
        return {"status":"dnp","actuals":{}}
    return None


@st.cache_data(ttl=300,show_spinner=False)
def fetch_tracking_summaries(event_ids):
    def fetch(event_id):
        return event_id,fetch_defense_json(f"{BASE_URL}/summary?event={event_id}")
    with ThreadPoolExecutor(max_workers=5) as executor:
        return dict(executor.map(fetch,event_ids[:25]))


def refresh_tracking_results(records,path=None,offset=0):
    now=pd.Timestamp.now(tz="UTC")
    pending=[r for r in records if r["result"] is None and
             tracking_timestamp(r["snapshot"]["game_at"]) <= now]
    # Les rencontres récentes d'abord, limite par lot pour préserver la rapidité.
    pending.sort(key=lambda r:r["snapshot"]["game_at"],reverse=True)
    all_ids=tuple(dict.fromkeys(r["snapshot"]["event_id"] for r in pending))
    if not all_ids:
        return 0
    start=offset%len(all_ids) if len(all_ids)>25 else 0
    ids=(all_ids[start:]+all_ids[:start])[:25]
    payloads=fetch_tracking_summaries(ids)
    count=0
    for record in pending:
        snap=record["snapshot"]
        result=parse_tracking_result(payloads.get(snap["event_id"]),snap)
        if result is not None:
            save_tracking_result(snap,result,path)
            count+=1
    return count


def tracking_evaluation(records):
    rows=[]
    for record in records:
        result=record.get("result") or {}
        if result.get("status")!="played":
            continue
        snap=record["snapshot"]
        for stat,stages in snap["forecasts"].items():
            actual=tracking_number(result.get("actuals",{}).get(stat))
            if actual is None:
                continue
            row={"Joueur":snap["player"],"Adversaire":snap["opponent"],
                 "Date":snap["game_at"][:10],"Statistique":stat,
                 "Réel":actual,"Source":record.get("source","local"),
                 "Modèle":snap["model"]}
            row.update({s:stages[s] for s in TRACKING_STAGES})
            for stage in TRACKING_STAGES:
                row["err_"+stage]=stages[stage]-actual
            rows.append(row)
    return pd.DataFrame(rows)


def tracking_metrics(evaluation):
    """MAE / RMSE / biais par statistique, mêmes observations pour toutes les étapes."""
    summary=[];factors=[]
    if evaluation.empty:
        return pd.DataFrame(),pd.DataFrame()
    for stat,group in evaluation.groupby("Statistique",sort=False):
        row={"Statistique":stat,"N":len(group)}
        for stage,title in (("base","MAE base"),("defense","MAE après défense"),
                            ("confrontations","MAE après confrontations"),("final","MAE finale")):
            row[title]=round(float(group["err_"+stage].abs().mean()),2)
        row["RMSE finale"]=round(float((group["err_final"].pow(2).mean())**.5),2)
        row["Biais final"]=round(float(group["err_final"].mean()),2)
        row["Gain MAE (base − finale)"]=round(float(group["err_base"].abs().mean()-group["err_final"].abs().mean()),2)
        summary.append(row)
        for previous,current,title in (("base","defense","Défense"),("defense","confrontations","Confrontations"),
                                       ("confrontations","final","Domicile / extérieur")):
            changed=group.loc[(group[previous]-group[current]).abs()>1e-8]
            if changed.empty:
                continue
            before=changed["err_"+previous].abs().mean()
            after=changed["err_"+current].abs().mean()
            factors.append({"Statistique":stat,"Facteur":title,"N ajustées":len(changed),
                            "MAE avant":round(float(before),2),"MAE après":round(float(after),2),
                            "Gain MAE":round(float(before-after),2)})
    return pd.DataFrame(summary),pd.DataFrame(factors)


def estimate_next_game(frame, stat):
    values = frame[stat].dropna().head(20)
    if values.empty:
        return None, 0, None

    weighted_total = 0.0
    weight_total = 0.0
    for window, weight in [(5, 0.50), (10, 0.30), (20, 0.20)]:
        window_values = values.head(window)
        if not window_values.empty:
            weighted_total += float(window_values.mean()) * weight
            weight_total += weight

    estimate = weighted_total / weight_total if weight_total else None
    recent = values.head(10)
    sample_size = len(recent)
    mean_value = float(recent.mean()) if sample_size else 0.0
    std_value = float(recent.std(ddof=0)) if sample_size else 0.0
    coefficient = std_value / mean_value if sample_size >= 2 and mean_value > 0 else None

    sample_score = min(sample_size / 10, 1.0) * 60
    stability_score = (
        40 * max(0.0, 1.0 - min(coefficient, 1.0))
        if coefficient is not None else 20.0
    )
    return estimate, round(sample_score + stability_score), coefficient

def build_prediction_rows(player_stats, prediction_stats, prediction_labels,
                          defense_profile, league_averages, confrontations, venue_splits,
                          next_venue, scenario_factor=None):
    """Moteur unique utilisé par les deux écrans ; méthode et arrondis inchangés."""
    prediction_rows = []
    for stat in prediction_stats:
        base_estimate, stability, coefficient = estimate_next_game(player_stats, stat)
        if base_estimate is None:
            continue
        adjusted_estimate, defense_note = adjust_projection_for_defense(
            base_estimate, stat, defense_profile, league_averages
        )
        h2h_estimate, h2h_note = adjust_projection_for_head_to_head(
            base_estimate, adjusted_estimate, confrontations, stat
        )
        final_estimate, venue_note = adjust_projection_for_venue(
            h2h_estimate, venue_splits, stat, next_venue
        )
        prediction_rows.append({
            "Statistique": prediction_labels[stat],
            "Projection de base": round(base_estimate, 1),
            "Après défense": round(adjusted_estimate, 1),
            "Après confrontations": round(h2h_estimate, 1),
            "Projection ajustée": round(final_estimate, 1),
            "Indice de stabilité /100": stability,
            "Impact défensif": defense_note,
            "Impact confrontations": h2h_note,
            "Impact domicile / extérieur": venue_note
        })
        if scenario_factor is not None:
            prediction_rows[-1]["Scénario si coéquipier absent"] = round(final_estimate*scenario_factor,1)

    return prediction_rows



# --------------------------------------------------
# TABLEAU DE BORD DES PREDICTIONS DU JOUR
# --------------------------------------------------

DAILY_LABELS = {
    "PTS":"Points","REB":"Rebonds","AST":"Passes décisives","3PM":"Tirs à 3 points réussis"
}
DAILY_BATCH_SIZE = 32


def parse_daily_games(payload, allowed_team_ids, now=None):
    now=now if now is not None else pd.Timestamp.now(tz="UTC")
    allowed={str(x) for x in allowed_team_ids}
    matchups={}
    for event in payload.get("events",[]) if isinstance(payload,dict) else []:
        if not isinstance(event,dict):
            continue
        eid=str(event.get("id") or "")
        when=tracking_timestamp(event.get("date"))
        if not eid.isdigit() or when is None or when<=now:
            continue
        for competition in event.get("competitions") or []:
            status=(competition.get("status") or event.get("status") or {}).get("type") or {}
            if status.get("completed") is True or not (
                status.get("state")=="pre" or status.get("name")=="STATUS_SCHEDULED"
            ) or status.get("name") in {"STATUS_POSTPONED","STATUS_CANCELED","STATUS_DELAYED","STATUS_SUSPENDED"}:
                continue
            sides={}
            for c in competition.get("competitors",[]):
                team=c.get("team") or {}
                tid=str(team.get("id") or "")
                location=normalize_venue(c.get("homeAway"))
                if tid not in allowed or location not in ("home","away"):
                    continue
                sides[location]={"id":tid,"name":team.get("displayName") or team.get("name") or tid,
                                 "abbreviation":team.get("abbreviation",""),
                                 "aliases":tuple(str(team[k]) for k in ("displayName","shortDisplayName","name","abbreviation") if team.get(k))}
            if set(sides)=={"home","away"} and sides["home"]["id"]!=sides["away"]["id"]:
                matchups[eid]={"event_id":eid,"date":when,"home":sides["home"],"away":sides["away"],
                               "neutral":is_neutral_site(event,competition)}
    return sorted(matchups.values(),key=lambda g:(g["date"],g["event_id"]))


@st.cache_data(ttl=300,show_spinner=False)
def get_daily_games(game_date,allowed_team_ids):
    payload=fetch_defense_json(f"{BASE_URL}/scoreboard?dates={game_date:%Y%m%d}&limit=100")
    return parse_daily_games(payload,allowed_team_ids),isinstance(payload.get("events"),list)


def daily_match_label(game):
    return f"{game['away']['name']} – {game['home']['name']} · {game['date'].tz_convert('Europe/Paris').strftime('%d/%m %H:%M')}"


def parse_daily_roster(payload):
    """Ne collecte que les athlètes du roster, et non les entraîneurs ou adversaires."""
    players={}
    if not isinstance(payload,dict):
        return []
    def walk(item):
        if isinstance(item,list):
            for value in item:
                walk(value)
            return
        if not isinstance(item,dict):
            return
        athlete=item.get("athlete")
        if isinstance(athlete,dict):
            walk(athlete)
        pid=str(item.get("id") or "")
        name=item.get("fullName") or item.get("displayName")
        if pid.isdigit() and isinstance(name,str) and not any(k in item for k in ("items","athletes","players")):
            players[pid]={"id":pid,"name":name}
        for key in ("athletes","items","players"):
            if key in item:
                walk(item[key])
    walk(payload.get("athletes") or [])
    if not players:
        team=payload.get("team") or {}
        if isinstance(team,dict):
            walk(team.get("athletes") or team.get("roster") or [])
        walk(payload.get("roster") or [])
    return sorted(players.values(),key=lambda p:p["name"].casefold())


@st.cache_data(ttl=1800,show_spinner=False)
def get_daily_rosters(team_ids):
    def fetch(tid):
        return tid,parse_daily_roster(fetch_defense_json(f"{BASE_URL}/teams/{tid}/roster"))
    with ThreadPoolExecutor(max_workers=6) as executor:
        return dict(executor.map(fetch,team_ids))


def make_daily_candidates(games,rosters):
    candidates=[]
    for game in games:
        for location,other_location in (("away","home"),("home","away")):
            team=game[location]
            opponent=game[other_location]
            next_game={"event_id":game["event_id"],"date":game["date"],"opponent":opponent["name"],
                       "opponent_id":opponent["id"],"opponent_abbreviation":opponent["abbreviation"],
                       "opponent_aliases":opponent["aliases"],
                       "home_away":"neutral" if game["neutral"] else location}
            for player in rosters.get(team["id"],[]):
                candidates.append({"team":team,"player":player,"game":next_game})
    # Un même joueur ne peut être présent qu'une fois pour une rencontre.
    counts={}
    for candidate in candidates:
        key=(candidate["game"]["event_id"],candidate["player"]["id"])
        counts[key]=counts.get(key,0)+1
    return [candidate for candidate in candidates if counts[(candidate["game"]["event_id"],candidate["player"]["id"])]==1]


@st.cache_data(ttl=1800,show_spinner=False)
def get_daily_histories(player_ids):
    def fetch(pid):
        try:
            payload=fetch_defense_json(f"{WEB_URL}/athletes/{pid}/gamelog")
            return pid,parse_player_gamelog(payload,True)
        except (ValueError,TypeError,KeyError,AttributeError):
            return pid,pd.DataFrame()
    with ThreadPoolExecutor(max_workers=8) as executor:
        return dict(executor.map(fetch,player_ids))


def calculate_daily_player(candidate,history,defense_profile,league_averages,injuries,venue_lookup):
    if history is None or history.empty:
        return None
    stats=history.copy()
    for col in ("PTS","REB","AST","MIN","3PM","3PA"):
        if col not in stats:
            stats[col]=None
        stats[col]=pd.to_numeric(stats[col],errors="coerce")
    # Même historique et même moteur que la fiche individuelle.
    if "_venue" in stats and stats["_venue"].eq("").any():
        stats=fill_missing_venues(stats,venue_lookup)
    game=candidate["game"]
    head=get_head_to_head(stats,game)
    splits,_,_=get_venue_splits(stats)
    rows=build_prediction_rows(stats,list(DAILY_LABELS),DAILY_LABELS,defense_profile,league_averages,
                               head,splits,game["home_away"])
    if not rows:
        return None
    own_injuries=(injuries or {}).get(candidate["team"]["id"],[])
    injury=find_player_injury(own_injuries,candidate["player"])
    status=injury["status"] if injury else ("unlisted" if injuries is not None else "unknown")
    return {**candidate,"rows":rows,"status":status,"calculated_at":pd.Timestamp.now(tz="UTC")}


def calculate_daily_batch(candidates,defense_frame,injury_groups):
    histories=get_daily_histories(tuple(sorted({c["player"]["id"] for c in candidates})))
    lookups={};defenses={};results=[];skipped=0
    for candidate in candidates:
        game=candidate["game"]
        if tracking_timestamp(game["date"])<=pd.Timestamp.now(tz="UTC"):
            skipped+=1
            continue
        team_id=candidate["team"]["id"]
        opponent_id=game["opponent_id"]
        frame=histories.get(candidate["player"]["id"])
        if frame is None or frame.empty:
            skipped+=1
            continue
        if team_id not in lookups and "_venue" in frame and frame["_venue"].eq("").any():
            lookups[team_id]=get_team_venue_lookup(team_id)
        if opponent_id not in defenses:
            _,profile,league=summarize_defense_sample(defense_frame,opponent_id)
            defenses[opponent_id]=(profile,league)
        try:
            record=calculate_daily_player(candidate,frame,*defenses[opponent_id],injury_groups,lookups.get(team_id,{}))
        except (ValueError,TypeError,KeyError,AttributeError):
            record=None
        if record:
            results.append(record)
        else:
            skipped+=1
    return results,skipped


def daily_display_row(record,stat):
    lookup={r["Statistique"]:r for r in record["rows"]}
    current=lookup.get(DAILY_LABELS[stat],{})
    row={"Joueur":record["player"]["name"],"Équipe":record["team"]["name"],
         "Adversaire":record["game"]["opponent"],
         "Match (Paris)":record["game"]["date"].tz_convert("Europe/Paris").strftime("%d/%m %H:%M"),
         "Lieu":{"home":"Domicile","away":"Extérieur","neutral":"Neutre"}.get(record["game"]["home_away"],"N/D"),
         "Disponibilité ESPN":INJURY_LABELS.get(record["status"],"Inconnue"),
         "Projection de base (stat.)":current.get("Projection de base"),
         "Après défense (stat.)":current.get("Après défense"),
         "Stabilité /100 (stat.)":current.get("Indice de stabilité /100"),
         "Impact défensif (stat.)":current.get("Impact défensif","N/D")}
    for key,label in DAILY_LABELS.items():
        row[key]=lookup.get(label,{}).get("Projection ajustée")
    return row


def filter_daily_records(records,stat,team_id="",query="",minimum_stability=0,include_out=False,now=None):
    now=now if now is not None else pd.Timestamp.now(tz="UTC")
    selected=[]
    for record in records:
        if record["game"]["date"]<=now or (team_id and record["team"]["id"]!=team_id):
            continue
        if query.strip() and normalize_team_name(query) not in normalize_team_name(record["player"]["name"]):
            continue
        if not include_out and record["status"]=="out":
            continue
        row=daily_display_row(record,stat)
        if row[stat] is None or (row["Stabilité /100 (stat.)"] or 0)<minimum_stability:
            continue
        selected.append((record,row))
    return sorted(selected,key=lambda p:(-p[1][stat],-(p[1]["Stabilité /100 (stat.)"] or 0),p[1]["Joueur"]))


def bulk_save_daily_records(records):
    team_ids=tuple(sorted({r["team"]["id"] for r in records}))
    def fetch(tid):
        return tid,fetch_defense_json(f"{BASE_URL}/teams/{tid}/schedule")
    with ThreadPoolExecutor(max_workers=5) as executor:
        schedules=dict(executor.map(fetch,team_ids))
    saved=duplicates=failed=0
    for record in records:
        try:
            snapshot=create_prediction_snapshot(record["game"],record["team"],record["player"],
                record["rows"],DAILY_LABELS,schedules.get(record["team"]["id"],{}))
            if save_tracking_snapshot(snapshot):
                saved+=1
            else:
                duplicates+=1
        except (ValueError,sqlite3.Error,OSError):
            failed+=1
    return saved,duplicates,failed



# --------------------------------------------------
# PRONO DU JOUR - COTES REELLES / QUOTA GRATUIT
# --------------------------------------------------

ODDS_ROOT="https://api.the-odds-api.com/v4/sports/basketball_nba"
ODDS_TEAM_MARKETS="h2h,spreads,totals"
ODDS_PLAYER_MARKETS={"player_points":"PTS","player_rebounds":"REB","player_assists":"AST","player_threes":"3PM"}
ODDS_DAILY_BUDGET=15
ODDS_MIN_PRICE=1.70
ODDS_MIN_OBSERVATIONS=12


def read_odds_key():
    value=os.environ.get("ODDS_API_KEY","").strip()
    if value:
        return value
    try:
        return str(st.secrets.get("ODDS_API_KEY","") or "").strip()
    except Exception:
        return ""


def get_odds_once(day,job,endpoint,params,cost,api_key):
    """Réservation SQLite atomique avant l'appel : 1 appel par tâche et journée NBA."""
    day=str(day)
    checked=pd.Timestamp.now(tz="UTC").isoformat()
    def init(conn):
        conn.execute("""CREATE TABLE IF NOT EXISTS odds_daily_cache (
            day TEXT NOT NULL, job TEXT NOT NULL, checked TEXT NOT NULL,
            reserved INTEGER NOT NULL, remaining INTEGER, status TEXT NOT NULL,
            payload TEXT, PRIMARY KEY(day,job)
        )""")
        conn.commit()
    with closing(tracking_connection()) as conn:
        init(conn)
        conn.execute("BEGIN IMMEDIATE")
        row=conn.execute("SELECT payload,status,checked,remaining FROM odds_daily_cache WHERE day=? AND job=?",(day,job)).fetchone()
        if row:
            conn.commit()
            return {"data":json.loads(row[0]) if row[0] else None,"status":row[1],"checked":row[2],"remaining":row[3]}
        if endpoint is None:
            conn.commit()
            return {"data":None,"status":"skipped","checked":checked,"remaining":None}
        spent=conn.execute("SELECT COALESCE(SUM(reserved),0) FROM odds_daily_cache WHERE day=?",(day,)).fetchone()[0]
        remaining=conn.execute("SELECT remaining FROM odds_daily_cache WHERE day=? AND remaining IS NOT NULL ORDER BY checked DESC LIMIT 1",(day,)).fetchone()
        if spent+cost>ODDS_DAILY_BUDGET or (remaining and remaining[0]<cost):
            conn.commit()
            return {"data":None,"status":"quota","checked":checked,"remaining":remaining[0] if remaining else None}
        conn.execute("INSERT INTO odds_daily_cache(day,job,checked,reserved,status) VALUES(?,?,?,?,?)",(day,job,checked,cost,"pending"))
        conn.commit()
    result=None;status="unavailable";left=None
    try:
        r=requests.get(ODDS_ROOT+endpoint,params={**params,"apiKey":api_key},timeout=(4,12))
        try:
            left=int(r.headers.get("x-requests-remaining",""))
        except (ValueError,TypeError):
            left=None
        if r.status_code==200:
            result=r.json()
            status="ok" if isinstance(result,(dict,list)) else "unavailable"
            if status!="ok":
                result=None
        elif r.status_code in (401,403):
            status="auth"
        elif r.status_code in (429,402):
            status="quota"
    except (requests.RequestException,ValueError):
        pass
    with closing(tracking_connection()) as conn,conn:
        conn.execute("UPDATE odds_daily_cache SET payload=?,status=?,remaining=? WHERE day=? AND job=?",
                     (json.dumps(result,ensure_ascii=False) if result is not None else None,status,left,day,job))
    return {"data":result,"status":status,"checked":checked,"remaining":left}


def odds_team_names(team):
    names={normalize_team_name(v) for v in (team.get("name"),team.get("abbreviation"),*team.get("aliases",())) if v}
    if "laclippers" in names or "losangelesclippers" in names:
        names.update({"laclippers","losangelesclippers"})
    if "lalakers" in names or "losangeleslakers" in names:
        names.update({"lalakers","losangeleslakers"})
    return names


def match_odds_event(event, games, now=None):
    if not isinstance(event,dict):
        return None
    now=now if now is not None else pd.Timestamp.now(tz="UTC")
    when=tracking_timestamp(event.get("commence_time"))
    if when is None or when<=now:
        return None
    home=normalize_team_name(event.get("home_team"))
    away=normalize_team_name(event.get("away_team"))
    candidates=[g for g in games if g["date"]>now
                and abs((g["date"]-when).total_seconds())<=7200
                and home in odds_team_names(g["home"])
                and away in odds_team_names(g["away"])]
    return candidates[0] if len(candidates)==1 else None


def half_point(value):
    try:
        number=float(value)
        return number if math.isfinite(number) and abs((number*2)%2-1)<1e-8 else None
    except (ValueError,TypeError):
        return None


def market_selections(event,game,checked,region,player=False):
    """Marchés complets uniquement ; lignes entières exclues (risque de remboursement)."""
    output=[]
    checked_at=tracking_timestamp(checked)
    if checked_at is None:
        return output
    for book in event.get("bookmakers",[]) if isinstance(event,dict) else []:
        book_name=str(book.get("title") or book.get("key") or "").strip()
        if not book_name:
            continue
        for market in book.get("markets") or []:
            key=market.get("key")
            if player and key not in ODDS_PLAYER_MARKETS or not player and key not in ("h2h","spreads","totals"):
                continue
            updated=tracking_timestamp(market.get("last_update") or book.get("last_update"))
            # Ne jamais retenir une cote déjà ancienne lors de la récupération.
            if updated is not None and abs((checked_at-updated).total_seconds())>3600:
                continue
            outcomes=market.get("outcomes") or []
            for outcome in outcomes:
                price=tracking_number(outcome.get("price"))
                if price is None or price<ODDS_MIN_PRICE or price>100:
                    continue
                name=str(outcome.get("name") or "")
                normalized=name.casefold()
                line=half_point(outcome.get("point")) if key!="h2h" else None
                if key!="h2h" and line is None:
                    continue
                selection={"event_id":game["event_id"],"game":game,"market":key,
                           "bookmaker":book_name,"region":region,"odds":price,
                           "line":line,"checked_at":checked_at.isoformat(),
                           "market_updated":updated.isoformat() if updated is not None else None}
                if player:
                    desc=str(outcome.get("description") or "").strip()
                    if not desc or normalized not in ("over","under"):
                        continue
                    # Chaque ligne doit proposer les deux sens dans la même source.
                    opposite="under" if normalized=="over" else "over"
                    if not any(str(o.get("name","")).casefold()==opposite and
                               normalize_team_name(o.get("description"))==normalize_team_name(desc) and
                               half_point(o.get("point"))==line and
                               (tracking_number(o.get("price")) or 0)>1 for o in outcomes):
                        continue
                    selection.update({"kind":"player","player_name":desc,"stat":ODDS_PLAYER_MARKETS[key],"direction":normalized})
                elif key=="totals":
                    if normalized not in ("over","under"):
                        continue
                    opposite="under" if normalized=="over" else "over"
                    if not any(str(o.get("name","")).casefold()==opposite and half_point(o.get("point"))==line
                               and (tracking_number(o.get("price")) or 0)>1 for o in outcomes):
                        continue
                    selection.update({"kind":"team","direction":normalized})
                else:
                    if normalize_team_name(name) in odds_team_names(game["home"]):
                        side="home"
                    elif normalize_team_name(name) in odds_team_names(game["away"]):
                        side="away"
                    else:
                        continue
                    other="away" if side=="home" else "home"
                    # H2H à deux issues seulement (basketball avec prolongations).
                    if key=="h2h" and len(outcomes)!=2:
                        continue
                    if not any(normalize_team_name(o.get("name")) in odds_team_names(game[other])
                               and (tracking_number(o.get("price")) or 0)>1
                               and (key=="h2h" or half_point(o.get("point"))==-line) for o in outcomes):
                        continue
                    selection.update({"kind":"team","side":side})
                output.append(selection)
    return output


def prepare_team_model(frame):
    """Estimation collective simple, résidus chronologiques sans utiliser le match évalué."""
    history={};margin_residuals=[];total_residuals=[]
    if frame.empty or not {"event_id","team_id","date","points"}.issubset(frame.columns):
        return history,margin_residuals,total_residuals
    def score_forecast(a,b,min_match=2):
        va,vb=history.get(a,[]),history.get(b,[])
        if len(va)<min_match or len(vb)<min_match:
            return None
        a_off=sum(x[0] for x in va[-10:])/len(va[-10:])
        a_def=sum(x[1] for x in va[-10:])/len(va[-10:])
        b_off=sum(x[0] for x in vb[-10:])/len(vb[-10:])
        b_def=sum(x[1] for x in vb[-10:])/len(vb[-10:])
        return (a_off+b_def)/2,(b_off+a_def)/2
    games=[]
    for _,part in frame.groupby("event_id"):
        if len(part)!=2 or part["team_id"].nunique()!=2:
            continue
        rows=part.sort_values("team_id").to_dict("records")
        first,second=rows
        a,b=str(first["team_id"]),str(second["team_id"])
        # Points de l'adversaire dans chaque ligne défensive.
        a_score,b_score=tracking_number(second["points"]),tracking_number(first["points"])
        when=tracking_timestamp(first["date"])
        if a_score is None or b_score is None or when is None or when>=pd.Timestamp.now(tz="UTC"):
            continue
        games.append((when,a,b,a_score,b_score))
    for _,a,b,a_score,b_score in sorted(games,key=lambda x:x[0]):
        forecast=score_forecast(a,b)
        if forecast is not None:
            margin_residuals.append((a_score-b_score)-(forecast[0]-forecast[1]))
            total_residuals.append((a_score+b_score)-(forecast[0]+forecast[1]))
        history.setdefault(a,[]).append((a_score,b_score))
        history.setdefault(b,[]).append((b_score,a_score))
    return history,margin_residuals,total_residuals


def team_selection_samples(selection,team_model):
    history,margin_residuals,total_residuals=team_model
    game=selection["game"]
    ids=sorted((game["home"]["id"],game["away"]["id"]))
    a,b=ids
    va,vb=history.get(a,[]),history.get(b,[])
    if len(va)<3 or len(vb)<3:
        return [],None
    a_off=sum(x[0] for x in va[-10:])/len(va[-10:])
    a_def=sum(x[1] for x in va[-10:])/len(va[-10:])
    b_off=sum(x[0] for x in vb[-10:])/len(vb[-10:])
    b_def=sum(x[1] for x in vb[-10:])/len(vb[-10:])
    pa,pb=(a_off+b_def)/2,(b_off+a_def)/2
    if selection["market"]=="totals":
        projected=pa+pb
        samples=[round(projected+e) for e in total_residuals]
        good=[v>selection["line"] if selection["direction"]=="over" else v<selection["line"] for v in samples]
    else:
        direction=1 if game[selection["side"]]["id"]==a else -1
        projected=direction*(pa-pb)
        samples=[round(direction*(pa-pb+e)) for e in margin_residuals]
        if selection["market"]=="h2h":
            good=[v>0 for v in samples if v!=0]
        else:
            good=[v+selection["line"]>0 for v in samples]
    return good,projected


def rolling_player_residuals(frame,stat):
    """Erreurs rétrospectives de la moyenne pondérée, uniquement matchs précédents."""
    if frame.empty or stat not in frame or "Date" not in frame:
        return []
    valid=frame.copy()
    valid["_t"]=valid["Date"].apply(tracking_timestamp)
    valid[stat]=pd.to_numeric(valid[stat],errors="coerce")
    valid=valid.loc[valid["_t"].notna() & valid["_t"].lt(pd.Timestamp.now(tz="UTC")) & valid[stat].notna()]
    if "MIN" in valid:
        mins=pd.to_numeric(valid["MIN"],errors="coerce")
        valid=valid.loc[mins.isna() | mins.gt(0) | valid[stat].gt(0)]
    valid=valid.sort_values("_t").reset_index(drop=True)
    values=valid[stat].tolist()
    errors=[]
    for i in range(5,len(values)):
        older=list(reversed(values[max(0,i-20):i]))
        base=sum(weight*(sum(older[:n])/len(older[:n])) for n,weight in ((5,.5),(10,.3),(20,.2)))
        error=values[i]-base
        if math.isfinite(error):
            errors.append(error)
    return errors[-30:]


def recorded_player_residuals(records,player_id,stat):
    errors=[]
    for record in records:
        snap=record["snapshot"];res=record.get("result") or {}
        if (record.get("source")=="local" and snap["model"]==TRACKING_MODEL and
            snap["player_id"]==str(player_id) and res.get("status")=="played" and stat in snap["forecasts"]):
            actual=tracking_number(res.get("actuals",{}).get(stat))
            if actual is not None:
                errors.append((snap["game_at"],actual-snap["forecasts"][stat]["final"]))
    return [v for _,v in sorted(errors)[-30:]]


def score_prono_selection(selection,hits,projected,method):
    # Lissage simple et borne de sélection, pas une probabilité validée.
    n=len(hits)
    if n<ODDS_MIN_OBSERVATIONS or projected is None or not math.isfinite(projected):
        return None
    p=(sum(hits)+1)/(n+2)
    implied=1/selection["odds"]
    # Ne pas retenir une fréquence estimée inférieure au seuil implicite de la cote.
    if p<implied+.02:
        return None
    # Borne de Wilson à 80 % : repère prudent, pas un intervalle garanti
    # (les observations ne sont ni indépendantes ni identiquement distribuées).
    z=1.28155
    observed=sum(hits)/n
    lower=(observed+z*z/(2*n)-z*math.sqrt(observed*(1-observed)/n+z*z/(4*n*n)))/(1+z*z/n)
    return {**selection,"estimate":p,"observations":n,"hits":int(sum(hits)),
            "lower":lower,"projected":projected,"method":method}


def choose_daily_prono(candidates,now=None):
    now=now if now is not None else pd.Timestamp.now(tz="UTC")
    eligible=[c for c in candidates if c["game"]["date"]>now and c["odds"]>=ODDS_MIN_PRICE and
              (now-tracking_timestamp(c["checked_at"])).total_seconds()<=12*3600]
    # Priorité à la fréquence estimée ; départage par échantillon puis cote.
    return max(eligible,key=lambda c:(c["estimate"],c["observations"],c["odds"])) if eligible else None


def fetch_daily_prono_inputs(day,games,key):
    """Un instantané collectif et trois matchs individuels, une seule fois par journée."""
    collective=get_odds_once(day,"collective","/odds",
        {"regions":"eu","markets":ODDS_TEAM_MARKETS,"oddsFormat":"decimal","dateFormat":"iso"},3,key)
    events=get_odds_once(day,"events","/events",{"dateFormat":"iso"},0,key)
    selections=[];statuses=[collective["status"],events["status"]]
    remaining=collective.get("remaining")
    for event in collective.get("data") or []:
        game=match_odds_event(event,games)
        if game:
            selections.extend(market_selections(event,game,collective["checked"],"EU"))
    # Réserver des emplacements fixes par jour. Même si des matchs commencent
    # entre deux visites, jamais plus de trois requêtes payantes de props.
    eligible=[]
    for event in events.get("data") or []:
        game=match_odds_event(event,games)
        eid=str(event.get("id") or "") if isinstance(event,dict) else ""
        if game and re.fullmatch(r"[a-zA-Z0-9_-]{1,80}",eid):
            eligible.append((game["date"],eid,event,game))
    eligible.sort(key=lambda x:(x[0],x[1]))
    for slot in range(3):
        endpoint="/events/"+eligible[slot][1]+"/odds" if slot<len(eligible) else None
        props=get_odds_once(day,f"props_{slot}",endpoint,
            {"regions":"us","markets":",".join(ODDS_PLAYER_MARKETS),"oddsFormat":"decimal","dateFormat":"iso"},4,key)
        statuses.append(props["status"])
        if props.get("remaining") is not None:
            remaining=props["remaining"]
        # Une place peut contenir l'instantané d'un autre match déjà commencé.
        payload=props.get("data")
        if isinstance(payload,dict):
            matched=match_odds_event(payload,games)
            if matched:
                selections.extend(market_selections(payload,matched,props["checked"],"US",player=True))
    return selections,statuses,remaining


@st.cache_data(ttl=1800,show_spinner=False)
def calculate_prono_day(day,team_ids,_key):
    games,available=get_daily_games(day,team_ids)
    now=pd.Timestamp.now(tz="UTC")
    games=[g for g in games if g["date"]>now]
    if not available or not games:
        return {"candidates":[],"message":"Aucune rencontre à venir ou calendrier ESPN indisponible.","remaining":None,"markets":0}
    selections,statuses,remaining=fetch_daily_prono_inputs(day,games,_key)
    if not selections:
        message=("Clé The Odds API refusée : vérifie ODDS_API_KEY dans les Secrets." if "auth" in statuses
                 else "Quota de cotes atteint." if "quota" in statuses else
                 "Aucune cote fraîche éligible reçue pour les rencontres du jour.")
        return {"candidates":[],"message":message,"remaining":remaining,"markets":0}
    defense_frame,_=get_espn_defense_sample(team_ids)
    team_model=prepare_team_model(defense_frame)
    scored=[]
    for selection in selections:
        if selection["kind"]=="team":
            hits,projected=team_selection_samples(selection,team_model)
            value=score_prono_selection(selection,hits,projected,"Scores collectifs récents et résidus chronologiques ESPN")
            if value:
                scored.append(value)
    player_selections=[x for x in selections if x["kind"]=="player"]
    if player_selections:
        wanted_game_ids={x["event_id"] for x in player_selections}
        selected_games=[g for g in games if g["event_id"] in wanted_game_ids]
        selected_team_ids=tuple(sorted({g[side]["id"] for g in selected_games for side in ("home","away")}))
        rosters=get_daily_rosters(selected_team_ids)
        candidates=make_daily_candidates(selected_games,rosters)
        indexed={}
        for candidate in candidates:
            k=(candidate["game"]["event_id"],normalize_team_name(candidate["player"]["name"]))
            indexed.setdefault(k,[]).append(candidate)
        matching={}
        for selection in player_selections:
            k=(selection["event_id"],normalize_team_name(selection["player_name"]))
            if len(indexed.get(k,[]))==1:
                matching[k]=indexed[k][0]
        # Ne charger que les joueurs effectivement cotés, par lots.
        histories={}
        pids=sorted({c["player"]["id"] for c in matching.values()})
        for i in range(0,len(pids),DAILY_BATCH_SIZE):
            histories.update(get_daily_histories(tuple(pids[i:i+DAILY_BATCH_SIZE])))
        injuries,_=get_nba_injury_report()
        try:
            journal=load_tracking_records()
        except (sqlite3.Error,OSError,ValueError):
            journal=[]
        lookups={};profiles={};calculated={}
        for k,candidate in matching.items():
            tid=candidate["team"]["id"];oid=candidate["game"]["opponent_id"]
            frame=histories.get(candidate["player"]["id"])
            if frame is None or frame.empty:
                continue
            # Une absence signalée ou une incertitude explicite ne doit pas
            # devenir un prono conditionnel présenté comme si le joueur était disponible.
            if injuries is None:
                continue
            injury=find_player_injury(injuries.get(tid,[]),candidate["player"])
            if injury and injury["status"] not in ("available","probable"):
                continue
            if tid not in lookups and "_venue" in frame and frame["_venue"].eq("").any():
                lookups[tid]=get_team_venue_lookup(tid)
            if oid not in profiles:
                _,p,l=summarize_defense_sample(defense_frame,oid)
                profiles[oid]=(p,l)
            try:
                result=calculate_daily_player(candidate,frame,*profiles[oid],injuries,lookups.get(tid,{}))
                if result:
                    calculated[k]=(result,frame)
            except (TypeError,ValueError,KeyError,AttributeError):
                continue
        residual_cache={}
        for selection in player_selections:
            k=(selection["event_id"],normalize_team_name(selection["player_name"]))
            if k not in calculated:
                continue
            result,frame=calculated[k]
            stat=selection["stat"]
            row=next((x for x in result["rows"] if x["Statistique"]==DAILY_LABELS[stat]),None)
            if not row:
                continue
            projected=tracking_number(row["Projection ajustée"])
            if projected is None:
                continue
            residual_key=(result["player"]["id"],stat)
            if residual_key not in residual_cache:
                errors=recorded_player_residuals(journal,residual_key[0],stat)
                if len(errors)>=ODDS_MIN_OBSERVATIONS:
                    method="Résidus du journal avant match (projections ajustées)"
                else:
                    errors=rolling_player_residuals(frame,stat)
                    method="Résidus historiques de la moyenne pondérée (approximation non calibrée)"
                residual_cache[residual_key]=(errors,method)
            errors,method=residual_cache[residual_key]
            samples=[max(0,round(projected+e)) for e in errors]
            hits=[v>selection["line"] if selection["direction"]=="over" else v<selection["line"] for v in samples]
            val=score_prono_selection(selection,hits,projected,method)
            if val:
                val["player_name"]=result["player"]["name"]
                val["team_name"]=result["team"]["name"]
                val["player_id"]=str(result["player"]["id"])
                val["team_id"]=str(result["team"]["id"])
                val["status"]=result["status"]
                scored.append(val)
    return {"candidates":scored,"message":"Aucune sélection suffisamment étayée avec une cote ≥ 1,70.",
            "remaining":remaining,"markets":len(selections)}


def describe_prono(selection):
    line=selection.get("line")
    if selection["kind"]=="player":
        sign="Plus de" if selection["direction"]=="over" else "Moins de"
        return f"{selection['player_name']} — {sign} {line:g} {DAILY_LABELS[selection['stat']].lower()}"
    if selection["market"]=="h2h":
        return f"Victoire {selection['game'][selection['side']]['name']}"
    if selection["market"]=="spreads":
        return f"{selection['game'][selection['side']]['name']} — handicap {line:+g}"
    sign="Plus de" if selection["direction"]=="over" else "Moins de"
    return f"{sign} {line:g} points (total du match)"



# --------------------------------------------------
# PERFORMANCE DU PRONO DU JOUR
# --------------------------------------------------

PRONO_TRACKING_MODEL = "prono-v1"
PRONO_STATUS = {"won":"Gagné","lost":"Perdu","void":"Annulé / non joué","pending":"En attente"}


def prono_connection():
    conn=tracking_connection()
    try:
        conn.execute("""CREATE TABLE IF NOT EXISTS daily_prono_journal (
            day TEXT PRIMARY KEY, snapshot TEXT NOT NULL, result TEXT
        )""")
        conn.commit()
        return conn
    except Exception:
        conn.close()
        raise


def prono_record(day):
    with closing(prono_connection()) as conn:
        row=conn.execute("SELECT snapshot,result FROM daily_prono_journal WHERE day=?",(str(day),)).fetchone()
    return {"snapshot":json.loads(row[0]),"result":json.loads(row[1]) if row[1] else None} if row else None


def load_prono_records():
    with closing(prono_connection()) as conn:
        rows=conn.execute("SELECT snapshot,result FROM daily_prono_journal ORDER BY day").fetchall()
    return [{"snapshot":json.loads(s),"result":json.loads(r) if r else None} for s,r in rows]


def freeze_daily_prono(day,choice,now=None):
    """Un seul choix par journée NBA, figé avant match, même en cas de visites concurrentes."""
    now=now if now is not None else pd.Timestamp.now(tz="UTC")
    existing=prono_record(day)
    if existing is not None:
        return existing
    game=choice["game"]
    at=tracking_timestamp(game["date"])
    checked=tracking_timestamp(choice["checked_at"])
    odds=tracking_number(choice["odds"])
    p=tracking_number(choice["estimate"])
    if (at is None or checked is None or not checked<=now<at or
            (now-checked).total_seconds()>43200 or
            odds is None or odds<ODDS_MIN_PRICE or p is None or not 0<p<1):
        return None
    if str(at.tz_convert("America/New_York").date())!=str(day):
        return None
    ids={side:str(game[side]["id"]) for side in ("home","away")}
    if not all(v.isdigit() for v in [str(game["event_id"]),*ids.values()]) or ids["home"]==ids["away"]:
        return None
    snap={"day":str(day),"event_id":str(game["event_id"]),"game_at":at.isoformat(),
          "saved_at":now.isoformat(),"checked_at":checked.isoformat(),
          "home_id":ids["home"],"away_id":ids["away"],"home":game["home"]["name"],"away":game["away"]["name"],
          "kind":choice["kind"],"market":choice["market"],"selection":describe_prono(choice),
          "odds":odds,"estimate":p,"bookmaker":choice["bookmaker"],"region":choice["region"],
          "line":choice.get("line"),"side":choice.get("side"),"direction":choice.get("direction"),
          "projected":float(choice["projected"]),"observations":int(choice["observations"]),
          "hits":int(choice["hits"]),"method":choice["method"],"model":PRONO_TRACKING_MODEL}
    if choice["kind"]=="player":
        if str(choice.get("team_id")) not in ids.values() or not str(choice.get("player_id","")).isdigit():
            return None
        snap.update(player_id=str(choice["player_id"]),team_id=str(choice["team_id"]),
                    player_name=choice["player_name"],stat=choice["stat"])
    with closing(prono_connection()) as conn,conn:
        conn.execute("INSERT OR IGNORE INTO daily_prono_journal(day,snapshot) VALUES(?,?)",
                     (str(day),json.dumps(snap,ensure_ascii=False,allow_nan=False)))
    return prono_record(day)


def parse_prono_result(payload,snap):
    """Résultat ESPN du match et du marché exacts ; aucune donnée absente n'est un zéro."""
    if not isinstance(payload,dict):
        return None
    header=payload.get("header") or {}
    comps=header.get("competitions") or []
    if not comps:
        return None
    comp=comps[0]
    event_id=str(header.get("id") or comp.get("id") or "")
    if event_id!=snap["event_id"] or (comp.get("id") and str(comp["id"])!=event_id):
        return None
    competitors=comp.get("competitors") or []
    ids={str(c.get("team",{}).get("id") or c.get("id") or "") for c in competitors}
    if ids!={snap["home_id"],snap["away_id"]} or len(competitors)!=2:
        return None
    status=(comp.get("status") or {}).get("type") or {}
    name=status.get("name")
    if name in {"STATUS_CANCELED","STATUS_CANCELLED"}:
        return {"status":"void","actual":None,"detail":"Match annulé"}
    if status.get("completed") is not True or name in {"STATUS_POSTPONED","STATUS_FORFEIT","STATUS_SUSPENDED","STATUS_ABANDONED"}:
        return None
    if snap["kind"]=="player":
        tid=snap["team_id"]
        player_snap={"event_id":snap["event_id"],"team_id":tid,
                     "opponent_id":snap["away_id"] if tid==snap["home_id"] else snap["home_id"],
                     "player_id":snap["player_id"],"forecasts":{snap["stat"]:0}}
        actuals=parse_tracking_result(payload,player_snap)
        if actuals is None:
            return None
        if actuals["status"]=="dnp":
            return {"status":"void","actual":None,"detail":"Joueur non entré en jeu"}
        if actuals["status"]!="played":
            return None
        actual=tracking_number(actuals["actuals"].get(snap["stat"]))
        if actual is None:
            return None
        delta=actual-snap["line"]
        won=delta>0 if snap["direction"]=="over" else delta<0
        detail=f"{actual:g} {DAILY_LABELS[snap['stat']].lower()}"
    else:
        scores={str(c.get("team",{}).get("id") or c.get("id") or ""):tracking_number(c.get("score")) for c in competitors}
        home,away=scores[snap["home_id"]],scores[snap["away_id"]]
        if home is None or away is None or home==away or not home.is_integer() or not away.is_integer():
            return None
        detail=f"{snap['away']} {away:g} – {home:g} {snap['home']}"
        if snap["market"]=="totals":
            actual=home+away
            delta=actual-snap["line"]
            won=delta>0 if snap["direction"]=="over" else delta<0
        else:
            actual=(home-away) if snap["side"]=="home" else (away-home)
            delta=actual+(snap["line"] if snap["market"]=="spreads" else 0)
            won=delta>0
    return {"status":"void" if delta==0 else "won" if won else "lost",
            "actual":actual,"detail":detail}


def refresh_prono_results(records,offset=0):
    now=pd.Timestamp.now(tz="UTC")
    pending=[r for r in records if r["result"] is None and tracking_timestamp(r["snapshot"]["game_at"])<=now]
    pending.sort(key=lambda r:r["snapshot"]["game_at"],reverse=True)
    ids=tuple(dict.fromkeys(r["snapshot"]["event_id"] for r in pending))
    if not ids:
        return 0
    start=offset%len(ids) if len(ids)>25 else 0
    payloads=fetch_tracking_summaries((ids[start:]+ids[:start])[:25])
    count=0
    with closing(prono_connection()) as conn,conn:
        for record in pending:
            snap=record["snapshot"]
            result=parse_prono_result(payloads.get(snap["event_id"]),snap)
            if result is not None:
                result["checked_at"]=now.isoformat()
                cur=conn.execute("UPDATE daily_prono_journal SET result=? WHERE day=? AND result IS NULL",
                                 (json.dumps(result,ensure_ascii=False,allow_nan=False),snap["day"]))
                count+=cur.rowcount
    return count


def prono_performance(records):
    """Bilan théorique à une unité fictive par sélection réglée ; exclusions explicites."""
    rows=[];balance=0.
    won=lost=void=pending=0;estimates=[];outcomes=[]
    for record in sorted(records,key=lambda r:r["snapshot"]["day"]):
        snap=record["snapshot"];res=record["result"] or {}
        status=res.get("status","pending")
        pnl=None
        if status=="won":
            won+=1;pnl=snap["odds"]-1
        elif status=="lost":
            lost+=1;pnl=-1.
        elif status=="void":
            void+=1;pnl=0.
        else:
            pending+=1
        if status in ("won","lost"):
            estimates.append(snap["estimate"]);outcomes.append(int(status=="won"))
        if pnl is not None:
            balance+=pnl
        rows.append({"Journée NBA":snap["day"],"Pronostic":snap["selection"],"Cote relevée":snap["odds"],
                     "Fréquence estimée (%)":round(snap["estimate"]*100,1),"Bookmaker":snap["bookmaker"],
                     "Projection":round(snap["projected"],2),"Valeur réelle":res.get("actual"),
                     "Résultat":res.get("detail",""),"Statut":PRONO_STATUS.get(status,"En attente"),
                     "Bilan simulé (u)":pnl,"Cumul simulé (u)":balance if pnl is not None else None,
                     "Enregistré (UTC)":snap["saved_at"],"Modèle":snap["model"]})
    settled=won+lost
    return pd.DataFrame(rows),{"total":len(records),"won":won,"lost":lost,"void":void,"pending":pending,
        "rate":won/settled if settled else None,"net":balance,"yield":balance/settled if settled else None,
        "mean_estimate":sum(estimates)/settled if settled else None,
        "brier":sum((p-y)**2 for p,y in zip(estimates,outcomes))/settled if settled else None}


def render_frozen_prono(record):
    snap=record["snapshot"];result=record["result"] or {}
    now=pd.Timestamp.now(tz="UTC")
    st.write("**"+snap["selection"]+"**")
    st.caption(f"{snap['away']} – {snap['home']} · {tracking_timestamp(snap['game_at']).tz_convert('Europe/Paris').strftime('%d/%m %H:%M')} (Paris)")
    c1,c2=st.columns(2)
    c1.metric("Cote enregistrée",f"{snap['odds']:.2f}")
    c2.metric("Fréquence estimée (exploratoire)",f"{snap['estimate']*100:.0f} %")
    st.caption(f"{snap['bookmaker']} · région {snap['region']} · relevé {tracking_timestamp(snap['checked_at']).tz_convert('Europe/Paris').strftime('%d/%m %H:%M')} (Paris). {snap['hits']}/{snap['observations']} simulations favorables ; {snap['method']}.")
    if tracking_timestamp(snap["game_at"])<=now:
        st.info("Match commencé ou terminé · "+PRONO_STATUS.get(result.get("status","pending"),"En attente"))
    elif (now-tracking_timestamp(snap["checked_at"])).total_seconds()>43200:
        st.warning("Cote archivée (plus de 12 h) : ce n'est pas une cote actuelle.")
    else:
        st.caption("Pronostic enregistré avant match : la sélection du jour ne sera pas remplacée.")
    if snap["kind"]=="player":
        st.caption(f"Projection conditionnelle à la participation : {snap['projected']:.1f}.")
    st.caption("Estimation non calibrée. Cote historique, susceptible d'avoir changé ; disponibilité locale non garantie.")


def render_prono_performance():
    st.header("📈 Performance de l’IA")
    st.caption("Historique du premier prono enregistré pour chaque journée NBA. Résultats ESPN, sans requête de cotes supplémentaire.")
    try:
        records=load_prono_records()
        offset=st.session_state.get("prono_refresh_offset",0)
        if st.button("🔄 Vérifier les résultats ESPN",key="prono_result_refresh"):
            fetch_tracking_summaries.clear()
            offset+=25
            st.session_state["prono_refresh_offset"]=offset
        if records:
            with st.spinner("Vérification des rencontres terminées..."):
                refresh_prono_results(records,offset)
            records=load_prono_records()
        if not records:
            st.info("Aucun pronostic enregistré. Ouvre l’accueil avant le début d’un match : le premier prono admissible du jour sera ajouté automatiquement.")
            return
        period=st.radio("Période",["7 jours","30 jours","Depuis le lancement"],index=2,horizontal=True,key="prono_perf_period")
        today=pd.Timestamp.now(tz="America/New_York").date()
        if period!="Depuis le lancement":
            cutoff=today-timedelta(days=6 if period=="7 jours" else 29)
            selected=[r for r in records if r["snapshot"]["day"]>=cutoff.isoformat()]
        else:
            selected=records
        table,metrics=prono_performance(selected)
        def percent(n):
            return "—" if n is None else f"{100*n:.1f} %"
        c=st.columns(4)
        c[0].metric("Pronostics",metrics["total"])
        c[1].metric("Gagnés",metrics["won"])
        c[2].metric("Perdus",metrics["lost"])
        c[3].metric("Réussite",percent(metrics["rate"]))
        c=st.columns(3)
        c[0].metric("En attente",metrics["pending"])
        c[1].metric("Annulés / non joués",metrics["void"])
        c[2].metric("Bilan fictif",f"{metrics['net']:+.2f} u" if metrics["won"]+metrics["lost"] else "—")
        st.caption("Simulation uniquement : une unité fictive par pronostic gagné ou perdu ; annulés et joueurs non entrés exclus du taux et rendement. Les règles réelles des bookmakers peuvent différer.")
        if table.empty:
            st.info("Aucun pronostic sur cette période.")
        else:
            st.subheader("Évolution du bilan simulé")
            settled=table[table["Cumul simulé (u)"].notna()]
            if len(settled):
                graph=settled[["Journée NBA","Cumul simulé (u)"]].copy()
                fig=px.line(graph,x="Journée NBA",y="Cumul simulé (u)",markers=True)
                fig.add_hline(y=0,line_dash="dash")
                st.plotly_chart(fig,use_container_width=True)
            else:
                st.info("Le graphique apparaîtra une fois le premier résultat vérifié.")
            st.subheader("Estimation et résultats")
            c=st.columns(3)
            c[0].metric("Fréquence moyenne estimée",percent(metrics["mean_estimate"]))
            c[1].metric("Réussite observée",percent(metrics["rate"]))
            c[2].metric("Rendement fictif",percent(metrics["yield"]))
            st.caption("Comparaison uniquement sur les pronostics gagnés ou perdus. Une fréquence historique n’est pas une probabilité validée ; les résultats passés ne garantissent pas les résultats futurs.")
            if metrics["won"]+metrics["lost"]<30:
                st.warning("Échantillon limité : il est trop tôt pour conclure à la fiabilité du modèle.")
            st.subheader("Historique des pronostics")
            st.dataframe(table.sort_values("Journée NBA",ascending=False),use_container_width=True,hide_index=True)
        all_table,_=prono_performance(records)
        st.download_button("Exporter tout l’historique (CSV)",all_table.to_csv(index=False).encode("utf-8-sig"),
                          file_name="nba_prono_historique.csv",mime="text/csv",key="prono_history_csv")
        st.download_button("Télécharger une archive JSON",json.dumps({"schema":1,"records":records},ensure_ascii=False,indent=2,allow_nan=False),
                           file_name="nba_prono_archive.json",mime="application/json",key="prono_history_json")
        st.caption("Vérification à l’ouverture ou sur demande, par lots de 25 rencontres. Aucun travail en arrière-plan quand le site est fermé. Le stockage SQLite local peut être réinitialisé par l’hébergeur ; conserve régulièrement une archive. L’archive est un export, pas un mécanisme de restauration automatique.")
    except (OSError,sqlite3.Error,ValueError,TypeError,KeyError,AttributeError,IndexError):
        st.error("Le journal du prono est momentanément indisponible. Les autres rubriques restent accessibles.")


def render_prono_card(teams):
    # Compatible avec les versions Streamlit acceptant un conteneur bordé.
    try:
        container=st.container(border=True)
    except TypeError:
        container=st.container()
    with container:
        st.subheader("🎯 Le prono du jour")
        try:
            day=pd.Timestamp.now(tz="America/New_York").date()
            existing=prono_record(day)
            if existing is not None:
                refresh_prono_results([existing])
                render_frozen_prono(prono_record(day))
                return
            key=read_odds_key()
            if not key:
                st.info("Clé ODDS_API_KEY absente. Ajoute-la dans les Secrets Streamlit.")
                return
            if not teams:
                st.info("Aucune donnée d'équipe disponible.")
                return
            with st.spinner("Analyse des cotes et des statistiques NBA du jour..."):
                data=calculate_prono_day(day,tuple(sorted(str(t["id"]) for t in teams)),key)
            choice=choose_daily_prono(data["candidates"])
            if not choice:
                st.info(data["message"])
            else:
                record=freeze_daily_prono(day,choice)
                if record is None:
                    st.info("Aucun pronostic enregistrable avant le début du match.")
                else:
                    render_frozen_prono(record)
            remaining=data.get("remaining")
            if remaining is not None:
                st.caption(f"Crédits API restants lors du dernier relevé : {remaining}.")
            st.caption("Une mise à jour par journée NBA : jusqu'à 15 crédits, marchés collectifs et au maximum trois rencontres pour les joueurs. Aucune mise automatique.")
        except (ValueError,TypeError,KeyError,AttributeError,IndexError,sqlite3.Error,OSError):
            st.info("Le prono est momentanément indisponible. Les autres fonctionnalités restent accessibles.")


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
        "Classement général",
        "Analyse des joueurs",
        "Prédictions NBA",
        "Prédictions du jour",
        "Suivi des prédictions",
        "Performance de l’IA"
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

    teams = get_nba_teams()
    render_prono_card(teams)

    games = get_nba_games()

    col1, col2 = st.columns(2)

    with col1:
        st.metric("Matchs récupérés", len(games))

    with col2:
        st.metric("Équipes NBA disponibles", len(teams))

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

elif page == "Classement général":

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
# PREDICTIONS NBA - ADVERSAIRE AUTOMATIQUE
# --------------------------------------------------

elif page == "Prédictions NBA":

    st.header("🔮 Prédictions NBA")
    st.caption(
        "Estimations statistiques des performances du prochain match, "
        "avec identification automatique de l'adversaire."
    )

    refresh_col, _ = st.columns([1, 3])
    with refresh_col:
        if st.button("🔄 Actualiser les données défensives", key="refresh_defensive_data"):
            get_espn_defense_sample.clear()
            st.rerun()

    teams = get_nba_teams()
    if not teams:
        st.error("Impossible de récupérer les équipes NBA.")
        st.stop()

    team_names = [team["name"] for team in teams]
    selected_team_name = st.selectbox(
        "Équipe du joueur",
        team_names,
        key="prediction_team_auto"
    )
    selected_team = next(team for team in teams if team["name"] == selected_team_name)

    roster = get_team_roster(selected_team["id"])
    if not roster:
        st.warning("Aucun joueur disponible pour cette équipe.")
        st.stop()

    player_names = [player["name"] for player in roster]
    selected_player_name = st.selectbox(
        "Joueur à analyser",
        player_names,
        key="prediction_player_auto"
    )
    selected_player = next(
        player for player in roster if player["name"] == selected_player_name
    )

    next_game = get_team_next_game(selected_team["id"])
    if next_game:
        game_date = next_game["date"].strftime("%d/%m/%Y à %H:%M UTC")
        home_away_text = (
            "à domicile" if next_game["home_away"] == "home"
            else "à l'extérieur" if next_game["home_away"] == "away"
            else "sur terrain neutre" if next_game["home_away"] == "neutral"
            else "(lieu non renseigné)"
        )
        st.success(
            f"Prochain match détecté : **{selected_team_name} contre "
            f"{next_game['opponent']}** — {game_date} {home_away_text}"
        )
        opponent_name = next_game["opponent"]
    else:
        opponent_name = None
        st.warning(
            "Aucun prochain match n'a été trouvé dans le calendrier ESPN. "
            "Les projections resteront basées sur les statistiques du joueur, "
            "sans ajustement défensif."
        )

    st.subheader("🩹 Blessures et absences")
    if st.button("Actualiser les blessures", key="refresh_injuries"):
        get_nba_injury_report.clear()
    injury_groups, injury_checked_at = get_nba_injury_report()
    player_injury = None
    own_injuries = []
    teammate_options = []
    if injury_groups is None:
        st.warning("Rapport ESPN indisponible ou format non reconnu. Disponibilité des joueurs inconnue.")
    else:
        own_id = str(selected_team["id"])
        own_injuries = injury_groups.get(own_id, [])
        player_injury = find_player_injury(own_injuries, selected_player)
        if player_injury is None:
            st.info(f"{selected_player_name} : aucun statut individuel trouvé dans ce rapport. Cela ne confirme pas sa disponibilité.")
        elif player_injury["status"] == "out":
            st.error(f"{selected_player_name} : signalé absent actuellement par ESPN. Les projections seront uniquement hypothétiques, s'il joue.")
        elif player_injury["status"] in {"doubtful","questionable","probable","unknown"}:
            st.warning(f"{selected_player_name} : {INJURY_LABELS[player_injury['status']]}. Vérifier avant le match.")
        else:
            st.info(f"{selected_player_name} : disponible selon ESPN, sans garantie de participation au prochain match.")

        if own_id in injury_groups and own_injuries:
            st.write(f"**{selected_team_name} — statuts signalés**")
            st.dataframe(injury_table(own_injuries), use_container_width=True, hide_index=True)
        else:
            st.caption(f"{selected_team_name} : aucun statut individuel reçu ; effectif complet non confirmé.")

        if next_game and next_game.get("opponent_id"):
            other_id = str(next_game["opponent_id"])
            other_injuries = injury_groups.get(other_id, [])
            st.write(f"**{opponent_name} — statuts signalés**")
            if other_injuries:
                st.dataframe(injury_table(other_injuries), use_container_width=True, hide_index=True)
            else:
                st.caption("Aucun statut individuel reçu pour l'adversaire ; effectif complet non confirmé.")
        teammate_options = [
            row for row in own_injuries if row["status"]=="out" and row["player_id"]
            and row["player_id"] != str(selected_player["id"])
        ]
        if teammate_options:
            st.info(f"{len(teammate_options)} coéquipier(s) identifié(s) comme absent(s) actuellement. Leurs minutes ne sont pas redistribuées automatiquement.")
    st.caption(
        "Source ESPN · Requête : " + injury_checked_at.strftime("%d/%m/%Y %H:%M UTC") +
        ". Cache de 10 minutes ; ce rapport actuel n'est pas une composition confirmée du prochain match."
    )
    st.markdown("[Consulter le rapport officiel NBA](https://www.nba.com/players/injury-report)")

    player_stats = get_player_gamelog(
        selected_player["id"], include_opponent_details=True
    )
    if player_stats.empty:
        st.warning("Les statistiques de ce joueur ne sont pas disponibles.")
        st.stop()

    for column in ["PTS", "REB", "AST", "MIN", "3PM", "3PA"]:
        player_stats[column] = pd.to_numeric(player_stats[column], errors="coerce")

    prediction_stats = ["PTS", "REB", "AST", "3PM"]
    prediction_labels = {
        "PTS": "Points",
        "REB": "Rebonds",
        "AST": "Passes décisives",
        "3PM": "Tirs à 3 points réussis"
    }

    confrontations = get_head_to_head(player_stats, next_game)

    st.subheader("🤝 Historique contre le prochain adversaire")
    if not opponent_name:
        st.info("Aucun adversaire identifié : historique des confrontations indisponible.")
    elif confrontations.empty:
        st.info(
            f"Aucune confrontation exploitable contre {opponent_name} dans "
            "l'historique ESPN disponible pour ce joueur. Cela ne signifie "
            "pas qu'il n'a jamais affronté cette équipe."
        )
    else:
        st.write(
            f"**{len(confrontations)} confrontation(s) récente(s) disponible(s) "
            f"contre {opponent_name}.**"
        )
        comparison = []
        for stat in prediction_stats:
            recent = player_stats[stat].dropna().head(20)
            head = confrontations[stat].dropna()
            a = float(recent.mean()) if not recent.empty else None
            b = float(head.mean()) if not head.empty else None
            comparison.append({
                "Statistique": prediction_labels[stat],
                "Moyenne récente (max. 20)": round(a, 1) if a is not None else None,
                "Moyenne contre l'adversaire": round(b, 1) if b is not None else None,
                "Écart par match": round(b - a, 1) if a is not None and b is not None else None,
                "Matchs récents renseignés": len(recent),
                "Confrontations renseignées": len(head)
            })
        st.dataframe(pd.DataFrame(comparison), use_container_width=True, hide_index=True)
        detail = confrontations[["Date", "Adversaire", "PTS", "REB", "AST", "3PM", "MIN"]].copy()
        detail["Date"] = confrontations["_played_at"].dt.strftime("%d/%m/%Y")
        st.dataframe(detail, use_container_width=True, hide_index=True)

        h2h_stat = st.selectbox(
            "Statistique à visualiser",
            prediction_stats,
            format_func=lambda value: prediction_labels[value],
            key="h2h_chart_stat"
        )
        chart = confrontations.dropna(subset=[h2h_stat]).iloc[::-1].copy()
        if not chart.empty:
            chart["Match"] = chart["_played_at"].dt.strftime("%d/%m/%Y")
            fig_h2h = px.bar(
                chart, x="Match", y=h2h_stat,
                labels={h2h_stat: prediction_labels[h2h_stat]},
                title=f"{prediction_labels[h2h_stat]} contre {opponent_name}"
            )
            fig_h2h.update_xaxes(type="category")
            st.plotly_chart(fig_h2h, use_container_width=True)
        else:
            st.info("Cette statistique n'est pas renseignée pour ces confrontations.")
        st.caption(
            "Au maximum 5 confrontations issues de l'historique ESPN reçu "
            "(pas nécessairement plusieurs saisons). Une donnée manquante "
            "n'est pas comptée comme zéro. Les moyennes récentes peuvent "
            "inclure certaines de ces confrontations."
        )

    # Analyse du lieu : indépendante des statistiques défensives NBA Stats.
    if player_stats["_venue"].eq("").any():
        player_stats = fill_missing_venues(
            player_stats, get_team_venue_lookup(selected_team["id"])
        )
    venue_splits, unknown_venues, neutral_games = get_venue_splits(player_stats)
    next_venue = next_game.get("home_away", "") if next_game else ""
    venue_labels = {"home": "Domicile", "away": "Extérieur", "neutral": "Terrain neutre"}

    st.subheader("🏠 Performances à domicile / à l'extérieur")
    st.write(f"**Lieu du prochain match : {venue_labels.get(next_venue, 'Non renseigné')}**")
    col_home, col_away = st.columns(2)
    col_home.metric("Matchs à domicile analysés", len(venue_splits["home"]))
    col_away.metric("Matchs à l'extérieur analysés", len(venue_splits["away"]))
    if not len(venue_splits["home"]) and not len(venue_splits["away"]):
        st.info("Aucun lieu exploitable dans les données ESPN disponibles. Pas d'ajustement lié au lieu.")
    else:
        venue_rows = []
        for stat in prediction_stats:
            home = venue_splits["home"][stat].dropna()
            away = venue_splits["away"][stat].dropna()
            hm = float(home.mean()) if len(home) else None
            am = float(away.mean()) if len(away) else None
            venue_rows.append({
                "Statistique": prediction_labels[stat],
                "Moyenne domicile": round(hm, 1) if hm is not None else None,
                "Moyenne extérieur": round(am, 1) if am is not None else None,
                "Écart D - E": round(hm-am, 1) if hm is not None and am is not None else None,
                "Écart-type domicile": round(float(home.std(ddof=1)), 1) if len(home) >= 2 else None,
                "Écart-type extérieur": round(float(away.std(ddof=1)), 1) if len(away) >= 2 else None,
                "Matchs D": len(home),
                "Matchs E": len(away)
            })
        st.dataframe(pd.DataFrame(venue_rows), use_container_width=True, hide_index=True)
        venue_stat = st.selectbox(
            "Statistique à comparer par lieu", prediction_stats,
            format_func=lambda value: prediction_labels[value], key="venue_chart_stat"
        )
        chart_rows = []
        for venue in ("home", "away"):
            values = venue_splits[venue][venue_stat].dropna()
            if len(values):
                chart_rows.append({
                    "Lieu": venue_labels[venue], "Moyenne": float(values.mean()),
                    "Matchs": len(values)
                })
        if chart_rows:
            fig_venue = px.bar(
                pd.DataFrame(chart_rows), x="Lieu", y="Moyenne", color="Lieu",
                color_discrete_map={"Domicile": "#2563eb", "Extérieur": "#f59e0b"},
                hover_data=["Matchs"], title=prediction_labels[venue_stat] + " par lieu"
            )
            fig_venue.update_layout(showlegend=False)
            st.plotly_chart(fig_venue, use_container_width=True)
        else:
            st.info("Aucune valeur renseignée pour cette statistique.")
        st.caption("Écart-type : plus il est faible, moins les performances varient en valeur absolue.")
    st.caption(
        "Comparaison des 10 derniers matchs joués disponibles pour chaque lieu. "
        f"Matchs exclus sur l'historique reçu : {unknown_venues} lieu(x) inconnu(s) ou contradictoire(s), "
        f"{neutral_games} terrain(s) neutre(s). Les valeurs manquantes ne valent pas zéro."
    )

    defense_profile = None
    league_averages = None
    if opponent_name:
        st.subheader(f"🛡️ Profil défensif récent de {opponent_name}")
        opponent_id = str(next_game.get("opponent_id") or "")
        if opponent_id:
            with st.spinner("Calcul des statistiques défensives ESPN (le premier chargement peut prendre un moment)..."):
                defense_sample, defense_info = get_espn_defense_sample(
                    tuple(sorted(str(team["id"]) for team in teams))
                )
            defense_rows, defense_profile, league_averages = summarize_defense_sample(
                defense_sample, opponent_id
            )
            st.caption(
                "Source : ESPN, feuilles de match terminées. "
                f"Fenêtre du {defense_info['start'].strftime('%d/%m/%Y')} "
                f"au {defense_info['end'].strftime('%d/%m/%Y')} (heure NBA). "
                f"{defense_info['games']} rencontre(s) retenue(s) sur {defense_info['eligible']} identifiée(s), "
                "comparaison à l'échantillon de ligue sur la même période, pas à la saison complète. "
                "Cache : 1 heure."
            )
            if defense_rows:
                st.dataframe(pd.DataFrame(defense_rows), use_container_width=True, hide_index=True)
                st.caption(
                    "Points tirés des scores finaux ; autres chiffres tirés des totaux offensifs des adversaires. "
                    "Le pourcentage à 3 points est pondéré par le nombre de tentatives. "
                    "Données manquantes exclues. Ajustement uniquement à partir de 3 matchs de l'adversaire, "
                    "20 observations équipe-match et 15 équipes de comparaison par indicateur."
                )
                if not defense_profile:
                    st.warning("Échantillon trop incomplet pour ajuster les projections défensives.")
            else:
                st.warning("Aucun résultat défensif exploitable pour le moment. Les autres projections restent disponibles.")
        else:
            st.warning("Identifiant ESPN de l'adversaire absent : aucun ajustement défensif.")

    st.subheader("⏱️ Impact potentiel des absences sur les minutes")
    recent_minutes = player_stats["MIN"].dropna()
    recent_minutes = recent_minutes[recent_minutes > 0].head(10)
    if len(recent_minutes):
        st.metric("Minutes habituelles (jusqu'à 10 matchs)", f"{recent_minutes.mean():.1f}")
    scenario = None
    chosen_teammate = None
    if teammate_options and next_game:
        if st.checkbox(
            "Étudier un scénario avec un coéquipier absent",
            key="injury_minutes_enabled",
            help="Analyse jusqu'à 12 boxscores ESPN. Peut nécessiter quelques secondes."
        ):
            options = {row["player_id"]: row for row in teammate_options}
            chosen_id = st.selectbox("Coéquipier signalé absent", list(options),
                format_func=lambda key:options[key]["name"], key="injury_teammate")
            chosen_teammate = options[chosen_id]
            event_ids = get_recent_played_event_ids(player_stats)
            if event_ids:
                with st.spinner("Analyse des boxscores récents..."):
                    boxscores = get_recent_boxscores(selected_team["id"], event_ids)
                scenario = teammate_minutes_signal(boxscores, selected_player["id"], chosen_id)
                with_col, without_col = st.columns(2)
                with_col.metric(
                    f"Minutes avec {chosen_teammate['name']}",
                    f"{scenario['with_mean']:.1f}" if scenario["with_mean"] is not None else "N/D"
                )
                with_col.caption(f"{scenario['with_n']} matchs renseignés")
                without_col.metric(
                    f"Minutes sans {chosen_teammate['name']}",
                    f"{scenario['without_mean']:.1f}" if scenario["without_mean"] is not None else "N/D"
                )
                without_col.caption(f"{scenario['without_n']} matchs renseignés")
                if scenario["factor"] is None:
                    st.info("Au moins 3 matchs avec et 3 sans le coéquipier sont nécessaires pour estimer un scénario.")
                else:
                    st.info(f"Scénario si le joueur joue et que {chosen_teammate['name']} reste absent : {(scenario['factor']-1)*100:+.1f} % sur les projections conditionnelles.")
                st.caption("Matchs où les deux statuts sont explicitement renseignés. Comparaison descriptive, pas un effet causal ni une estimation certaine des minutes futures.")
            else:
                st.info("Aucun identifiant de match exploitable pour comparer les minutes.")
    else:
        st.caption("Pas de scénario supplémentaire : aucun coéquipier déclaré absent et identifié pour un prochain match connu.")
    scenario_factor = scenario["factor"] if scenario and scenario["factor"] is not None else None

    prediction_rows = build_prediction_rows(
        player_stats, prediction_stats, prediction_labels, defense_profile, league_averages,
        confrontations, venue_splits, next_venue, scenario_factor
    )

    if prediction_rows:
        st.subheader(f"📈 Projections de {selected_player_name} (si le joueur participe)")
        st.caption("Ces estimations supposent que le joueur participe. Elles ne prédisent ni sa disponibilité ni son temps de jeu confirmé.")
        if player_injury and player_injury["status"] == "out":
            st.warning("Joueur actuellement signalé absent. Ne pas interpréter les chiffres ci-dessous comme une prestation attendue au prochain match.")
        if scenario_factor is not None:
            st.caption(
                "Le scénario d'absence est présenté séparément, sans modifier la projection principale. "
                "Il applique 25 % de l'écart relatif de la moyenne des minutes sans le coéquipier "
                "par rapport à la moyenne globale observée, limité à ±5 %. "
                "Il suppose un rendement statistique proportionnel aux minutes, non validé."
            )
        columns = st.columns(4)
        by_stat = {row["Statistique"]: row for row in prediction_rows}
        for column, stat in zip(columns, prediction_stats):
            row = by_stat.get(prediction_labels[stat])
            with column:
                if row:
                    suffix = "pts" if stat == "PTS" else "reb" if stat == "REB" else "passes" if stat == "AST" else "3PM"
                    column.metric(
                        prediction_labels[stat],
                        f"{row['Projection ajustée']:.1f} {suffix}",
                        delta=f"{row['Projection ajustée'] - row['Projection de base']:+.1f} vs base"
                    )
                    column.caption(f"Stabilité : {row['Indice de stabilité /100']}/100")
                else:
                    column.metric(prediction_labels[stat], "N/D")

        st.dataframe(pd.DataFrame(prediction_rows), use_container_width=True, hide_index=True)

        # Enregistrement volontaire du résultat principal, distinct des scénarios de blessures.
        if next_game and next_game.get("event_id") and next_game.get("opponent_id"):
            st.caption("Fige les projections actuelles avant le match pour les évaluer ensuite dans « Suivi des prédictions ».")
            if st.button("💾 Enregistrer cette prédiction",key="tracking_save_prediction"):
                try:
                    fresh_schedule=fetch_defense_json(f"{BASE_URL}/teams/{selected_team['id']}/schedule")
                    snapshot=create_prediction_snapshot(
                        next_game,selected_team,selected_player,prediction_rows,prediction_labels,fresh_schedule
                    )
                    if save_tracking_snapshot(snapshot):
                        st.success("Prédiction enregistrée. Elle ne sera plus écrasée pour ce joueur et ce match.")
                    else:
                        st.info("Une prédiction existe déjà pour ce joueur et ce match. La première version a été conservée.")
                except (ValueError,sqlite3.Error,OSError) as exc:
                    st.warning(f"Enregistrement impossible : {exc}")
        else:
            st.caption("Enregistrement indisponible : aucun prochain match ESPN identifié.")

        st.info(
            "Méthode : moyenne pondérée des 5, 10 et 20 derniers matchs "
            "(50 %, 30 % et 20 %). L'ajustement défensif utilise les matchs ESPN récents "
            "et reste volontairement limité à ±10 %. Le signal des confrontations applique ensuite 20 % de "
            "l'écart relatif entre leur moyenne et la projection de base, "
            "limité à ±5 %, uniquement avec au moins 3 valeurs renseignées. "
            "Le lieu applique ensuite 25 % de l'écart relatif de la moyenne du lieu "
            "par rapport à la moyenne des deux lieux, limité à ±5 %, avec au moins "
            "5 valeurs renseignées de chaque côté. Les ajustements sont multiplicatifs. "
            "Ces réglages sont heuristiques et non validés sur des saisons historiques. "
            "L'indice de stabilité est descriptif et ne représente pas "
            "une probabilité de réussite."
        )
    else:
        st.info("Pas assez de statistiques disponibles pour produire des projections.")

    st.subheader("Fréquence historique de dépassement d'un seuil")
    probability_stat = st.selectbox(
        "Statistique à étudier",
        prediction_stats,
        format_func=lambda value: prediction_labels[value],
        key="auto_prediction_probability_stat"
    )
    default_thresholds = {"PTS": 20.0, "REB": 8.0, "AST": 5.0, "3PM": 2.0}
    probability_threshold = st.number_input(
        "Seuil à dépasser",
        min_value=0.0,
        value=default_thresholds[probability_stat],
        step=1.0,
        key=f"auto_prediction_threshold_{probability_stat}"
    )
    probability_values = player_stats[probability_stat].dropna().head(20)
    if not probability_values.empty:
        hits = int((probability_values > probability_threshold).sum())
        rate = hits / len(probability_values) * 100
        st.metric(
            "Fréquence observée sur les 20 derniers matchs disponibles",
            f"{rate:.1f} %"
        )
        st.caption(
            f"Seuil dépassé dans {hits} match(s) sur {len(probability_values)}. "
            "Cette fréquence historique n'est pas une probabilité calibrée pour le prochain match."
        )
    else:
        st.info("Aucune donnée disponible pour cette statistique.")

    st.subheader("Historique récent du joueur")
    recent_display = player_stats[["Date", "Adversaire", "PTS", "REB", "AST", "MIN", "3PM", "3PA"]].head(20).copy()
    recent_display.insert(2, "Lieu", player_stats["_venue"].head(20).map(venue_labels).fillna("Non renseigné"))
    st.dataframe(
        recent_display,
        use_container_width=True,
        hide_index=True
    )





# --------------------------------------------------
# PREDICTIONS DU JOUR
# --------------------------------------------------

elif page == "Prédictions du jour":
    st.header("📋 Prédictions du jour")
    st.caption("Projections de tous les joueurs calculés pour les rencontres NBA qui n'ont pas encore commencé. Elles sont conditionnelles à leur participation.")
    teams=get_nba_teams()
    if not teams:
        st.warning("Liste des équipes NBA indisponible.")
        st.stop()
    team_ids=tuple(sorted(str(t["id"]) for t in teams))
    today=pd.Timestamp.now(tz="America/New_York").date()
    selected_date=st.date_input("Date des matchs (calendrier NBA, heure de New York)",value=today,
                                min_value=today,max_value=today+timedelta(days=7),key="daily_date")
    if st.button("🔄 Actualiser les rencontres et données",key="daily_refresh"):
        get_daily_games.clear()
        get_daily_rosters.clear()
        get_daily_histories.clear()
        get_espn_defense_sample.clear()
        get_nba_injury_report.clear()
        get_team_venue_lookup.clear()
        st.session_state.pop("daily_board",None)
        st.rerun()
    games,available=get_daily_games(selected_date,team_ids)
    now=pd.Timestamp.now(tz="UTC")
    games=[g for g in games if g["date"]>now]
    if not available:
        st.warning("Le calendrier ESPN est momentanément indisponible.")
        st.stop()
    if not games:
        st.info("Aucune rencontre à venir sur cette date. Essaie la prochaine journée NBA.")
        st.stop()
    game_map={g["event_id"]:g for g in games}
    date_key=selected_date.isoformat()
    chosen_ids=st.multiselect("Rencontres à analyser",list(game_map),default=list(game_map),
                              format_func=lambda eid:daily_match_label(game_map[eid]),key="daily_games_"+date_key)
    selected_games=[g for g in games if g["event_id"] in chosen_ids]
    signature=(date_key,tuple((g["event_id"],g["date"].isoformat()) for g in selected_games))
    board=st.session_state.get("daily_board")
    if not board or board.get("signature")!=signature:
        board={"signature":signature,"candidates":[],"records":[],"cursor":0,"skipped":0,
               "loaded":False,"missing_teams":[]}
        st.session_state["daily_board"]=board
    st.metric("Rencontres sélectionnées",len(selected_games))
    if not selected_games:
        st.info("Sélectionne au moins une rencontre.")
        st.stop()

    col_batch,col_all=st.columns(2)
    if not board["loaded"]:
        run_batch=col_batch.button("Calculer le premier lot de joueurs",key="daily_first_batch")
        run_all=col_all.button("Calculer tous les joueurs sélectionnés",key="daily_all_first")
    else:
        unfinished=board["cursor"]<len(board["candidates"])
        run_batch=col_batch.button("Calculer les 32 joueurs suivants",disabled=not unfinished,key="daily_next_batch")
        run_all=col_all.button("Calculer tous les joueurs restants",disabled=not unfinished,key="daily_all_rest")
    st.caption("Le calcul complet peut prendre plusieurs minutes selon le nombre de matchs. Les lots de 32 évitent les gros chargements ; le filtre ne relance pas le calcul.")

    if run_batch or run_all:
        if not board["loaded"]:
            with st.spinner("Récupération des effectifs, du rapport de blessures et du profil défensif récent..."):
                selected_team_ids=tuple(sorted({g[side]["id"] for g in selected_games for side in ("home","away")}))
                rosters=get_daily_rosters(selected_team_ids)
                board["candidates"]=make_daily_candidates(selected_games,rosters)
                board["missing_teams"]=[tid for tid in selected_team_ids if not rosters.get(tid)]
                board["defense_frame"],board["defense_info"]=get_espn_defense_sample(team_ids)
                board["injuries"],board["injury_date"]=get_nba_injury_report()
                board["loaded"]=True
        total=len(board["candidates"])
        end=total if run_all else min(total,board["cursor"]+DAILY_BATCH_SIZE)
        progress=st.progress(board["cursor"]/max(total,1),text=f"Joueurs traités : {board['cursor']}/{total}")
        while board["cursor"]<end:
            stop=min(end,board["cursor"]+DAILY_BATCH_SIZE)
            batch=board["candidates"][board["cursor"]:stop]
            results,skipped=calculate_daily_batch(batch,board["defense_frame"],board["injuries"])
            board["records"].extend(results)
            board["skipped"]+=skipped
            board["cursor"]=stop
            progress.progress(stop/max(total,1),text=f"Joueurs traités : {stop}/{total}")
            st.session_state["daily_board"]=board
        progress.empty()
        st.session_state["daily_board"]=board
        st.rerun()

    if not board["loaded"]:
        st.info("Lance le calcul pour afficher les projections. Aucun joueur n'est à sélectionner manuellement.")
    else:
        active_records=[record for record in board["records"] if record["game"]["date"]>pd.Timestamp.now(tz="UTC")]
        counts=st.columns(4)
        counts[0].metric("Joueurs détectés",len(board["candidates"]))
        counts[1].metric("Joueurs traités",board["cursor"])
        counts[2].metric("Projections à venir",len(active_records))
        counts[3].metric("Non calculés / indisponibles",board["skipped"])
        if board["missing_teams"]:
            names={str(t["id"]):t["name"] for t in teams}
            st.warning("Effectifs indisponibles : "+", ".join(names.get(tid,tid) for tid in board["missing_teams"])+". Ces équipes ne sont pas incluses.")
        if board["cursor"]<len(board["candidates"]):
            st.info("Tableau partiel : lance les lots suivants ou le calcul complet pour analyser le reste des effectifs.")
        if board.get("injuries") is None:
            st.warning("Rapport des absences indisponible ; les projections restent conditionnelles.")
        else:
            st.caption("Rapport ESPN consulté le "+board["injury_date"].tz_convert("Europe/Paris").strftime("%d/%m %H:%M")+" (Paris). Statuts susceptibles d'évoluer.")
        st.caption("Défense : même comparaison ESPN récente que la fiche individuelle. Les mêmes fonctions calculent les moyennes pondérées, les confrontations et le lieu. Le scénario optionnel d'absence d'un coéquipier n'est pas appliqué au tableau collectif.")

        if active_records:
            st.subheader("Filtrer et classer les joueurs")
            team_options={"":"Toutes les équipes"}
            team_options.update({r["team"]["id"]:r["team"]["name"] for r in active_records})
            f1,f2,f3=st.columns(3)
            stat=f1.selectbox("Classer par",list(DAILY_LABELS),format_func=lambda key:DAILY_LABELS[key],key="daily_sort")
            team_filter=f2.selectbox("Équipe",list(team_options),format_func=lambda tid:team_options[tid],key="daily_team_filter")
            min_stability=f3.slider("Stabilité minimale /100",0,100,0,key="daily_min_stability")
            query=st.text_input("Rechercher un joueur",key="daily_search")
            include_out=st.checkbox("Inclure les joueurs actuellement signalés absents (hypothétique)",value=False,key="daily_include_out")
            selected=filter_daily_records(active_records,stat,team_filter,query,min_stability,include_out)
            if not selected:
                st.info("Aucune projection ne correspond aux filtres.")
            else:
                display=pd.DataFrame([row for _,row in selected])
                cols=["Joueur","Équipe","Adversaire","Match (Paris)","Lieu","Disponibilité ESPN",
                      "PTS","REB","AST","3PM","Stabilité /100 (stat.)",
                      "Projection de base (stat.)","Après défense (stat.)","Impact défensif (stat.)"]
                st.caption(f"{len(display)} joueur(s) affiché(s), classés par {DAILY_LABELS[stat].lower()}. Stabilité : indice descriptif, pas une probabilité.")
                st.dataframe(display[cols],use_container_width=True,hide_index=True)
                st.subheader(f"Les 10 projections les plus élevées — {DAILY_LABELS[stat]}")
                graph=display.head(10).copy()
                graph["Joueur / équipe"]=graph["Joueur"]+" · "+graph["Équipe"]
                fig=px.bar(graph.iloc[::-1],x=stat,y="Joueur / équipe",orientation="h",
                           hover_data=["Adversaire","Disponibilité ESPN","Stabilité /100 (stat.)"],
                           labels={stat:DAILY_LABELS[stat]})
                st.plotly_chart(fig,use_container_width=True)
                st.download_button("Exporter le tableau filtré (CSV)",display[cols].to_csv(index=False).encode("utf-8-sig"),
                    file_name=f"nba_predictions_{date_key}.csv",mime="text/csv",key="daily_export")
                st.caption("Enregistrement collectif : les horaires sont revérifiés auprès d'ESPN ; la première projection déjà enregistrée est conservée.")
                if st.button(f"💾 Enregistrer les {len(selected)} projections affichées",key="daily_save"):
                    with st.spinner("Vérification avant match et enregistrement dans le journal..."):
                        saved,duplicates,failed=bulk_save_daily_records([record for record,_ in selected])
                    st.success(f"{saved} prédiction(s) enregistrée(s), {duplicates} déjà présente(s), {failed} non enregistrée(s).")
                    if failed:
                        st.warning("Certains horaires ou statuts n'ont pas pu être confirmés avant match, ou le journal est indisponible.")
        else:
            st.info("Aucune projection exploitable pour les joueurs traités, ou les rencontres ont déjà commencé.")

        st.caption("Les projections restent dans la session jusqu'à une actualisation ; exporte ou enregistre-les si tu veux les conserver.")

# --------------------------------------------------
# SUIVI DES PREDICTIONS
# --------------------------------------------------

elif page == "Suivi des prédictions":
    st.header("🎯 Suivi des prédictions")
    st.caption(
        "Journal des projections figées avant match. Les résultats ESPN sont recherchés à l'ouverture "
        "de cette rubrique, puis comparés uniquement si le joueur a participé."
    )
    st.warning(
        "Journal commun aux visiteurs de cette application. Le stockage SQLite du serveur peut être "
        "réinitialisé par Streamlit ; télécharge régulièrement une sauvegarde JSON."
    )
    try:
        records=load_tracking_records()
        with st.expander("Sauvegarde et restauration",expanded=not records):
            st.download_button("Télécharger la sauvegarde JSON",
                data=export_tracking_backup(records),file_name="nba_predictions_backup.json",
                mime="application/json",key="tracking_backup")
            uploaded=st.file_uploader("Restaurer une sauvegarde JSON",type=["json"],key="tracking_import_file")
            if uploaded is not None and st.button("Importer les prédictions",key="tracking_import"):
                try:
                    added,duplicates=import_tracking_backup(uploaded.getvalue())
                    st.success(f"{added} prédiction(s) importée(s), {duplicates} doublon(s) ignoré(s).")
                    records=load_tracking_records()
                except (ValueError,TypeError,sqlite3.Error,OSError) as exc:
                    st.error(f"Import impossible : {exc}")
            st.caption(
                "Les prédictions importées sont marquées comme telles ; leur horodatage n'est pas vérifiable "
                "indépendamment. Les résultats sont récupérés à nouveau auprès d'ESPN."
            )
        offset=st.session_state.get("tracking_refresh_offset",0)
        if st.button("🔄 Actualiser les résultats ESPN",key="tracking_refresh"):
            fetch_tracking_summaries.clear()
            offset+=25
            st.session_state["tracking_refresh_offset"]=offset
        if records:
            with st.spinner("Recherche des résultats des matchs terminés..."):
                refresh_tracking_results(records,offset=offset)
            records=load_tracking_records()
        status_labels={"played":"Évalué","dnp":"Non joué (exclu)","cancelled":"Annulé (exclu)"}
        evaluated=sum((r.get("result") or {}).get("status")=="played" for r in records)
        excluded=sum((r.get("result") or {}).get("status") in {"dnp","cancelled"} for r in records)
        cols=st.columns(4)
        cols[0].metric("Prédictions enregistrées",len(records))
        cols[1].metric("Matchs-joueurs évalués",evaluated)
        cols[2].metric("En attente",len(records)-evaluated-excluded)
        cols[3].metric("Exclus",excluded)
        if not records:
            st.info("Commence par sélectionner un joueur dans « Prédictions NBA », puis clique sur « Enregistrer cette prédiction » avant le début du match.")
        else:
            journal=[]
            for record in records:
                snap=record["snapshot"]
                result=record.get("result") or {}
                status=status_labels.get(result.get("status"),
                    "À venir" if tracking_timestamp(snap["game_at"])>pd.Timestamp.now(tz="UTC") else "En attente ESPN")
                row={"Joueur":snap["player"],"Équipe":snap["team"],"Adversaire":snap["opponent"],
                     "Match (UTC)":snap["game_at"][:16].replace("T"," "),
                     "Enregistré (UTC)":snap["saved_at"][:16].replace("T"," "),
                     "Statut":status,"Origine":"Import" if record["source"]=="imported" else "Enregistré sur le site"}
                for stat in TRACKING_STATS:
                    row[stat+" estimé"]=snap["forecasts"].get(stat,{}).get("final")
                    row[stat+" réel"]=result.get("actuals",{}).get(stat)
                journal.append(row)
            st.subheader("Historique des prédictions")
            st.dataframe(pd.DataFrame(journal),use_container_width=True,hide_index=True)
            st.caption("Une ligne par joueur et rencontre ; la première prévision est conservée. Les absences et les résultats non renseignés ne sont jamais comptés comme zéro.")

            include_imports=st.checkbox("Inclure aussi les prédictions restaurées depuis un fichier",value=False,key="tracking_include_imports")
            selected_records=[r for r in records if include_imports or r["source"]!="imported"]
            evaluation=tracking_evaluation(selected_records)
            st.subheader("Précision mesurée")
            if evaluation.empty:
                st.info("Aucune prédiction évaluable pour l'instant. Reviens après la fin des matchs enregistrés.")
            else:
                versions=sorted(evaluation["Modèle"].unique())
                selected_model=st.selectbox("Version du modèle",versions,key="tracking_model")
                evaluation=evaluation.loc[evaluation["Modèle"]==selected_model].copy()
                metrics,factors=tracking_metrics(evaluation)
                st.dataframe(metrics,use_container_width=True,hide_index=True)
                st.caption(
                    "MAE = erreur absolue moyenne ; RMSE = racine de l'erreur quadratique moyenne ; "
                    "biais = moyenne prédiction − réel (positif : surestimation). "
                    "Gain MAE positif = amélioration. Chaque statistique est évaluée dans sa propre unité."
                )
                if len(factors):
                    st.subheader("Contributions des ajustements")
                    st.dataframe(factors,use_container_width=True,hide_index=True)
                    st.caption("Comparaison avant/après sur les mêmes observations où l'ajustement a changé le chiffre affiché. Elle ne démontre pas à elle seule une causalité.")
                else:
                    st.info("Aucun ajustement différent de la projection précédente sur les prédictions évaluées.")
                if metrics["N"].min()<30:
                    st.warning("Échantillon encore limité : les erreurs observées ne prouvent pas la fiabilité future du modèle.")
                st.subheader("Projection de base / projection ajustée")
                graph=metrics[["Statistique","MAE base","MAE finale"]].melt(
                    id_vars="Statistique",var_name="Projection",value_name="MAE")
                fig=px.bar(graph,x="Statistique",y="MAE",color="Projection",barmode="group",
                           title="Erreur absolue moyenne par statistique")
                st.plotly_chart(fig,use_container_width=True)
                st.download_button("Exporter les résultats détaillés (CSV)",
                    data=evaluation.to_csv(index=False).encode("utf-8-sig"),
                    file_name="nba_prediction_evaluation.csv",mime="text/csv",key="tracking_csv")
        st.caption("Actualisation à l'ouverture ou via le bouton, par lots de 25 rencontres maximum ; les clics parcourent les lots en attente. Aucun processus ne tourne en arrière-plan lorsque le site est fermé.")
    except (OSError,sqlite3.Error,ValueError) as exc:
        st.error(f"Journal indisponible : {exc}. Les autres rubriques restent accessibles.")


# --------------------------------------------------
# ANALYSE DES JOUEURS
# --------------------------------------------------

elif page == "Performance de l’IA":
    render_prono_performance()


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

    # Les prédictions sont désormais regroupées dans la section dédiée « Prédictions NBA ».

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
