import os, time
import requests
from flask import Flask, jsonify, request, send_from_directory

app = Flask(__name__, static_folder="static")
KEY = os.environ.get("ODDS_API_KEY")  # set this on your machine, never in the code
BASE = "https://api.the-odds-api.com/v4"
GROUPS = {"Soccer": "Football", "Cricket": "Cricket", "Tennis": "Tennis"}
TTL = 30          # seconds to cache each sport, saves your free quota
MAX_LEAGUES = 3   # leagues fetched per sport (each costs quota)
_cache = {}


def api(path, **params):
    params["apiKey"] = KEY
    r = requests.get(BASE + path, params=params, timeout=10)
    r.raise_for_status()
    return r.json(), r.headers.get("x-requests-remaining")


def build(group):
    sports, _ = api("/sports/")
    keys = [s for s in sports if s["group"] == group and s["active"] and not s.get("has_outrights")][:MAX_LEAGUES]
    events, remaining = [], None
    now = time.time()
    for s in keys:
        data, remaining = api(f"/sports/{s['key']}/odds", regions="uk,eu", markets="h2h", oddsFormat="decimal")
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
            start = time.mktime(time.strptime(e["commence_time"], "%Y-%m-%dT%H:%M:%SZ")) - time.timezone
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
        return jsonify(error="Set the ODDS_API_KEY environment variable"), 500
    group = request.args.get("group", "Soccer")
    if group not in GROUPS:
        return jsonify(error="Unknown sport"), 400
    hit = _cache.get(group)
    if hit and time.time() - hit[0] < TTL:
        return jsonify(hit[1])
    try:
        data = build(group)
    except requests.HTTPError as e:
        return jsonify(error=f"Odds API error: {e.response.status_code}"), 502
    _cache[group] = (time.time(), data)
    return jsonify(data)


@app.route("/")
def index():
    return send_from_directory("static", "index.html")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
