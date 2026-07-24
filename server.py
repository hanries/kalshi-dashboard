#!/usr/bin/env python3
"""
MLB Bet Research Hub — Local Backend
Run:  python server.py
Open: http://localhost:8000

API keys are loaded from a .env file — never hardcoded.
Copy .env.example to .env and fill in your keys.
"""

import json
import os
import ssl
import math
import time
import threading
import urllib.request
import urllib.parse
import re
from http.server import HTTPServer, BaseHTTPRequestHandler
from datetime import datetime, timezone, timedelta

PORT = 8000

# ── Load keys from .env file ──────────────────────────────────────────────────
def load_env(path=".env"):
    """Read key=value pairs from a .env file into environment variables."""
    if not os.path.exists(path):
        print(f"[WARN] No .env file found. Copy .env.example to .env and add your keys.")
        return
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" in line:
                key, _, val = line.partition("=")
                os.environ.setdefault(key.strip(), val.strip())

load_env()

ODDS_API_KEY   = os.environ.get("ODDS_API_KEY",   "")
KALSHI_API_KEY = os.environ.get("KALSHI_API_KEY",  "")
# ─────────────────────────────────────────────────────────────────────────────

BETS_FILE = "bets.json"

ESPN_NEWS       = "https://site.api.espn.com/apis/site/v2/sports/baseball/mlb/news"
ESPN_SCOREBOARD = "https://site.api.espn.com/apis/site/v2/sports/baseball/mlb/scoreboard"
ODDS_API_BASE   = "https://api.the-odds-api.com/v4"
SAVANT_BASE     = "https://baseballsavant.mlb.com"

BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)

_ctx = ssl.create_default_context()
_ctx.check_hostname = False
_ctx.verify_mode = ssl.CERT_NONE

def fetch_json(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": BROWSER_UA,
        "Accept": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=12, context=_ctx) as r:
            return json.loads(r.read().decode())
    except Exception as e:
        print(f"  [WARN] {url[:80]} -> {e}")
        return None

def fetch_text(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": BROWSER_UA,
        "Accept": "text/html,application/xhtml+xml",
    })
    try:
        with urllib.request.urlopen(req, timeout=12, context=_ctx) as r:
            return r.read().decode("utf-8", errors="replace")
    except Exception as e:
        print(f"  [WARN] {url[:80]} -> {e}")
        return ""

# ── The Odds API — MLB games + moneylines ─────────────────────────────────────
def get_odds_markets():
    if not ODDS_API_KEY:
        return {"error": "no_key", "games": []}

    # commenceTimeTo restricts to today only (end of today in UTC)
    now_utc    = datetime.now(timezone.utc)
    today_end  = now_utc.replace(hour=23, minute=59, second=59).strftime("%Y-%m-%dT%H:%M:%SZ")
    today_start= now_utc.replace(hour=0,  minute=0,  second=0 ).strftime("%Y-%m-%dT%H:%M:%SZ")

    url = (f"{ODDS_API_BASE}/sports/baseball_mlb/odds"
           f"?apiKey={ODDS_API_KEY}&regions=us&markets=h2h,totals"
           f"&oddsFormat=american&bookmakers=draftkings,fanduel,betmgm,caesars,pointsbet"
           f"&commenceTimeFrom={today_start}&commenceTimeTo={today_end}")
    data = fetch_json(url)
    if not data:
        return {"error": "fetch_failed", "games": []}

    # Also get remaining requests from headers if possible
    games = []
    for event in data:
        home  = event.get("home_team", "")
        away  = event.get("away_team", "")
        start = event.get("commence_time", "")  # ISO UTC string e.g. 2026-05-11T22:10:00Z

        # Collect odds across books
        books_h2h   = {}
        total_lines = []
        for bm in event.get("bookmakers", []):
            bname = bm.get("title", bm.get("key", ""))
            for mkt in bm.get("markets", []):
                if mkt["key"] == "h2h":
                    outcomes = {o["name"]: o["price"] for o in mkt.get("outcomes", [])}
                    books_h2h[bname] = {
                        "home": outcomes.get(home),
                        "away": outcomes.get(away),
                    }
                elif mkt["key"] == "totals":
                    for o in mkt.get("outcomes", []):
                        if o["name"] == "Over":
                            total_lines.append({
                                "book":      bname,
                                "total":     o.get("point"),
                                "over_odds": o.get("price"),
                            })

        # Best available line
        best_home = best_away = None
        for b in books_h2h.values():
            if b["home"] and (best_home is None or b["home"] > best_home):
                best_home = b["home"]
            if b["away"] and (best_away is None or b["away"] > best_away):
                best_away = b["away"]

        def impl_prob(american):
            if american is None: return None
            if american > 0:
                return round(100 / (american + 100) * 100, 1)
            else:
                return round(-american / (-american + 100) * 100, 1)

        home_prob = impl_prob(best_home)
        away_prob = impl_prob(best_away)

        cons_total = None
        if total_lines:
            totals = [t["total"] for t in total_lines if t["total"]]
            if totals:
                cons_total = round(sum(totals) / len(totals), 1)

        home_lines = [b["home"] for b in books_h2h.values() if b.get("home")]
        line_spread = (max(home_lines) - min(home_lines)) if len(home_lines) > 1 else 0

        games.append({
            "id":              event.get("id", ""),
            "home_team":       home,
            "away_team":       away,
            "commence_time":   start,
            "best_home_odds":  best_home,
            "best_away_odds":  best_away,
            "home_implied":    home_prob,
            "away_implied":    away_prob,
            "consensus_total": cons_total,
            "line_spread":     line_spread,
            "books":           books_h2h,
            "totals":          total_lines,
        })

    games.sort(key=lambda g: g["commence_time"])
    return {"error": None, "games": games}

# ── MLB Stats API — pitcher leaderboard ──────────────────────────────────────
def get_savant_pitcher_stats():
    # Official MLB Stats API — ERA leaders with full pitching stats
    url = ("https://statsapi.mlb.com/api/v1/stats/leaders"
           f"?leaderCategories=earnedRunAverage&season={SEASON}"
           "&leaderGameTypes=R&limit=20&statGroup=pitching"
           "&fields=leaderCategories,leaders,rank,value,person,fullName,team,name")
    data = fetch_json(url)
    if not data:
        return []

    leaders = (data.get("leaderCategories") or [{}])[0].get("leaders", [])

    # For each pitcher grab full season stats
    pitchers = []
    for l in leaders:
        person = l.get("person", {})
        team   = l.get("team", {})
        pid    = person.get("id")

        # Fetch their full pitching line
        stats_url = (f"https://statsapi.mlb.com/api/v1/people/{pid}/stats"
                     f"?stats=season&season={SEASON}&group=pitching")
        sd = fetch_json(stats_url)
        s  = {}
        if sd:
            splits = (sd.get("stats") or [{}])[0].get("splits", [])
            s = splits[0].get("stat", {}) if splits else {}

        pitchers.append({
            "name":   person.get("fullName", ""),
            "team":   team.get("name", ""),
            "era":    s.get("era") or l.get("value", ""),
            "whip":   s.get("whip", ""),
            "k_pct":  "",   # not in basic stats endpoint
            "bb_pct": "",
            "ip":     s.get("inningsPitched", ""),
            "so":     s.get("strikeOuts", ""),
            "bb":     s.get("baseOnBalls", ""),
            "wins":   s.get("wins", ""),
        })
    return pitchers

# ── MLB Stats API — batter leaderboard ───────────────────────────────────────
def get_savant_batter_stats():
    # Official MLB Stats API — batting average leaders
    url = ("https://statsapi.mlb.com/api/v1/stats/leaders"
           f"?leaderCategories=battingAverage&season={SEASON}"
           "&leaderGameTypes=R&limit=20&statGroup=hitting")
    data = fetch_json(url)
    if not data:
        return []

    leaders = (data.get("leaderCategories") or [{}])[0].get("leaders", [])

    batters = []
    for l in leaders:
        person = l.get("person", {})
        team   = l.get("team", {})
        pid    = person.get("id")

        stats_url = (f"https://statsapi.mlb.com/api/v1/people/{pid}/stats"
                     f"?stats=season&season={SEASON}&group=hitting")
        sd = fetch_json(stats_url)
        s  = {}
        if sd:
            splits = (sd.get("stats") or [{}])[0].get("splits", [])
            s = splits[0].get("stat", {}) if splits else {}

        batters.append({
            "name":   person.get("fullName", ""),
            "team":   team.get("name", ""),
            "avg":    s.get("avg") or l.get("value", ""),
            "ops":    s.get("ops", ""),
            "hr":     s.get("homeRuns", ""),
            "rbi":    s.get("rbi", ""),
            "sb":     s.get("stolenBases", ""),
            "hits":   s.get("hits", ""),
            "woba":   "",  # not in basic endpoint
            "iso":    "",
        })
    return batters

# ── ESPN News ─────────────────────────────────────────────────────────────────
def get_mlb_news():
    data = fetch_json(ESPN_NEWS + "?limit=25")
    if not data:
        return []
    out = []
    for item in data.get("articles", [])[:20]:
        out.append({
            "headline":    item.get("headline", ""),
            "description": item.get("description", ""),
            "published":   item.get("published", ""),
            "link":        item.get("links", {}).get("web", {}).get("href", "#"),
            "image":       (item.get("images") or [{}])[0].get("url", ""),
        })
    return out

# ── ESPN Scoreboard ───────────────────────────────────────────────────────────
def get_pitcher_stats(player_id):
    """Fetch season pitching stats for a player from MLB Stats API."""
    if not player_id:
        return {}
    data = fetch_json(
        f"{MLB_API}/people/{player_id}/stats"
        f"?stats=season&season={SEASON}&group=pitching"
    )
    if not data:
        return {}
    splits = (data.get("stats") or [{}])[0].get("splits", [])
    s = splits[0].get("stat", {}) if splits else {}
    return {
        "era":   s.get("era", "—"),
        "whip":  s.get("whip", "—"),
        "ip":    s.get("inningsPitched", "—"),
        "so":    s.get("strikeOuts", "—"),
        "bb":    s.get("baseOnBalls", "—"),
        "wins":  s.get("wins", "—"),
        "losses":s.get("losses", "—"),
        "k9":    s.get("strikeoutsPer9Inn", "—"),
        "bb9":   s.get("walksPer9Inn", "—"),
        "hr9":   s.get("homeRunsPer9", "—"),
        "avg":   s.get("avg", "—"),
        "games": s.get("gamesPitched", "—"),
    }

def get_todays_games():
    today = datetime.now().strftime("%Y%m%d")
    # Add probables hydration to get starting pitchers
    data  = fetch_json(f"{ESPN_SCOREBOARD}?dates={today}&enable=probables")
    if not data:
        return []

    # Also fetch from MLB Stats API for confirmed probable pitchers
    mlb_today = fetch_json(
        f"{MLB_API}/schedule?sportId=1&gameType=R&date={datetime.now().strftime('%Y-%m-%d')}"
        f"&hydrate=probablePitcher(note),team&season={SEASON}"
    )
    # Build a lookup: (home_team_id, away_team_id) -> pitchers
    mlb_pitchers = {}
    if mlb_today:
        for date_obj in mlb_today.get("dates", []):
            for game in date_obj.get("games", []):
                gid  = game.get("gamePk")
                home = game.get("teams", {}).get("home", {})
                away = game.get("teams", {}).get("away", {})
                hp   = home.get("probablePitcher", {})
                ap   = away.get("probablePitcher", {})
                home_abbr = home.get("team", {}).get("abbreviation", "")
                away_abbr = away.get("team", {}).get("abbreviation", "")
                mlb_pitchers[f"{away_abbr}@{home_abbr}"] = {
                    "home_pitcher_name": hp.get("fullName", "TBD"),
                    "home_pitcher_id":   hp.get("id"),
                    "home_pitcher_note": hp.get("note", ""),
                    "away_pitcher_name": ap.get("fullName", "TBD"),
                    "away_pitcher_id":   ap.get("id"),
                    "away_pitcher_note": ap.get("note", ""),
                }

    games = []
    for event in data.get("events", []):
        comp        = (event.get("competitions") or [{}])[0]
        competitors = comp.get("competitors", [])
        teams       = {c["homeAway"]: c for c in competitors}
        home        = teams.get("home", {})
        away        = teams.get("away", {})
        status      = event.get("status", {}).get("type", {})
        weather     = comp.get("weather", {})

        home_abbr = home.get("team", {}).get("abbreviation", "")
        away_abbr = away.get("team", {}).get("abbreviation", "")
        key = f"{away_abbr}@{home_abbr}"
        pitchers = mlb_pitchers.get(key, {})

        # Fetch pitcher season stats
        home_stats = get_pitcher_stats(pitchers.get("home_pitcher_id"))
        away_stats = get_pitcher_stats(pitchers.get("away_pitcher_id"))

        games.append({
            "id":           event.get("id"),
            "short_name":   event.get("shortName", ""),
            "date":         event.get("date", ""),
            "status":       status.get("description", ""),
            "completed":    status.get("completed", False),
            "home_team":    home.get("team", {}).get("displayName", ""),
            "home_abbr":    home_abbr,
            "home_score":   home.get("score", "-"),
            "home_record":  (home.get("records") or [{}])[0].get("summary", ""),
            "away_team":    away.get("team", {}).get("displayName", ""),
            "away_abbr":    away_abbr,
            "away_score":   away.get("score", "-"),
            "away_record":  (away.get("records") or [{}])[0].get("summary", ""),
            "venue":        comp.get("venue", {}).get("fullName", ""),
            "weather_temp": weather.get("temperature", ""),
            "weather_cond": weather.get("displayValue", ""),
            "weather_wind": weather.get("wind", {}).get("displayValue", "")
                            if isinstance(weather.get("wind"), dict) else "",
            # Starting pitchers
            "home_pitcher":       pitchers.get("home_pitcher_name", "TBD"),
            "home_pitcher_id":    pitchers.get("home_pitcher_id"),
            "home_pitcher_stats": home_stats,
            "away_pitcher":       pitchers.get("away_pitcher_name", "TBD"),
            "away_pitcher_id":    pitchers.get("away_pitcher_id"),
            "away_pitcher_stats": away_stats,
        })
    return games

# ── YouTube ───────────────────────────────────────────────────────────────────
def scrape_youtube(query):
    q    = urllib.parse.quote_plus(f"MLB {query} picks props today")
    url  = f"https://www.youtube.com/results?search_query={q}"
    html = fetch_text(url)

    ids      = re.findall(r'"videoId":"([a-zA-Z0-9_-]{11})"', html)
    titles   = re.findall(r'"title":\{"runs":\[\{"text":"([^"]+)"', html)
    channels = re.findall(r'"ownerText":\{"runs":\[\{"text":"([^"]+)"', html)

    videos, seen = [], set()
    for i, vid in enumerate(ids):
        if vid in seen:
            continue
        seen.add(vid)
        videos.append({
            "id":        vid,
            "title":     titles[i]   if i < len(titles)   else "MLB Picks",
            "channel":   channels[i] if i < len(channels) else "",
            "thumbnail": f"https://img.youtube.com/vi/{vid}/mqdefault.jpg",
            "url":       f"https://www.youtube.com/watch?v={vid}",
        })
        if len(videos) >= 4:
            break

    return videos or [{"search_url": url, "title": f"MLB {query} picks today"}]

# ── MLB Stats API — team analysis ────────────────────────────────────────────
MLB_API = "https://statsapi.mlb.com/api/v1"
SEASON  = "2026"   # auto-detected at startup

def detect_season():
    """Use 2026 if MLB API has it, otherwise fall back to 2025."""
    global SEASON
    for yr in ("2026", "2025"):
        data = fetch_json(f"{MLB_API}/standings?leagueId=103,104&season={yr}&standingsTypes=regularSeason")
        if data and data.get("records"):
            SEASON = yr
            print(f"[INFO] MLB season detected: {SEASON}")
            return
    SEASON = "2025"
    print("[WARN] Could not detect season, defaulting to 2025")

# Cache team list to avoid repeated fetches
_team_cache = {}

def find_team_id(name):
    global _team_cache
    if not _team_cache:
        data = fetch_json(f"{MLB_API}/teams?sportId=1&season={SEASON}")
        if data:
            for t in data.get("teams", []):
                _team_cache[t["id"]] = t
    name_lower = name.lower()
    # Exact match first
    for tid, t in _team_cache.items():
        full = t.get("name", "").lower()
        nick = t.get("teamName", "").lower()
        if name_lower == full or name_lower == nick:
            return tid
    # Substring match
    for tid, t in _team_cache.items():
        full = t.get("name", "").lower()
        nick = t.get("teamName", "").lower()
        if name_lower in full or nick in name_lower or full in name_lower:
            return tid
    # Word overlap fallback
    words = set(name_lower.split())
    for tid, t in _team_cache.items():
        twords = set(t.get("name", "").lower().split())
        if len(words & twords) >= 1 and words & twords != {"the"}:
            return tid
    return None

def get_team_season_stats(tid):
    hitting  = fetch_json(f"{MLB_API}/teams/{tid}/stats?stats=season&season={SEASON}&group=hitting")
    pitching = fetch_json(f"{MLB_API}/teams/{tid}/stats?stats=season&season={SEASON}&group=pitching")
    hs = {}
    if hitting:
        splits = (hitting.get("stats") or [{}])[0].get("splits", [])
        hs = splits[0].get("stat", {}) if splits else {}
    ps = {}
    if pitching:
        splits = (pitching.get("stats") or [{}])[0].get("splits", [])
        ps = splits[0].get("stat", {}) if splits else {}
    return hs, ps

def get_standings_for_team(tid):
    data = fetch_json(f"{MLB_API}/standings?leagueId=103,104&season={SEASON}&standingsTypes=regularSeason")
    result = {"division":"—","divisionRank":"—","leagueRank":"—","gamesBack":"—",
              "wins":None,"losses":None,"homeWinPct":"—","awayWinPct":"—","streak":"—","last10":"—"}
    if not data:
        return result
    for record in data.get("records", []):
        for tr in record.get("teamRecords", []):
            if tr.get("team", {}).get("id") != tid:
                continue
            result["wins"]        = tr.get("wins", 0)
            result["losses"]      = tr.get("losses", 0)
            result["divisionRank"]= tr.get("divisionRank", "—")
            result["leagueRank"]  = tr.get("leagueRank", "—")
            result["gamesBack"]   = tr.get("gamesBack", "—")
            result["division"]    = record.get("division", {}).get("name", "—")
            result["streak"]      = tr.get("streak", {}).get("streakCode", "—")
            for sr in tr.get("records", {}).get("splitRecords", []):
                t = sr.get("type")
                if t == "lastTen":
                    result["last10"] = f"{sr.get('wins',0)}-{sr.get('losses',0)}"
                elif t == "home":
                    result["homeWinPct"] = f"{sr.get('wins',0)}-{sr.get('losses',0)}"
                elif t == "away":
                    result["awayWinPct"] = f"{sr.get('wins',0)}-{sr.get('losses',0)}"
            return result
    return result

def get_team_last5(tid):
    """Last 5 completed games for a team, most recent first."""
    start_date = (datetime.now(timezone.utc) - timedelta(days=30)).strftime('%Y-%m-%d')
    end_date   = datetime.now(timezone.utc).strftime('%Y-%m-%d')
    url = (f"{MLB_API}/schedule?teamId={tid}&gameType=R"
           f"&startDate={start_date}&endDate={end_date}&hydrate=team,linescore&sportId=1")
    schedule = fetch_json(url)
    games = []
    if not schedule:
        print(f"  [DEBUG] last5: no schedule returned for tid={tid}")
        return games
    all_dates = sorted(schedule.get("dates", []), key=lambda d: d.get("date",""), reverse=True)
    print(f"  [DEBUG] last5: tid={tid}, total dates={len(all_dates)}, latest={all_dates[0].get('date') if all_dates else 'none'}")
    for date_obj in all_dates:
        for game in date_obj.get("games", []):
            status = game.get("status", {})
            abstract = status.get("abstractGameState", "")
            detailed = status.get("detailedState", "")
            # Accept any completed/final state
            if abstract not in ("Final",) and "final" not in detailed.lower() and "completed" not in detailed.lower():
                continue
            tms  = game.get("teams", {})
            home = tms.get("home", {})
            away = tms.get("away", {})
            hw   = home.get("isWinner", False)
            games.append({
                "date":       date_obj.get("date", ""),
                "home":       home.get("team", {}).get("name", ""),
                "away":       away.get("team", {}).get("name", ""),
                "home_score": home.get("score", ""),
                "away_score": away.get("score", ""),
                "winner":     home.get("team", {}).get("name", "") if hw
                              else away.get("team", {}).get("name", ""),
            })
        if len(games) >= 5:
            break
    print(f"  [DEBUG] last5: found {len(games)} completed games for tid={tid}")
    return games[:5]

def get_h2h_games(tid1, tid2):
    """Games specifically between tid1 and tid2 this season, most recent first."""
    start_date = (datetime.now(timezone.utc) - timedelta(days=30)).strftime('%Y-%m-%d')
    end_date   = datetime.now(timezone.utc).strftime('%Y-%m-%d')
    url = (f"{MLB_API}/schedule?teamId={tid1}&gameType=R"
           f"&startDate={start_date}&endDate={end_date}&hydrate=team,linescore&sportId=1")
    schedule = fetch_json(url)
    games = []
    if not schedule:
        print(f"  [DEBUG] h2h: no schedule for tid={tid1}")
        return games
    all_dates = sorted(schedule.get("dates", []), key=lambda d: d.get("date",""), reverse=True)
    print(f"  [DEBUG] h2h: tid1={tid1} tid2={tid2}, dates={len(all_dates)}")
    for date_obj in all_dates:
        for game in date_obj.get("games", []):
            status = game.get("status", {})
            abstract = status.get("abstractGameState", "")
            detailed = status.get("detailedState", "")
            if abstract not in ("Final",) and "final" not in detailed.lower() and "completed" not in detailed.lower():
                continue
            tms  = game.get("teams", {})
            home = tms.get("home", {})
            away = tms.get("away", {})
            hid  = home.get("team", {}).get("id")
            aid  = away.get("team", {}).get("id")
            if {hid, aid} != {tid1, tid2}:
                continue
            hw = home.get("isWinner", False)
            games.append({
                "date":       date_obj.get("date", ""),
                "home":       home.get("team", {}).get("name", ""),
                "away":       away.get("team", {}).get("name", ""),
                "home_score": home.get("score", ""),
                "away_score": away.get("score", ""),
                "winner":     home.get("team", {}).get("name", "") if hw
                              else away.get("team", {}).get("name", ""),
            })
        if len(games) >= 5:
            break
    print(f"  [DEBUG] h2h: found {len(games)} matchups between tid1={tid1} and tid2={tid2}")
    return games[:5]

def fmt(v, decimals=3):
    if v is None or v == "": return ""
    try: return str(round(float(v), decimals))
    except: return str(v)

def get_matchup_analysis(home_name, away_name):
    hid = find_team_id(home_name)
    aid = find_team_id(away_name)
    if not hid or not aid:
        return {"error": "team_not_found"}

    # Fetch all data in parallel-ish (sequential but fast)
    hhs, hps   = get_team_season_stats(hid)
    ahs, aps   = get_team_season_stats(aid)
    h_stand    = get_standings_for_team(hid)
    a_stand    = get_standings_for_team(aid)
    h_last5    = get_team_last5(hid)
    a_last5    = get_team_last5(aid)
    h2h_games  = get_h2h_games(hid, aid)

    def build_season(hs, ps, stand):
        w = stand.get("wins") or 0
        l = stand.get("losses") or 0
        total = (w + l) or 1
        return {
            "wins":            w,
            "losses":          l,
            "avg":             fmt(hs.get("avg")),
            "ops":             fmt(hs.get("ops")),
            "hr":              hs.get("homeRuns", ""),
            "runsPerGame":     fmt(int(hs.get("runs", 0)) / total, 2),
            "era":             fmt(ps.get("era"), 2),
            "whip":            fmt(ps.get("whip"), 2),
            "k9":              fmt(ps.get("strikeoutsPer9Inn"), 1),
            "runsAllowedPerGame": fmt(int(ps.get("runs", 0)) / total, 2),
            "homeWinPct":      stand.get("homeWinPct", "—"),
            "awayWinPct":      stand.get("awayWinPct", "—"),
            "streak":          stand.get("streak", "—"),
            "last10":          stand.get("last10", "—"),
        }

    return {
        "home": {
            "name":        home_name,
            "division":    h_stand.get("division", "—"),
            "divisionRank": h_stand.get("divisionRank", "—"),
            "leagueRank":  h_stand.get("leagueRank", "—"),
            "gamesBack":   h_stand.get("gamesBack", "—"),
            "season":      build_season(hhs, hps, h_stand),
            "last5":       h_last5,
        },
        "away": {
            "name":        away_name,
            "division":    a_stand.get("division", "—"),
            "divisionRank": a_stand.get("divisionRank", "—"),
            "leagueRank":  a_stand.get("leagueRank", "—"),
            "gamesBack":   a_stand.get("gamesBack", "—"),
            "season":      build_season(ahs, aps, a_stand),
            "last5":       a_last5,
        },
        "h2h": h2h_games,
    }

# keep old endpoint working but redirect to new one
def get_team_analysis(team_name):
    return {"season": {}, "h2h": [], "division": "—"}

# ── Kalshi — live MLB odds ────────────────────────────────────────────────────
def kalshi_fetch(path):
    req = urllib.request.Request(
        "https://api.elections.kalshi.com" + path,
        headers={
            "Authorization": f"Bearer {KALSHI_API_KEY}",
            "Accept":        "application/json",
            "User-Agent":    BROWSER_UA,
        }
    )
    try:
        with urllib.request.urlopen(req, timeout=12, context=_ctx) as r:
            return json.loads(r.read().decode())
    except Exception as e:
        print(f"  [WARN] Kalshi {path[:50]}: {e}")
        return None

def get_kalshi_odds():
    if not KALSHI_API_KEY:
        return {"error": "no_key", "markets": []}

    all_markets = []

    # Try known single-game series names
    for series in ["KXMLBGAME", "KXMLB-GAME", "MLBGAME", "KXMLBDAILY", "KXBASEBALL", "KXSPORTS", "KXMLBWIN"]:
        data = kalshi_fetch(f"/trade-api/v2/markets?status=open&limit=200&series_ticker={series}")
        if data and data.get("markets"):
            print(f"  [INFO] Kalshi series={series}: {len(data['markets'])} markets")
            all_markets.extend(data["markets"])

    # Try events endpoint for game-day markets
    data = kalshi_fetch("/trade-api/v2/events?status=open&limit=200&series_ticker=KXMLB")
    if data and data.get("events"):
        for ev in data.get("events", []):
            ev_title = ev.get("title", "").lower()
            if any(x in ev_title for x in ["vs", " at ", "game"]):
                print(f"  [INFO] Game event: {ev.get('event_ticker')} | {ev.get('title')}")
                all_markets.extend(ev.get("markets", []))

    # Fallback: scan general markets for game-like titles
    if not all_markets:
        data = kalshi_fetch("/trade-api/v2/markets?status=open&limit=200")
        if data:
            for m in data.get("markets", []):
                t = (m.get("yes_sub_title") or "").lower()
                e = m.get("event_ticker", "").lower()
                if any(x in t or x in e for x in [" vs ", " @ ", "wins tonight", "win today"]):
                    all_markets.append(m)

    if not all_markets:
        print("  [WARN] No single-game Kalshi markets found")
        return {"error": "no_game_markets", "markets": []}

    markets = []
    for m in all_markets:
        yes_bid = m.get("yes_bid_dollars")
        yes_ask = m.get("yes_ask_dollars")
        try:
            implied = round((float(yes_bid) + float(yes_ask)) / 2 * 100, 1)
        except:
            implied = None
        markets.append({
            "ticker":       m.get("ticker", ""),
            "title":        m.get("yes_sub_title") or m.get("ticker", ""),
            "yes_bid":      yes_bid,
            "yes_ask":      yes_ask,
            "no_bid":       m.get("no_bid_dollars"),
            "implied_pct":  implied,
            "volume_24h":   m.get("volume_24h_fp", 0),
            "close_time":   m.get("close_time", ""),
            "event_ticker": m.get("event_ticker", ""),
        })

    markets.sort(key=lambda x: float(x.get("volume_24h") or 0), reverse=True)
    print(f"  [INFO] Kalshi: {len(markets)} game markets loaded")
    return {"error": None, "markets": markets}


# ── Mispriced / Longshot Radar ────────────────────────────────────────────────
# Scans ALL open Kalshi markets (every category, not just MLB) for "fade the
# overconfident favorite" candidates: a cheap side priced at an extreme, in a
# volume band that's liquid enough to trust/exit but thin enough to still be
# inefficient. The Kalshi API is slow (~12s / 1000 markets) and floods the feed
# with zero-volume auto-generated parlay markets, so the scan runs on a
# background thread and caches results; the UI reads the cache instantly.

RADAR_CACHE_FILE = "radar_cache.json"
RADAR_LOG_FILE   = "radar_log.json"

# Defaults — overridable per-scan via /api/radar/rescan query params.
RADAR_WINDOW_DAYS = 7         # only markets closing within this many days
RADAR_CHEAP_MAX   = 0.15      # a side priced <= this ($) is a "cheap side" candidate
RADAR_MIN_VOL     = 1000      # min 24h volume ($): liquid enough to trust / exit
RADAR_MAX_VOL     = 250000    # max 24h volume ($): thin enough to still be inefficient
RADAR_REFRESH_SEC = 900       # background re-scan cadence (15 min)
RADAR_MAX_PAGES   = 40        # safety cap so a sweep can't run forever (~40k markets)

_radar_lock  = threading.Lock()
_radar_event = threading.Event()   # set to trigger an immediate re-scan
_radar_state = {
    "scanned_at":      None,
    "scanning":        False,
    "markets_scanned": 0,
    "pages":           0,
    "candidates":      [],
    "config":          {},
    "error":           None,
}

def _f(x, d=0.0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return d

# Coarse category from ticker/event prefix + title keywords. Kalshi markets
# carry no clean category field, so we infer one — good enough to bucket and to
# flag the "deadline" markets where optimism bias is strongest.
_CATEGORY_PREFIXES = [
    ("KXMLB", "Sports · MLB"),   ("KXNBA", "Sports · NBA"),   ("KXWNBA", "Sports · WNBA"),
    ("KXNFL", "Sports · NFL"),   ("KXNHL", "Sports · NHL"),   ("KXNCAA", "Sports · NCAA"),
    ("KXUFC", "Sports · UFC"),   ("KXF1",  "Sports · F1"),    ("KXTENNIS", "Sports · Tennis"),
    ("KXSOCCER", "Sports · Soccer"), ("KXEPL", "Sports · Soccer"), ("KXGOLF", "Sports · Golf"),
    ("KXCPI", "Economics"),      ("KXFED", "Economics"),      ("KXGDP", "Economics"),
    ("KXPAYROLL", "Economics"),  ("KXRATE", "Economics"),     ("KXINX", "Economics"),
    ("KXBTC", "Crypto"),         ("KXETH", "Crypto"),         ("KXSOL", "Crypto"),
    ("KXHIGH", "Weather"),       ("KXTEMP", "Weather"),       ("KXRAIN", "Weather"),
    ("KXPRES", "Politics"),      ("KXSENATE", "Politics"),    ("KXHOUSE", "Politics"),
]
_TECH_KEYWORDS = ("gpt", "claude", "openai", "anthropic", "llm", "model", "release",
                  "launch", "ship", "iphone", "tesla", "spacex", "starship", "gemini")
_DEADLINE_RE = re.compile(
    r"\b(by|before|on or before|release|launch|ship|announce|debut)\b", re.I)

def _categorize(ticker, event_ticker, title):
    t = (event_ticker or ticker or "").upper()
    for pref, label in _CATEGORY_PREFIXES:
        if t.startswith(pref):
            return label
    low = (title or "").lower()
    if any(k in low for k in _TECH_KEYWORDS):
        return "Tech / AI"
    return "Other"

def _radar_fee(price):
    """Kalshi per-contract trading fee (per $1 notional), rounded up to the cent.
    fee = ceil(0.07 * price * (1 - price)). Highest near 50c, tiny at extremes."""
    return math.ceil(0.07 * price * (1.0 - price) * 100) / 100.0

def _hours_to(close_iso):
    try:
        ct = datetime.fromisoformat(close_iso.replace("Z", "+00:00"))
        return round((ct - datetime.now(timezone.utc)).total_seconds() / 3600, 1)
    except Exception:
        return None

def radar_scan_once(window_days=RADAR_WINDOW_DAYS, cheap_max=RADAR_CHEAP_MAX,
                    min_vol=RADAR_MIN_VOL, max_vol=RADAR_MAX_VOL):
    """One sweep. Returns a state dict. Paginates markets closing inside the
    window, skips auto-generated parlays, keeps extreme-priced candidates that
    have a real two-sided book and sit inside the volume band."""
    if not KALSHI_API_KEY:
        return {"error": "no_key", "candidates": [], "markets_scanned": 0,
                "pages": 0, "scanned_at": datetime.now(timezone.utc).isoformat(),
                "config": {}}

    now    = datetime.now(timezone.utc)
    min_ts = int(now.timestamp())
    max_ts = int((now + timedelta(days=window_days)).timestamp())

    cursor, pages, scanned, cands = None, 0, 0, []
    while pages < RADAR_MAX_PAGES:
        path = (f"/trade-api/v2/markets?status=open&limit=1000"
                f"&min_close_ts={min_ts}&max_close_ts={max_ts}")
        if cursor:
            path += f"&cursor={cursor}"
        d = kalshi_fetch(path)
        if not d:
            break
        ms = d.get("markets", [])
        if not ms:
            break
        pages   += 1
        scanned += len(ms)

        for m in ms:
            tk = m.get("ticker", "")
            if tk.startswith("KXMVE"):          # skip auto-generated parlay junk
                continue
            v24 = _f(m.get("volume_24h_fp"))
            if v24 < min_vol or v24 > max_vol:
                continue
            yb, ya = _f(m.get("yes_bid_dollars")), _f(m.get("yes_ask_dollars"))
            nb, na = _f(m.get("no_bid_dollars")),  _f(m.get("no_ask_dollars"))
            if not (yb > 0 and ya > 0 and nb > 0 and na > 0):
                continue                        # need a real two-sided book

            # The cheap side = the underdog you'd buy to fade the favorite.
            if ya <= cheap_max:
                side, entry, spread = "YES", ya, round(ya - yb, 4)
            elif na <= cheap_max:
                side, entry, spread = "NO", na, round(na - nb, 4)
            else:
                continue

            fee = _radar_fee(entry)
            event_ticker = m.get("event_ticker", "")
            # Kalshi web deep-link uses the SERIES ticker (the part before the
            # first '-'), lowercased — not the full event ticker.
            series_ticker = event_ticker.split("-")[0] if event_ticker else ""
            title = m.get("title") or m.get("yes_sub_title") or tk
            cands.append({
                "ticker":       tk,
                "event_ticker": event_ticker,
                "title":        title,
                "category":     _categorize(tk, event_ticker, title),
                "is_deadline":  bool(_DEADLINE_RE.search(title)),
                "side":         side,                       # side you'd BUY
                "entry_price":  round(entry, 4),            # its $ price ≈ implied prob
                "implied_pct":  round(entry * 100, 1),      # market's odds of the cheap side
                "spread":       spread,
                "fee":          fee,
                "breakeven_pct": round((entry + fee) * 100, 1),  # true prob needed to break even
                "cost_pct":     round((fee + spread) / entry * 100, 1) if entry else None,
                "volume_24h":   round(v24, 0),
                "open_interest": round(_f(m.get("open_interest_fp")), 0),
                "liquidity":    round(_f(m.get("liquidity_dollars")), 0),
                "hours_to_close": _hours_to(m.get("close_time", "")),
                "close_time":   m.get("close_time", ""),
                "url":          f"https://kalshi.com/markets/{series_ticker.lower()}" if series_ticker
                                else "https://kalshi.com",
            })
        # Publish progress so the UI streams partial results mid-sweep.
        with _radar_lock:
            _radar_state["markets_scanned"] = scanned
            _radar_state["pages"]           = pages
            _radar_state["candidates"]      = sorted(
                cands, key=lambda c: (c["is_deadline"], c["volume_24h"]), reverse=True)

        cursor = d.get("cursor")
        if not cursor:
            break
        time.sleep(0.3)   # be gentle on the API

    # Deadline candidates first (strongest edge), then by volume.
    cands.sort(key=lambda c: (c["is_deadline"], c["volume_24h"]), reverse=True)
    return {
        "scanned_at":      now.isoformat(),
        "markets_scanned": scanned,
        "pages":           pages,
        "candidates":      cands,
        "config": {"window_days": window_days, "cheap_max": cheap_max,
                   "min_vol": min_vol, "max_vol": max_vol},
        "error":           None,
    }

def _radar_save_cache():
    try:
        with _radar_lock:
            snapshot = dict(_radar_state)
        with open(RADAR_CACHE_FILE, "w") as f:
            json.dump(snapshot, f)
    except Exception as e:
        print(f"  [WARN] radar cache save: {e}")

def _radar_load_cache():
    try:
        with open(RADAR_CACHE_FILE) as f:
            data = json.load(f)
        with _radar_lock:
            _radar_state.update(data)
            _radar_state["scanning"] = False
        print(f"  [INFO] Radar cache loaded: {len(data.get('candidates', []))} candidates")
    except Exception:
        pass

def _radar_loop():
    """Background worker: scan on boot, then every RADAR_REFRESH_SEC, or whenever
    an immediate rescan is requested via _radar_event."""
    while True:
        cfg = {}
        with _radar_lock:
            cfg = dict(_radar_state.get("_pending_cfg") or {})
            _radar_state["_pending_cfg"] = None
            _radar_state["scanning"] = True
        try:
            res = radar_scan_once(**cfg) if cfg else radar_scan_once()
            with _radar_lock:
                _radar_state.update(res)
                _radar_state["scanning"] = False
            _radar_save_cache()
            _radar_check_watchlist()
            n = len(res.get("candidates", []))
            print(f"  [INFO] Radar sweep done: {res.get('markets_scanned',0)} scanned, {n} candidates")
        except Exception as e:
            with _radar_lock:
                _radar_state["scanning"] = False
                _radar_state["error"]    = str(e)
            print(f"  [WARN] Radar sweep error: {e}")
        _radar_event.wait(timeout=RADAR_REFRESH_SEC)
        _radar_event.clear()

def start_radar_scanner():
    _radar_load_cache()
    threading.Thread(target=_radar_loop, daemon=True).start()

def request_radar_rescan(cfg=None):
    with _radar_lock:
        if _radar_state.get("scanning"):
            return False
        _radar_state["_pending_cfg"] = cfg or {}
    _radar_event.set()
    return True

# ── Radar calibration log (does 6c NO actually resolve NO > 6% of the time?) ──
def load_radar_log():
    try:
        with open(RADAR_LOG_FILE) as f:
            return json.load(f)
    except Exception:
        return []

def save_radar_log(rows):
    with open(RADAR_LOG_FILE, "w") as f:
        json.dump(rows, f, indent=2)

def radar_watch(body):
    log = load_radar_log()
    if any(r.get("ticker") == body.get("ticker") and r.get("status") == "watching" for r in log):
        return {"ok": True, "duplicate": True}
    log.append({
        "id":           datetime.now().strftime("%Y%m%d%H%M%S%f"),
        "ticker":       body.get("ticker", ""),
        "title":        body.get("title", ""),
        "category":     body.get("category", ""),
        "side":         body.get("side", ""),
        "entry_price":  body.get("entry_price"),
        "implied_pct":  body.get("implied_pct"),
        "breakeven_pct": body.get("breakeven_pct"),
        "volume_24h":   body.get("volume_24h"),
        "thesis":       body.get("thesis", ""),
        "logged_at":    datetime.now(timezone.utc).isoformat(),
        "status":       "watching",     # watching / won / lost
        "result":       None,
        "resolved_at":  None,
    })
    save_radar_log(log)
    return {"ok": True}

def _radar_check_watchlist():
    """Resolve any 'watching' entries whose Kalshi market has settled, recording
    whether the cheap side you flagged actually won."""
    log = load_radar_log()
    changed = False
    for e in log:
        if e.get("status") != "watching":
            continue
        d = kalshi_fetch(f"/trade-api/v2/markets/{e['ticker']}")
        m = (d or {}).get("market", {})
        result = (m.get("result") or "").lower()   # 'yes' / 'no' once settled
        if result in ("yes", "no"):
            e["status"]      = "won" if (e.get("side", "").lower() == result) else "lost"
            e["result"]      = result
            e["resolved_at"] = datetime.now(timezone.utc).isoformat()
            changed = True
    if changed:
        save_radar_log(log)
    return log

def radar_calibration(log):
    """Summary + per-bucket calibration: did flagged cheap sides win more often
    than their implied price said they would?"""
    settled = [r for r in log if r.get("status") in ("won", "lost")]
    wins    = sum(1 for r in settled if r["status"] == "won")
    # Expected wins = sum of implied probabilities (a fair market wins exactly that often).
    exp = sum((_f(r.get("implied_pct")) / 100.0) for r in settled)
    return {
        "watching":     sum(1 for r in log if r.get("status") == "watching"),
        "settled":      len(settled),
        "won":          wins,
        "lost":         len(settled) - wins,
        "actual_win_pct":   round(wins / len(settled) * 100, 1) if settled else None,
        "implied_win_pct":  round(exp / len(settled) * 100, 1) if settled else None,
        "edge_pts":     round((wins - exp) / len(settled) * 100, 1) if settled else None,
    }


# ── Bets Journal ──────────────────────────────────────────────────────────────
def load_bets():
    try:
        with open(BETS_FILE, "r") as f:
            return json.load(f)
    except:
        return []

def save_bets(bets):
    with open(BETS_FILE, "w") as f:
        json.dump(bets, f, indent=2)

# ── HTTP Handler ──────────────────────────────────────────────────────────────
class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print(f"[{datetime.now().strftime('%H:%M:%S')}] {fmt % args}")

    def send_json(self, data, status=200):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type",   "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, path, ctype):
        try:
            with open(path, "rb") as f:
                body = f.read()
            self.send_response(200)
            self.send_header("Content-Type",   ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except FileNotFoundError:
            self.send_response(404); self.end_headers()

    def do_GET(self):
        path = self.path.split("?")[0]

        if path in ("/", "/index.html"):
            self.send_file("index.html", "text/html")
        elif path == "/api/markets":
            print("[API] Fetching odds markets...")
            self.send_json(get_odds_markets())
        elif path == "/api/kalshi":
            print("[API] Fetching Kalshi live odds...")
            self.send_json(get_kalshi_odds())
        elif path == "/api/radar":
            with _radar_lock:
                state = {k: v for k, v in _radar_state.items() if not k.startswith("_")}
            self.send_json(state)
        elif path == "/api/radar/watchlist":
            log = load_radar_log()
            self.send_json({"watchlist": log, "calibration": radar_calibration(log)})
        elif path == "/api/bets":
            self.send_json(load_bets())
        elif path == "/api/team_analysis":
            params = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            team   = params.get("team", [""])[0]
            print(f"[API] Team analysis (legacy): {team}")
            self.send_json(get_team_analysis(team))
        elif path == "/api/matchup_analysis":
            params = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            home   = params.get("home", [""])[0]
            away   = params.get("away", [""])[0]
            print(f"[API] Matchup analysis: {away} @ {home}")
            self.send_json(get_matchup_analysis(home, away))
        elif path == "/api/pitchers":
            print("[API] Fetching Savant pitcher stats...")
            self.send_json(get_savant_pitcher_stats())
        elif path == "/api/batters":
            print("[API] Fetching Savant batter stats...")
            self.send_json(get_savant_batter_stats())
        elif path == "/api/news":
            print("[API] Fetching ESPN MLB news...")
            self.send_json(get_mlb_news())
        elif path == "/api/games":
            print("[API] Fetching today's games...")
            self.send_json(get_todays_games())
        elif path.startswith("/api/youtube"):
            params = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            q      = params.get("q", ["MLB"])[0]
            print(f"[API] YouTube: {q}")
            self.send_json(scrape_youtube(q))
        else:
            self.send_response(404); self.end_headers()

    def do_POST(self):
        path = self.path.split("?")[0]
        length = int(self.headers.get("Content-Length", 0))
        body   = json.loads(self.rfile.read(length).decode()) if length else {}

        if path == "/api/bets":
            # Save a new bet
            bets = load_bets()
            bet  = {
                "id":         datetime.now().strftime("%Y%m%d%H%M%S%f"),
                "date":       body.get("date", datetime.now().strftime("%Y-%m-%d")),
                "game":       body.get("game", ""),
                "pick":       body.get("pick", ""),
                "bet_type":   body.get("bet_type", "moneyline"),
                "odds":       body.get("odds", ""),
                "stake":      body.get("stake", ""),
                "kalshi_yes": body.get("kalshi_yes", ""),
                "result":     body.get("result", "pending"),  # pending / won / lost
                "payout":     body.get("payout", ""),
                "notes":      body.get("notes", ""),
            }
            bets.append(bet)
            save_bets(bets)
            print(f"[BETS] Saved: {bet['game']} — {bet['pick']}")
            self.send_json({"ok": True, "bet": bet})

        elif path == "/api/bets/update":
            # Update result of existing bet
            bets  = load_bets()
            bid   = body.get("id")
            for b in bets:
                if b["id"] == bid:
                    b["result"] = body.get("result", b["result"])
                    b["payout"] = body.get("payout", b["payout"])
                    b["notes"]  = body.get("notes",  b["notes"])
                    break
            save_bets(bets)
            self.send_json({"ok": True})

        elif path == "/api/bets/delete":
            bets = [b for b in load_bets() if b["id"] != body.get("id")]
            save_bets(bets)
            self.send_json({"ok": True})

        elif path == "/api/radar/rescan":
            cfg = {}
            for k, cast in (("window_days", int), ("cheap_max", float),
                            ("min_vol", float), ("max_vol", float)):
                if body.get(k) not in (None, ""):
                    try: cfg[k] = cast(body[k])
                    except (TypeError, ValueError): pass
            started = request_radar_rescan(cfg)
            self.send_json({"ok": True, "started": started,
                            "busy": not started})

        elif path == "/api/radar/watch":
            self.send_json(radar_watch(body))

        elif path == "/api/radar/unwatch":
            log = [r for r in load_radar_log() if r.get("id") != body.get("id")]
            save_radar_log(log)
            self.send_json({"ok": True})

        else:
            self.send_response(404); self.end_headers()

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()

if __name__ == "__main__":
    detect_season()
    start_radar_scanner()   # background sweep for mispriced-longshot candidates
    key_status = "✓ Key set" if ODDS_API_KEY != "YOUR_ODDS_API_KEY_HERE" else "✗ No key — paste into ODDS_API_KEY"
    server = HTTPServer(("localhost", PORT), Handler)
    print(f"""
+==========================================+
|   ⚾  MLB Bet Research Hub               |
|                                          |
|   Open  ->  http://localhost:{PORT}        |
|   Stop  ->  Ctrl+C                       |
|                                          |
|   Odds API: {key_status:<28}|
+==========================================+
""")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[INFO] Stopped.")