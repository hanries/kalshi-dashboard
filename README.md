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

## 🎯 Mispriced / Longshot Radar

A second view (top-nav toggle) that scans **every Kalshi category**, not just MLB,
for the *fade-the-overconfident-favorite* setup: a **cheap side priced at an
extreme** sitting in a **volume band** — liquid enough to trust and exit, thin
enough to still be inefficient.

How it works:

- A **background thread** sweeps all markets closing within N days every ~15 min
  and caches candidates, so the UI loads instantly (the Kalshi API is slow and
  floods the feed with zero-volume auto-generated parlays, which are filtered out).
- Each candidate shows the **cost-adjusted break-even %** — the true win
  probability you'd need *after* Kalshi's fee, not the headline price — plus a
  **cost-drag %** (fee + spread as a share of your stake). A 2¢ longshot with 100%
  cost drag is the tool telling you the "mispricing" is an illusion eaten by fees.
- **Deadline-style markets** ("by …", release/launch/ship) are tagged ⏳ and
  sorted first, since that's where crowd optimism is strongest.
- Tune the cheap-side cutoff, volume band, and close-window, then **Rescan**.

### Calibration (the honest scoreboard)

One winning longshot proves nothing. Hit **+ Watch** on candidates you'd actually
bet; each records the price + your thesis, and resolutions get graded
automatically. Over many bets the calibration panel shows **actual win %** vs
**implied win %** and your **edge in points** — the only real test of whether your
reads beat the market. Expect to lose most of these bets; size each one tiny.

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
