"""TWSE + TPEX official post-market collector for Taiwan money flow, sector turnover, prices & institutional NTD flows.

Uses official free public endpoints (zero API key required):
- TWSE BFIAMU: Listed sector turnover value, volume, transactions
- TWSE MI_INDEX (type=ALLBUT0999): TAIEX & sector indices (table 0) + all listed close prices & turnover (table 8)
- TWSE BFI82U: Listed market-wide 3 institutional investors net buy/sell (NTD)
- TWSE MI_MARGN (selectType=MS): Listed market-wide margin & short balances
- TWSE T86 (selectType=ALLBUT0999): All listed stocks 3 institutional investors net shares
- TPEX dailyQuotes: All OTC (上櫃) stocks close prices, pct change & turnover
- TPEX insti/dailyTrade: All OTC (上櫃) stocks 3 institutional investors net shares
"""

from __future__ import annotations

import random
import re
import time
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

import requests


USER_AGENT = "StockPlatformPersonalResearch/0.2 (non-commercial personal study; polite rate-limited)"
PARENT_SECTORS = {"電子類指數", "化學生技醫療類指數"}


@dataclass(slots=True)
class SectorFlowRow:
    sector_name: str
    is_parent: bool
    turnover_ntd: int
    turnover_share_pct: float
    volume_shares: int
    transactions: int
    index_close: float | None
    pct_change: float | None


@dataclass(slots=True)
class StockInstRow:
    symbol: str
    name: str
    market: str  # "TWSE" | "TPEX"
    close_price: float | None
    pct_change: float | None
    turnover_ntd: int
    foreign_net_shares: int
    trust_net_shares: int
    dealer_net_shares: int
    total_net_shares: int
    foreign_net_ntd: int
    trust_net_ntd: int
    dealer_net_ntd: int
    total_net_ntd: int


@dataclass(slots=True)
class TwMarketDaySnapshot:
    trade_date: str  # YYYY-MM-DD
    taiex_close: float
    taiex_change: float
    taiex_pct: float
    total_turnover_ntd: int
    electronic_share_pct: float
    foreign_net_ntd: int
    trust_net_ntd: int
    dealer_prop_net_ntd: int
    dealer_hedge_net_ntd: int
    total_inst_net_ntd: int
    margin_balance_k_ntd: int
    margin_change_k_ntd: int
    short_balance_lots: int
    short_change_lots: int
    sectors: list[SectorFlowRow]
    stock_insts: list[StockInstRow]


def _parse_int(val: Any) -> int:
    s = str(val or "").replace(",", "").strip()
    if not s or s in {"--", "-", "---"}:
        return 0
    try:
        return int(float(s))
    except ValueError:
        return 0


def _parse_float(val: Any) -> float | None:
    s = str(val or "").replace(",", "").replace("+", "").strip()
    if not s or s in {"--", "-", "---", "除權", "除息", "除權息"}:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _clean_sector_name(name: str) -> str:
    return re.sub(r"\s+", "", str(name or "")).strip()


class TwseFlowCollector:
    def __init__(self, delay_range: tuple[float, float] = (0.5, 1.0), timeout: int = 20) -> None:
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": USER_AGENT,
                "Accept": "application/json, text/plain, */*",
                "Referer": "https://www.twse.com.tw/",
            }
        )
        self.delay_range = delay_range
        self.timeout = timeout
        self._last_ts = 0.0

    def _get_json(self, url: str) -> dict[str, Any]:
        elapsed = time.monotonic() - self._last_ts
        min_wait = random.uniform(*self.delay_range)
        if self._last_ts > 0 and elapsed < min_wait:
            time.sleep(min_wait - elapsed)
        resp = self.session.get(url, timeout=self.timeout)
        self._last_ts = time.monotonic()
        resp.raise_for_status()
        return resp.json()

    def fetch_day(self, day: date) -> TwMarketDaySnapshot | None:
        """Fetch all TWSE + TPEX post-market flow datasets for a single calendar date."""
        ymd = day.strftime("%Y%m%d")
        slash_date = day.strftime("%Y/%m/%d")
        iso = day.strftime("%Y-%m-%d")

        # 1. TWSE BFIAMU (fast probe for trading day)
        bfiamu = self._get_json(
            f"https://www.twse.com.tw/rwd/zh/afterTrading/BFIAMU?date={ymd}&response=json"
        )
        if bfiamu.get("stat") != "OK" or not bfiamu.get("data"):
            return None

        # 2. TWSE MI_INDEX ALLBUT0999 (table 0 = indices, table 8 = all listed stock close prices)
        mi_index = self._get_json(
            f"https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?date={ymd}&type=ALLBUT0999&response=json"
        )
        taiex_close = 0.0
        taiex_change = 0.0
        taiex_pct = 0.0
        sector_idx_map: dict[str, tuple[float | None, float | None]] = {}
        twse_price_map: dict[str, tuple[str, float | None, float | None, int]] = {}

        tables = mi_index.get("tables") or []
        if tables and tables[0].get("data"):
            for row in tables[0]["data"]:
                idx_name = _clean_sector_name(row[0])
                close_v = _parse_float(row[1])
                sign_raw = str(row[2])
                pts_v = _parse_float(row[3]) or 0.0
                pct_v = _parse_float(row[4])
                if "-" in sign_raw and pts_v > 0:
                    pts_v = -pts_v
                sector_idx_map[idx_name] = (close_v, pct_v)
                if idx_name == "發行量加權股價指數":
                    taiex_close = close_v or 0.0
                    taiex_change = pts_v
                    taiex_pct = pct_v or 0.0

        # Locate listed daily close quotes table (usually tables[8])
        for t in tables:
            title_t = str(t.get("title", ""))
            if "每日收盤行情" in title_t and t.get("data"):
                for row in t["data"]:
                    if len(row) < 11:
                        continue
                    sym = str(row[0]).strip()
                    name = str(row[1]).strip()
                    turnover = _parse_int(row[4])
                    close_p = _parse_float(row[8])
                    sign_s = str(row[9])
                    diff = _parse_float(row[10]) or 0.0
                    if "-" in sign_s and diff > 0:
                        diff = -diff
                    pct = None
                    if close_p is not None and (close_p - diff) > 0:
                        pct = round((diff / (close_p - diff)) * 100.0, 2)
                    twse_price_map[sym] = (name, close_p, pct, turnover)
                break

        # Parse BFIAMU sectors
        raw_sectors: list[tuple[str, bool, int, int, int]] = []
        leaf_total_turnover = 0
        electronic_turnover = 0
        for row in bfiamu["data"]:
            sname = _clean_sector_name(row[0])
            vol = _parse_int(row[1])
            amt = _parse_int(row[2])
            tx = _parse_int(row[3])
            is_parent = sname in PARENT_SECTORS
            raw_sectors.append((sname, is_parent, amt, vol, tx))
            if not is_parent:
                leaf_total_turnover += amt
            if sname == "電子類指數":
                electronic_turnover = amt

        sectors: list[SectorFlowRow] = []
        for sname, is_parent, amt, vol, tx in raw_sectors:
            share = round((amt / leaf_total_turnover) * 100.0, 2) if leaf_total_turnover > 0 else 0.0
            close_v, pct_v = sector_idx_map.get(sname, (None, None))
            sectors.append(
                SectorFlowRow(
                    sector_name=sname,
                    is_parent=is_parent,
                    turnover_ntd=amt,
                    turnover_share_pct=share,
                    volume_shares=vol,
                    transactions=tx,
                    index_close=close_v,
                    pct_change=pct_v,
                )
            )
        electronic_share_pct = round((electronic_turnover / leaf_total_turnover) * 100.0, 2) if leaf_total_turnover else 0.0

        # 3. TWSE BFI82U (Market-wide institutional NTD)
        bfi82u = self._get_json(
            f"https://www.twse.com.tw/rwd/zh/fund/BFI82U?type=day&dayDate={ymd}&response=json"
        )
        foreign_net = trust_net = dealer_prop = dealer_hedge = total_inst = 0
        if bfi82u.get("stat") == "OK" and bfi82u.get("data"):
            for row in bfi82u["data"]:
                unit = str(row[0]).strip()
                net = _parse_int(row[3])
                if "外資及陸資" in unit or "外資自營商" in unit:
                    foreign_net += net
                elif "投信" in unit:
                    trust_net = net
                elif "自行買賣" in unit:
                    dealer_prop = net
                elif "避險" in unit:
                    dealer_hedge = net
                elif "合計" in unit:
                    total_inst = net

        # 4. TWSE MI_MARGN (Margin & short balances)
        margin_bal_k = margin_chg_k = short_bal_lots = short_chg_lots = 0
        mi_margn = self._get_json(
            f"https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN?date={ymd}&selectType=MS&response=json"
        )
        m_tables = mi_margn.get("tables") or []
        if m_tables and m_tables[0].get("data"):
            for row in m_tables[0]["data"]:
                item = str(row[0]).strip()
                prev_v = _parse_int(row[4])
                curr_v = _parse_int(row[5])
                if "融資金額" in item:
                    margin_bal_k = curr_v
                    margin_chg_k = curr_v - prev_v
                elif "融券" in item:
                    short_bal_lots = curr_v
                    short_chg_lots = curr_v - prev_v

        # 5. TWSE T86 (Listed per-stock institutional net shares -> multiply by close_price for NTD!)
        stock_insts_map: dict[str, StockInstRow] = {}
        t86 = self._get_json(
            f"https://www.twse.com.tw/rwd/zh/fund/T86?date={ymd}&selectType=ALLBUT0999&response=json"
        )
        if t86.get("stat") == "OK" and t86.get("data"):
            for row in t86["data"]:
                if len(row) < 19:
                    continue
                symbol = str(row[0]).strip()
                name = str(row[1]).strip()
                foreign_sh = _parse_int(row[4]) + _parse_int(row[7])
                trust_sh = _parse_int(row[10])
                dealer_sh = _parse_int(row[11])
                total_sh = _parse_int(row[18])
                _, close_p, pct, turnover = twse_price_map.get(symbol, (name, None, None, 0))
                px = close_p or 0.0
                stock_insts_map[symbol] = StockInstRow(
                    symbol=symbol,
                    name=name,
                    market="TWSE",
                    close_price=close_p,
                    pct_change=pct,
                    turnover_ntd=turnover,
                    foreign_net_shares=foreign_sh,
                    trust_net_shares=trust_sh,
                    dealer_net_shares=dealer_sh,
                    total_net_shares=total_sh,
                    foreign_net_ntd=int(round(foreign_sh * px)),
                    trust_net_ntd=int(round(trust_sh * px)),
                    dealer_net_ntd=int(round(dealer_sh * px)),
                    total_net_ntd=int(round(total_sh * px)),
                )

        # Ensure listed stocks with prices but 0 inst trade still appear for theme turnover/pct
        for sym, (name, close_p, pct, turnover) in twse_price_map.items():
            if sym not in stock_insts_map:
                stock_insts_map[sym] = StockInstRow(
                    symbol=sym, name=name, market="TWSE", close_price=close_p, pct_change=pct,
                    turnover_ntd=turnover, foreign_net_shares=0, trust_net_shares=0,
                    dealer_net_shares=0, total_net_shares=0, foreign_net_ntd=0,
                    trust_net_ntd=0, dealer_net_ntd=0, total_net_ntd=0,
                )

        # 6. TPEX (OTC 上櫃) dailyQuotes + insti/dailyTrade
        tpex_price_map: dict[str, tuple[str, float | None, float | None, int]] = {}
        try:
            tpex_q = self._get_json(
                f"https://www.tpex.org.tw/www/zh-tw/afterTrading/dailyQuotes?date={slash_date}&id=&response=json"
            )
            q_tables = tpex_q.get("tables") or []
            if q_tables and q_tables[0].get("data"):
                for row in q_tables[0]["data"]:
                    if len(row) < 10:
                        continue
                    sym = str(row[0]).strip()
                    name = str(row[1]).strip()
                    close_p = _parse_float(row[2])
                    diff = _parse_float(row[3])
                    turnover = _parse_int(row[9])
                    pct = None
                    if close_p is not None and diff is not None and (close_p - diff) > 0:
                        pct = round((diff / (close_p - diff)) * 100.0, 2)
                    tpex_price_map[sym] = (name, close_p, pct, turnover)

            tpex_i = self._get_json(
                f"https://www.tpex.org.tw/www/zh-tw/insti/dailyTrade?type=Daily&sect=EW&date={slash_date}&id=&response=json"
            )
            i_tables = tpex_i.get("tables") or []
            if i_tables and i_tables[0].get("data"):
                for row in i_tables[0]["data"]:
                    if len(row) < 24:
                        continue
                    sym = str(row[0]).strip()
                    name = str(row[1]).strip()
                    foreign_sh = _parse_int(row[10])  # 外資及陸資合計買賣超
                    trust_sh = _parse_int(row[13])    # 投信買賣超
                    dealer_sh = _parse_int(row[22])   # 自營商合計買賣超
                    total_sh = _parse_int(row[23])    # 三大法人合計買賣超
                    _, close_p, pct, turnover = tpex_price_map.get(sym, (name, None, None, 0))
                    px = close_p or 0.0
                    stock_insts_map[sym] = StockInstRow(
                        symbol=sym,
                        name=name,
                        market="TPEX",
                        close_price=close_p,
                        pct_change=pct,
                        turnover_ntd=turnover,
                        foreign_net_shares=foreign_sh,
                        trust_net_shares=trust_sh,
                        dealer_net_shares=dealer_sh,
                        total_net_shares=total_sh,
                        foreign_net_ntd=int(round(foreign_sh * px)),
                        trust_net_ntd=int(round(trust_sh * px)),
                        dealer_net_ntd=int(round(dealer_sh * px)),
                        total_net_ntd=int(round(total_sh * px)),
                    )

            for sym, (name, close_p, pct, turnover) in tpex_price_map.items():
                if sym not in stock_insts_map:
                    stock_insts_map[sym] = StockInstRow(
                        symbol=sym, name=name, market="TPEX", close_price=close_p, pct_change=pct,
                        turnover_ntd=turnover, foreign_net_shares=0, trust_net_shares=0,
                        dealer_net_shares=0, total_net_shares=0, foreign_net_ntd=0,
                        trust_net_ntd=0, dealer_net_ntd=0, total_net_ntd=0,
                    )
        except Exception as exc:
            print(f"      [WARN] TPEX fetch failed for {iso}: {exc}")

        return TwMarketDaySnapshot(
            trade_date=iso,
            taiex_close=taiex_close,
            taiex_change=taiex_change,
            taiex_pct=taiex_pct,
            total_turnover_ntd=leaf_total_turnover,
            electronic_share_pct=electronic_share_pct,
            foreign_net_ntd=foreign_net,
            trust_net_ntd=trust_net,
            dealer_prop_net_ntd=dealer_prop,
            dealer_hedge_net_ntd=dealer_hedge,
            total_inst_net_ntd=total_inst,
            margin_balance_k_ntd=margin_bal_k,
            margin_change_k_ntd=margin_chg_k,
            short_balance_lots=short_bal_lots,
            short_change_lots=short_chg_lots,
            sectors=sectors,
            stock_insts=list(stock_insts_map.values()),
        )

    def iter_recent_weekdays(self, end_day: date, max_lookback_days: int = 30) -> list[date]:
        days: list[date] = []
        cur = end_day
        for _ in range(max_lookback_days):
            if cur.weekday() < 5:
                days.append(cur)
            cur -= timedelta(days=1)
        return days
