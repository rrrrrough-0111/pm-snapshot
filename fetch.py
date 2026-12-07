#!/usr/bin/env python3
"""Hourly snapshot of public Polymarket market data (Gamma API).

Writes into OUT_DIR:
  latest.json        open events (top by 24h volume, plus a few topic tags), trimmed to the fields below
  sample-event.json  the first event exactly as the API returned it, for schema checks

Standard library only. Exits non-zero (and writes nothing) when the snapshot looks broken,
so the previous good snapshot stays published.
"""
import gzip
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API = "https://gamma-api.polymarket.com/events"
UA = "pm-snapshot/1.0"
TOP_PAGES, PAGE = 3, 100          # top 300 open events by 24h volume
TAGS = ["economy", "fed", "fed-rates", "inflation", "cpi", "macro-indicators", "recession", "tariffs", "trade",
        "geopolitics", "china", "oil", "shipping", "middle-east", "ukraine", "politics", "crypto", "stocks", "equities",
        "business", "finance", "ai", "big-tech"]
PER_TAG = 50
MARKETS_PER_EVENT = 20             # union of the most traded and the highest-priced open markets
MIN_EVENTS = 50
EVENT_FIELDS = ("id", "slug", "title", "startDate", "endDate", "volume", "volume24hr", "volume1wk", "volume1mo",
                "liquidity", "openInterest", "negRisk", "seriesSlug", "commentCount", "closed", "active")
MARKET_FIELDS = ("id", "question", "groupItemTitle", "outcomes", "outcomePrices", "lastTradePrice", "bestBid", "bestAsk",
                 "oneHourPriceChange", "oneDayPriceChange", "oneWeekPriceChange", "oneMonthPriceChange",
                 "volumeNum", "volume24hr", "volume1wk", "liquidityNum", "endDate", "acceptingOrders", "active", "closed")
TEXT_LIMIT = 300


def get(params):
    url = API + "?" + urllib.parse.urlencode(params)
    for attempt in range(3):
        try:
            # Large /events pages are served gzip-only (HTTP 406 without Accept-Encoding: gzip).
            headers = {"User-Agent": UA, "Accept": "application/json", "Accept-Encoding": "gzip"}
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
                raw = r.read()
                if r.headers.get("Content-Encoding", "").lower() == "gzip" or raw[:2] == b"\x1f\x8b":
                    raw = gzip.decompress(raw)
            data = json.loads(raw)
            if not isinstance(data, list):
                raise ValueError("expected a list, got " + type(data).__name__)
            return data
        except urllib.error.HTTPError as error:
            if error.code not in (429, 500, 502, 503, 504) or attempt == 2:
                body = error.read()[:200].decode("utf-8", "replace").replace("\n", " ")
                raise RuntimeError(f"HTTP {error.code} for {url}: {body}") from None
        except (urllib.error.URLError, OSError, ValueError):
            if attempt == 2:
                raise
        time.sleep(3 * (attempt + 1))


def pick(item, fields):
    out = {}
    for key in fields:
        value = item.get(key)
        if isinstance(value, str):
            out[key] = value if len(value) <= TEXT_LIMIT else value[:TEXT_LIMIT] + "…"
        elif value is None or isinstance(value, (bool, int, float)):
            if value is not None:
                out[key] = value
    return out


def number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def yes_price(market):
    try:
        return number(json.loads(market.get("outcomePrices") or "[]")[0])
    except (ValueError, IndexError, TypeError):
        return 0.0


def trim(event):
    out = pick(event, EVENT_FIELDS)
    out["tags"] = [tag.get("slug") for tag in event.get("tags") or [] if isinstance(tag, dict) and tag.get("slug")]
    markets = [m for m in event.get("markets") or [] if isinstance(m, dict) and not m.get("closed")]
    half = MARKETS_PER_EVENT // 2
    traded = sorted(markets, key=lambda m: number(m.get("volume24hr")) or number(m.get("volumeNum")), reverse=True)
    priced = sorted(markets, key=yes_price, reverse=True)
    keep, seen = [], set()
    for m in traded[:half] + priced[:half] + traded[half:]:
        if len(keep) >= MARKETS_PER_EVENT:
            break
        if id(m) not in seen:
            seen.add(id(m))
            keep.append(m)
    out["marketCount"] = len(markets)
    out["markets"] = [pick(m, MARKET_FIELDS) for m in keep]
    return out


def main(out_dir):
    base = {"active": "true", "closed": "false", "archived": "false", "order": "volume24hr", "ascending": "false"}
    events, via, failed, ok, sample = {}, {}, [], 0, None

    def take(rows, reason):
        nonlocal sample
        for event in rows:
            key = str(event.get("id") or event.get("slug") or "")
            if not key:
                continue
            if sample is None:
                sample = event
            events.setdefault(key, event)
            via.setdefault(key, [])
            if reason not in via[key]:
                via[key].append(reason)

    for page in range(TOP_PAGES):
        try:
            take(get({**base, "limit": PAGE, "offset": page * PAGE}), "top")
            ok += 1
        except Exception as error:  # the top list is required; tags are optional
            print(f"::error::top page {page} failed: {error}")
            failed.append(f"top:{page}")
        time.sleep(0.5)
    if "top:0" in failed:
        sys.exit("::error::top list unavailable")
    for tag in TAGS:
        try:
            take(get({**base, "limit": PER_TAG, "tag_slug": tag}), "tag:" + tag)
            ok += 1
        except Exception as error:
            print(f"::warning::tag {tag} failed: {error}")
            failed.append("tag:" + tag)
        time.sleep(0.5)

    rows = []
    for key, event in events.items():
        row = trim(event)
        row["via"] = via[key]
        rows.append(row)
    rows.sort(key=lambda e: number(e.get("volume24hr")), reverse=True)
    if len(rows) < MIN_EVENTS:
        sys.exit(f"::error::only {len(rows)} events; not publishing")

    payload = {
        "schema": "pm-snapshot/1",
        "source": API,
        "fetchedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "requests": {"ok": ok, "failed": failed},
        "events": rows,
    }
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "latest.json").write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (out / "sample-event.json").write_text(json.dumps(sample, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(rows)} events, {sum(len(e['markets']) for e in rows)} markets, {ok} requests ok, failed={failed or '-'}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "out")
