# ⚾ MLB Bet Research Hub

A local dashboard that aggregates everything you need to research MLB bets on Kalshi/PrizePicks — in one place.

## What it shows

| Section | Source | Data |
|---|---|---|
| **Left sidebar** | ESPN API | Today's MLB games, scores, weather |
| **Main: Markets** | Kalshi API (free) | Open MLB markets, YES/NO prices, implied probability, volume |
| **Per-bet: Market** | Kalshi | Price bar, bid/ask, closes time, link to Kalshi |
| **Per-bet: News** | ESPN News API | MLB headlines filtered to the specific bet |
| **Per-bet: YouTube** | YouTube search | Video picks from cappers related to that bet |
| **Right sidebar** | ESPN News | Live MLB news feed |

## Setup (takes 2 minutes)

**Requirements:** Python 3.7+ (no extra packages needed)

```bash
# 1. Navigate to this folder
cd mlb-dashboard

# 2. Start the server
python server.py

# 3. Open your browser to:
http://localhost:8000
```

That's it. No API keys required for the base version.

## Filters

- **All** — every open Kalshi MLB market
- **High Prob (>65%)** — markets where YES is heavily favored (potential locks)
- **Mid (45–65%)** — coin-flip range, higher risk/reward
- **High Volume** — sorted by 24h trading activity (sharp money)
- **Search bar** — filter by team name, player, or prop type

## Per-bet Research Panel

Click any market row to expand it. Three tabs:

1. **📈 Market** — Kalshi pricing, volume, implied probability bar, direct link
2. **📰 News** — MLB headlines relevant to that bet
3. **▶ YouTube** — Video picks from cappers, plus direct YouTube search link

## Upgrading (optional)

To get richer MLB stats per bet, you can add free API keys:
- **Baseball Savant** — no key needed, scrape directly
- **The Odds API** — free tier at the-odds-api.com (compare lines across books)
- **RotoWire** — injury reports

Add YouTube Data API key for better video results:
```python
YOUTUBE_API_KEY = "your-key-here"  # in server.py
```
