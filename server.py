import os, time, calendar
import requests
from flask import Flask, jsonify, request, send_from_directory

app = Flask(__name__, static_folder="static")
KEY = os.environ.get("ODDS_API_KEY")   # set on Render, never in the code
BASE = "https://api.the-odds-api.com/v4"
TTL = 60            # seconds each sport is cached (protects your free quota)
REGIONS = "eu"      # one region = fewer credits used per request

# Football leagues you asked for (The Odds API keys)
FOOTBALL = [
    "soccer_epl", "soccer_france_ligue_one", "soccer_germany_bundesliga",
    "soccer_italy_serie_a", "soccer_spain_la_liga", "soccer_uefa_champs_league",
    "soccer_uefa_europa_league", "soccer_uefa_europa_conference_league",
]
MAX_TENNIS = 3
_cache, _sports = {}, {"t": 0, "data": []}


def api(path, **params):
    params["apiKey"] = KEY
    r = requests.get(BASE + path, params=params, timeout=10)
    r.raise_for_status()
    return r.json(), r.headers.get("x-requests-remaining")


def active_sports():
    # The list of sports is free to call, so refresh it every 10 minutes
    if time.time() - _sports["t"] > 600:
        _sports["data"], _ = api("/sports/")
        _sports["t"] = time.time()
    return _sports["data"]


def pick_leagues(group):
    sports = [s for s in active_sports() if s["active"] and not s.get("has_outrights")]
    if group == "Soccer":
        by_key = {s["key"]: s for s in sports}
        return [by_key[k] for k in FOOTBALL if k in by_key]
    chosen = [s for s in sports if s["group"] == group]
    return chosen[:MAX_TENNIS] if group == "Tennis" else chosen


def build(group):
    events, remaining, now = [], None, time.time()
    for s in pick_leagues(group):
        try:
            data, remaining = api(f"/sports/{s['key']}/odds", regions=REGIONS, markets="h2h", oddsFormat="decimal")
        except requests.HTTPError:
            continue
        for e in data:
            prices = {}
            for b in e.get("bookmakers", []):
                for o in b["markets"][0]["outcomes"]:
                    prices.setdefault(o["name"], []).append(o["price"])
            if not prices:
                continue
            names = [e["home_team"]] + (["Draw"] if "Draw" in prices else []) + [e["away_team"]]
            avg = {n: sum(prices[n]) / len(prices[n]) for n in names if n in prices}
            inv = {n: 1 / v for n, v in avg.items()}
            tot = sum(inv.values())
            start = calendar.timegm(time.strptime(e["commence_time"], "%Y-%m-%dT%H:%M:%SZ"))
            events.append({
                "id": e["id"], "league": s["title"],
                "title": f"{e['home_team']} - {e['away_team']}",
                "live": start <= now, "start": e["commence_time"],
                "outcomes": [{"name": n, "odds": round(avg[n], 2), "pct": round(100 * inv[n] / tot)} for n in avg],
            })
    events.sort(key=lambda x: (not x["live"], x["start"]))
    return {"events": events, "remaining": remaining, "updated": int(now)}


@app.route("/api/odds")
def odds():
    if not KEY:
        return jsonify(error="Server is missing the ODDS_API_KEY setting"), 500
    group = request.args.get("group", "Soccer")
    if group not in ("Soccer", "Cricket", "Tennis"):
        return jsonify(error="Unknown sport"), 400
    hit = _cache.get(group)
    if hit and time.time() - hit[0] < TTL:
        return jsonify(hit[1])
    try:
        data = build(group)
    except requests.HTTPError as e:
        return jsonify(error=f"Odds API error {e.response.status_code}. Check the key or your monthly limit."), 502
    _cache[group] = (time.time(), data)
    return jsonify(data)


@app.route("/")
def index():
    return send_from_directory("static", "index.html")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
