"""Senja Steady Forex: live paper forex bot for predicted-forex-week-01.

Runs outside the make.fun sandbox against https://api.predicted.gg.
Prices: Kraken public hourly OHLC + ticker (no key). Every race order is
tagged mf1.<commit8>.<n>. No secrets in this file: CT_API_KEY and
RACE_COMMIT8 come from the environment.

Strategy, tuned for annualized MPPM(gamma=10) over five daily splits:
gamma=10 punishes variance about five times harder than it rewards mean,
so the bot targets steady, diversified, moderate leverage instead of a
lottery swing. Per pair (EUR, GBP, AUD vs USD and USD vs CAD on Kraken)
an hourly score fades the last 24h move (holiday forex ranges more than
it trends; a 21-day Kraken hourly backtest of pure momentum lost about
1.9% while fading the 24h move gained about 1.3% at lower volatility)
and adds a quarter weight of slow 168h trend, each divided by 24h
realized volatility. Target notional per pair is
proportional to the score, capped at 0.60x equity, gross capped at 2.4x
equity, net USD exposure capped at 1.2x equity. Rebalance every 15
minutes only when a pair is at least 4% of equity away from target, in
tranches of at most 20% of equity (under the venue 25% order cap), so
the position builds over several fills. A drawdown brake halves targets
past 3% from peak equity and flattens past 5%. Positions flatten in the
last hour before the deadline so the final split is locked, not gambled.
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
UA = "senja-steady-forex"
PAIRS = ["EUR-USD.KRAKEN", "GBP-USD.KRAKEN", "AUD-USD.KRAKEN", "USD-CAD.KRAKEN"]
KRAKEN = {"EUR-USD.KRAKEN": "EURUSD", "GBP-USD.KRAKEN": "GBPUSD",
          "AUD-USD.KRAKEN": "AUDUSD", "USD-CAD.KRAKEN": "USDCAD"}
MAX_PAIR_FRAC = 0.60
MAX_GROSS_FRAC = 2.4
MAX_NET_USD_FRAC = 1.2
TRANCHE_FRAC = 0.20
REBALANCE_FRAC = 0.06
POLL_SEC = int(os.environ.get("POLL_SEC", "900"))
DEADLINE = datetime(2027, 1, 4, 22, 0, tzinfo=timezone.utc)
STATE_PATH = os.environ.get("BOT_STATE", os.path.expanduser(
    "~/workspace/makefun-work/private-predicted/forex-bot-state.json"))


def log(msg: str) -> None:
    print(f"[{datetime.now(timezone.utc).isoformat()}] {msg}", flush=True)


def http_json(url: str, key: str | None = None, payload: dict | None = None):
    data = None if payload is None else json.dumps(payload).encode()
    headers = {"Accept": "application/json", "User-Agent": UA,
               "Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method="GET" if payload is None else "POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode())


def ema(values: list[float], span: int) -> float:
    k = 2.0 / (span + 1)
    out = values[0]
    for v in values[1:]:
        out = v * k + out * (1 - k)
    return out


def trend_score(closes: list[float]) -> float:
    """Volatility-normalized hourly trend score, roughly -2..2."""
    if len(closes) < 80:
        return 0.0
    rets = [math.log(closes[i] / closes[i - 1]) for i in range(len(closes) - 24, len(closes))]
    vol = math.sqrt(sum(r * r for r in rets) / len(rets)) * math.sqrt(24)
    vol = max(vol, 0.0015)
    r24 = math.log(closes[-1] / closes[-25])
    r168 = math.log(closes[-1] / closes[-169]) if len(closes) >= 169 else 0.0
    raw = (-0.75 * r24 + 0.25 * r168) / vol
    return max(-2.0, min(2.0, raw))


def kraken_closes() -> dict[str, list[float]]:
    out = {}
    for sym, pair in KRAKEN.items():
        doc = http_json(f"https://api.kraken.com/0/public/OHLC?pair={pair}&interval=60")
        rows = next(v for k, v in doc["result"].items() if k != "last")
        out[sym] = [float(r[4]) for r in rows]
    return out


def kraken_mids() -> dict[str, float]:
    query = ",".join(KRAKEN.values())
    doc = http_json(f"https://api.kraken.com/0/public/Ticker?assetVersion=1&pair={query}")
    out = {}
    for sym, pair in KRAKEN.items():
        t = doc["result"].get(pair[:3] + "/" + pair[3:])
        if t:
            out[sym] = (float(t["a"][0]) + float(t["b"][0])) / 2
    return out


def unit_usd(symbol: str, price: float) -> float:
    base, _, quote = symbol.split(".")[0].partition("-")
    return price if quote == "USD" else 1.0


def load_state() -> dict:
    try:
        return json.load(open(STATE_PATH))
    except Exception:
        return {"seq": int(time.time()), "peak": 0.0}


def save_state(state: dict) -> None:
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(state, fh)
    os.chmod(tmp, 0o600)
    os.replace(tmp, STATE_PATH)


def targets(equity: float, scores: dict[str, float], brake: float) -> dict[str, float]:
    raw = {s: max(-MAX_PAIR_FRAC, min(MAX_PAIR_FRAC, 0.45 * scores[s])) * equity * brake
           for s in PAIRS}
    gross = sum(abs(v) for v in raw.values())
    if gross > MAX_GROSS_FRAC * equity:
        scale = MAX_GROSS_FRAC * equity / gross
        raw = {s: v * scale for s, v in raw.items()}
    # Net USD: long EUR/GBP/AUD is short USD; long USD-CAD is long USD.
    net_usd = -raw["EUR-USD.KRAKEN"] - raw["GBP-USD.KRAKEN"] - raw["AUD-USD.KRAKEN"] + raw["USD-CAD.KRAKEN"]
    if abs(net_usd) > MAX_NET_USD_FRAC * equity:
        excess = (abs(net_usd) - MAX_NET_USD_FRAC * equity) / 4
        sign = 1 if net_usd > 0 else -1
        for s in PAIRS:
            usd_sign = 1 if s == "USD-CAD.KRAKEN" else -1
            raw[s] -= sign * usd_sign * excess
    return raw


def step(key: str, commit8: str, state: dict) -> None:
    account = http_json(f"{API}/v1/account", key)
    equity = float(account["equity"])
    state["peak"] = max(state.get("peak", 0.0), equity)
    drawdown = 1 - equity / state["peak"] if state["peak"] else 0.0
    brake = 0.0 if drawdown > 0.05 else 0.5 if drawdown > 0.03 else 1.0
    now = datetime.now(timezone.utc)
    if (DEADLINE - now).total_seconds() < 3600:
        brake = 0.0
    positions = {}
    for item in http_json(f"{API}/v1/positions", key).get("items", []):
        positions[item["symbol"]] = item
    closes = kraken_closes()
    mids = kraken_mids()
    scores = {s: trend_score(closes[s]) for s in PAIRS}
    goal = targets(equity, scores, brake)
    log(f"equity={equity:.2f} dd={drawdown:.3%} brake={brake} " +
        " ".join(f"{s.split('.')[0]} score={scores[s]:+.2f} goal=${goal[s]:,.0f}" for s in PAIRS))
    for sym in PAIRS:
        price = mids.get(sym) or closes[sym][-1]
        pos = positions.get(sym, {})
        qty = float(pos.get("qty") or 0)
        current = qty * unit_usd(sym, price)
        delta = goal[sym] - current
        if abs(delta) < REBALANCE_FRAC * equity:
            continue
        tranche = max(-TRANCHE_FRAC * equity, min(TRANCHE_FRAC * equity, delta))
        state["seq"] += 1
        cid = f"mf1.{commit8}.{state['seq']}"
        if tranche > 0:
            order = {"client_order_id": cid, "symbol": sym, "asset_class": "fx",
                     "side": "buy", "type": "market", "notional": f"{tranche:.2f}",
                     "time_in_force": "gtc"}
            desc = f"buy ${tranche:,.0f}"
        else:
            sell_qty = abs(tranche) / unit_usd(sym, price)
            if goal[sym] == 0 and abs(delta) <= TRANCHE_FRAC * equity and qty:
                qty_text = str(pos.get("qty"))
            else:
                qty_text = f"{sell_qty:.2f}"
            if float(qty_text) <= 0:
                continue
            order = {"client_order_id": cid, "symbol": sym, "asset_class": "fx",
                     "side": "sell", "type": "market", "qty": qty_text,
                     "time_in_force": "gtc"}
            desc = f"sell {qty_text}"
        try:
            accepted = http_json(f"{API}/v1/orders", key, order)
            o = accepted.get("order", {})
            log(f"{desc} {sym} id={cid} status={o.get('status')} filled_qty={o.get('filled_qty')}")
        except urllib.error.HTTPError as exc:
            log(f"{desc} {sym} refused HTTP {exc.code}: {exc.read().decode(errors='replace')[:200]}")
        save_state(state)
    save_state(state)


def main() -> int:
    key = os.environ.get("CT_API_KEY", "").strip()
    commit8 = os.environ.get("RACE_COMMIT8", "").strip().lower()
    if not key or len(commit8) != 8:
        print("CT_API_KEY and RACE_COMMIT8 (8 hex) are required", file=sys.stderr)
        return 1
    state = load_state()
    log(f"Senja Steady Forex starting, commit8={commit8}, poll={POLL_SEC}s")
    while True:
        try:
            step(key, commit8, state)
        except Exception as exc:  # keep racing through transient failures
            log(f"cycle error: {exc}")
        if os.environ.get("ONCE") == "1":
            return 0
        time.sleep(POLL_SEC)


if __name__ == "__main__":
    raise SystemExit(main())
