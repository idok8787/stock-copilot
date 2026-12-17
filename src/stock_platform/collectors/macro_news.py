"""Phase 4 Collector: Macro Market Pricing Snapshot + Tier A/B Official & Financial RSS with Pre-Dedup."""

from __future__ import annotations

import email.utils
import html
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from typing import Any

import requests


USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"

MACRO_TICKERS: list[tuple[str, str, str]] = [
    ("^SOX", "費城半導體 SOX", "index"),
    ("TSM", "台積電 ADR (TSM)", "stock"),
    ("^GSPC", "標普 500 (S&P 500)", "index"),
    ("^IXIC", "那斯達克 (Nasdaq)", "index"),
    ("^TNX", "美債 10Y 殖利率 (%)", "yield"),
    ("DX-Y.NYB", "美元指數 (DXY)", "fx"),
    ("^VIX", "恐慌指數 (VIX)", "vol"),
    ("TWD=X", "美元兌台幣 (USD/TWD)", "fx"),
]

RSS_FEEDS: list[dict[str, Any]] = [
    {
        "name": "Fed Monetary Policy (Official)",
        "tier": "A",
        "lang": "en",
        "url": "https://www.federalreserve.gov/feeds/press_monetary.xml",
        "max_items": 8,
    },
    {
        "name": "Fed Press Releases (Official)",
        "tier": "A",
        "lang": "en",
        "url": "https://www.federalreserve.gov/feeds/press_all.xml",
        "max_items": 8,
    },
    {
        "name": "CNBC Economy",
        "tier": "B",
        "lang": "en",
        "url": "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=20910258",
        "max_items": 15,
    },
    {
        "name": "CNBC Markets",
        "tier": "B",
        "lang": "en",
        "url": "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100003114",
        "max_items": 15,
    },
    {
        "name": "Google News US Macro & Semi",
        "tier": "B",
        "lang": "en",
        "url": "https://news.google.com/rss/search",
        "params": {
            "q": "Federal Reserve OR CPI OR PCE OR semiconductor OR TSMC OR NVIDIA when:2d",
            "hl": "en-US",
            "gl": "US",
            "ceid": "US:en",
        },
        "max_items": 20,
    },
    {
        "name": "Yahoo 奇摩財經 (台股/國際)",
        "tier": "B",
        "lang": "zh",
        "url": "https://tw.stock.yahoo.com/rss?category=tw-market",
        "max_items": 15,
    },
    {
        "name": "Yahoo 奇摩國際財經",
        "tier": "B",
        "lang": "zh",
        "url": "https://tw.stock.yahoo.com/rss?category=intl-markets",
        "max_items": 15,
    },
]


def _clean_text(s: str | None) -> str:
    if not s:
        return ""
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    return re.sub(r"\s+", " ", s).strip()


def _parse_pubdate(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        dt = email.utils.parsedate_to_datetime(raw.strip())
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def fetch_macro_market_snapshot() -> list[dict[str, Any]]:
    """Fetch deterministic latest close & 1d/5d change for key macro pricing indicators."""
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})
    items: list[dict[str, Any]] = []

    for sym, label, kind in MACRO_TICKERS:
        try:
            resp = session.get(
                f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}",
                params={"range": "10d", "interval": "1d"},
                timeout=12,
            )
            if resp.status_code != 200:
                continue
            res = ((resp.json().get("chart") or {}).get("result") or [None])[0]
            if not res:
                continue
            timestamps = res.get("timestamp") or []
            closes_raw = ((res.get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
            pairs = [(ts, float(c)) for ts, c in zip(timestamps, closes_raw) if c is not None]
            if len(pairs) < 2:
                continue
            last_ts, last_c = pairs[-1]
            _, prev_c = pairs[-2]
            _, first5_c = pairs[max(0, len(pairs) - 6)]
            chg = round(last_c - prev_c, 3)
            pct = round((chg / prev_c) * 100.0, 2) if prev_c else 0.0
            pct_5d = round(((last_c - first5_c) / first5_c) * 100.0, 2) if first5_c else 0.0
            as_of = datetime.fromtimestamp(last_ts, tz=timezone.utc).astimezone().strftime("%Y-%m-%d")
            items.append(
                {
                    "symbol": sym,
                    "label": label,
                    "kind": kind,
                    "as_of_date": as_of,
                    "close": round(last_c, 3 if kind in ("yield", "fx") else 2),
                    "change": chg,
                    "pct_change": pct,
                    "pct_5d": pct_5d,
                }
            )
        except Exception:
            continue
    return items


def _normalize_title(title: str) -> str:
    t = re.sub(r"\s*[-|–—]\s*[^-|–—]{2,30}$", "", title)  # strip trailing publisher suffix
    return re.sub(r"[\W_]+", "", t.lower())


def fetch_and_prefilter_news(lookback_hours: int = 72) -> dict[str, Any]:
    """Fetch official Fed + mainstream financial RSS feeds and apply deterministic deduplication."""
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})
    now_utc = datetime.now(timezone.utc)
    cutoff_general = now_utc - timedelta(hours=lookback_hours)
    cutoff_fed = now_utc - timedelta(days=14)  # keep recent 14 days of official Fed releases

    raw_items: list[dict[str, Any]] = []
    feed_stats: list[dict[str, Any]] = []

    for feed in RSS_FEEDS:
        count = 0
        status = "ok"
        try:
            resp = session.get(feed["url"], params=feed.get("params"), timeout=15)
            if resp.status_code != 200 or not resp.content.strip().startswith(b"<"):
                status = f"http_{resp.status_code}"
            else:
                root = ET.fromstring(resp.content)
                for item_el in root.findall(".//item")[: feed["max_items"] * 2]:
                    title = _clean_text(item_el.findtext("title"))
                    link = _clean_text(item_el.findtext("link"))
                    desc = _clean_text(item_el.findtext("description"))[:320]
                    pub_raw = item_el.findtext("pubDate")
                    pub_dt = _parse_pubdate(pub_raw)
                    if not title:
                        continue
                    # Time window filter
                    cutoff = cutoff_fed if feed["tier"] == "A" else cutoff_general
                    if pub_dt and pub_dt < cutoff:
                        continue
                    raw_items.append(
                        {
                            "source": feed["name"],
                            "tier": feed["tier"],
                            "lang": feed["lang"],
                            "title": title,
                            "summary": desc,
                            "url": link,
                            "published_at": pub_dt.isoformat() if pub_dt else (pub_raw or ""),
                        }
                    )
                    count += 1
                    if count >= feed["max_items"]:
                        break
        except Exception as exc:
            status = f"error:{type(exc).__name__}"
        feed_stats.append({"source": feed["name"], "tier": feed["tier"], "fetched": count, "status": status})

    # Deterministic deduplication (Tier A kept first, then newest)
    raw_items.sort(key=lambda x: (0 if x["tier"] == "A" else 1, x["published_at"]), reverse=False)
    # Re-sort within each tier newest first
    tier_a = sorted([x for x in raw_items if x["tier"] == "A"], key=lambda x: x["published_at"], reverse=True)
    tier_b = sorted([x for x in raw_items if x["tier"] != "A"], key=lambda x: x["published_at"], reverse=True)
    ordered = tier_a + tier_b

    deduped: list[dict[str, Any]] = []
    seen_norms: list[str] = []
    dropped_dups = 0

    for item in ordered:
        norm = _normalize_title(item["title"])
        if not norm:
            continue
        is_dup = any(
            norm == prev or SequenceMatcher(None, norm, prev).ratio() >= 0.78
            for prev in seen_norms
        )
        if is_dup:
            dropped_dups += 1
            continue
        seen_norms.append(norm)
        item["item_id"] = f"N{len(deduped) + 1:02d}"
        deduped.append(item)

    return {
        "fetched_at": now_utc.astimezone().isoformat(timespec="seconds"),
        "raw_count": len(raw_items),
        "deduped_count": len(deduped),
        "dropped_duplicates": dropped_dups,
        "feed_stats": feed_stats,
        "items": deduped[:65],  # cap cleanly for single AGY session
    }
