"""Deterministic Phase 2 v2 Taiwan Money Flow, Fine-Grained Tide Themes & 7-Day Replay Analytics (0 LLM tokens!)."""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path
from statistics import mean
from typing import Any

from stock_platform.storage.tw_flow_db import TwFlowStore


YI = 100_000_000  # 1 億元 = 10^8 NTD


def _to_yi(ntd: int | float) -> float:
    return round(ntd / YI, 2)


def _k_to_yi(k_ntd: int | float) -> float:
    return round((k_ntd * 1000) / YI, 2)


def _to_lots(shares: int) -> int:
    return int(round(shares / 1000))


def _compute_streak(values_oldest_to_newest: list[int]) -> int:
    if not values_oldest_to_newest or values_oldest_to_newest[-1] == 0:
        return 0
    sign = 1 if values_oldest_to_newest[-1] > 0 else -1
    streak = 0
    for v in reversed(values_oldest_to_newest):
        if (v > 0 and sign > 0) or (v < 0 and sign < 0):
            streak += 1
        else:
            break
    return streak * sign


def _classify_sector_quadrant(delta_pp: float, rel_strength: float) -> tuple[str, str]:
    if delta_pp > 0 and rel_strength >= 0:
        return "inflow_strong", "🔥 資金湧入・相對抗跌/強勢"
    if delta_pp > 0 and rel_strength < 0:
        return "inflow_weak", "🛡️ 資金湧入・爆量換手"
    if delta_pp <= 0 and rel_strength >= 0:
        return "outflow_strong", "🎈 縮量守穩・相對抗跌"
    return "outflow_weak", "❄️ 資金撤出・同步走弱"


def _classify_tide_quadrant(flow_intensity: float, flow_momentum: float) -> tuple[str, str]:
    if flow_intensity > 0 and flow_momentum >= 0:
        return "rising_tide", "🌊 漲潮（買盤加速）"
    if flow_intensity <= 0 and flow_momentum > 0:
        return "turning", "🔄 轉折（賣壓收斂）"
    if flow_intensity > 0 and flow_momentum < 0:
        return "cooling", "⏸️ 降溫（買盤放緩）"
    return "ebbing", "🏖️ 退潮（賣壓加速）"


def load_tw_themes(themes_path: Path | None) -> list[dict[str, Any]]:
    """Minimal zero-dependency YAML parser for config/tw_themes.yaml."""
    if not themes_path or not themes_path.exists():
        return []
    themes: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    for raw in themes_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line == "themes:":
            continue
        if line.startswith("- name:"):
            if cur:
                themes.append(cur)
            name = line.split(":", 1)[1].strip().strip('"').strip("'")
            cur = {"name": name, "group": "", "symbols": []}
        elif cur is not None and line.startswith("group:"):
            cur["group"] = line.split(":", 1)[1].strip().strip('"').strip("'")
        elif cur is not None and line.startswith("symbols:"):
            syms = re.findall(r'"([^"]+)"|\'([^\']+)\'', line)
            cur["symbols"] = [a or b for a, b in syms]
    if cur:
        themes.append(cur)
    return themes


def analyze_tw_money_flow(
    store: TwFlowStore,
    lookback_days: int = 10,
    themes_path: Path | None = None,
) -> dict[str, Any]:
    """Compute complete deterministic TWSE+TPEX money flow, fine-grained Tide themes & Replay frames."""
    days = store.get_recent_market_days(limit=lookback_days)
    if not days:
        raise ValueError("No Taiwan market data in SQLite yet. Run sync first.")

    dates = [d["trade_date"] for d in days]
    latest = days[-1]
    latest_date = latest["trade_date"]
    prev_day = days[-2] if len(days) >= 2 else None

    gooaye_map = store.get_gooaye_mentions_by_symbol()
    theme_defs = load_tw_themes(themes_path)

    # --- 1. Market Headline & Multi-day Trend ---
    market_trend = [
        {
            "trade_date": d["trade_date"],
            "taiex_close": d["taiex_close"],
            "taiex_change": d["taiex_change"],
            "taiex_pct": d["taiex_pct"],
            "total_turnover_yi": _to_yi(d["total_turnover_ntd"]),
            "electronic_share_pct": d["electronic_share_pct"],
            "foreign_net_yi": _to_yi(d["foreign_net_ntd"]),
            "trust_net_yi": _to_yi(d["trust_net_ntd"]),
            "dealer_net_yi": _to_yi(d["dealer_prop_net_ntd"] + d["dealer_hedge_net_ntd"]),
            "total_inst_net_yi": _to_yi(d["total_inst_net_ntd"]),
            "margin_balance_yi": _k_to_yi(d["margin_balance_k_ntd"]),
            "margin_change_yi": _k_to_yi(d["margin_change_k_ntd"]),
            "short_change_lots": d["short_change_lots"],
        }
        for d in days
    ]
    market_by_date = {m["trade_date"]: m for m in market_trend}

    last5 = market_trend[-5:]
    cum5 = {
        "days": len(last5),
        "foreign_net_yi": round(sum(x["foreign_net_yi"] for x in last5), 2),
        "trust_net_yi": round(sum(x["trust_net_yi"] for x in last5), 2),
        "dealer_net_yi": round(sum(x["dealer_net_yi"] for x in last5), 2),
        "total_inst_net_yi": round(sum(x["total_inst_net_yi"] for x in last5), 2),
        "margin_change_yi": round(sum(x["margin_change_yi"] for x in last5), 2),
        "avg_turnover_yi": round(mean(x["total_turnover_yi"] for x in last5), 2),
        "avg_electronic_share_pct": round(mean(x["electronic_share_pct"] for x in last5), 2),
    }

    # --- 2. Official 32 TWSE Sectors ---
    sector_rows = store.get_sectors_for_dates(dates)
    by_sector: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in sector_rows:
        by_sector[r["sector_name"]].append(r)

    leaf_sectors: list[dict[str, Any]] = []
    parent_sectors: list[dict[str, Any]] = []
    taiex_pct = latest["taiex_pct"]

    for sname, hist in by_sector.items():
        hist.sort(key=lambda x: x["trade_date"])
        today_row = next((h for h in hist if h["trade_date"] == latest_date), None)
        if not today_row:
            continue
        prior = [h for h in hist if h["trade_date"] < latest_date]
        prior5 = prior[-5:] if prior else [today_row]
        ma5_share = round(mean(h["turnover_share_pct"] for h in prior5), 2)
        ma5_turnover_ntd = mean(h["turnover_ntd"] for h in prior5) or 1.0
        delta_ma5_pp = round(today_row["turnover_share_pct"] - ma5_share, 2)
        turnover_ratio = round(today_row["turnover_ntd"] / ma5_turnover_ntd, 2)
        pct_chg = today_row["pct_change"] if today_row["pct_change"] is not None else 0.0
        rel_strength = round(pct_chg - taiex_pct, 2)
        quad_code, quad_label = _classify_sector_quadrant(delta_ma5_pp, rel_strength)
        date_to_share = {h["trade_date"]: h["turnover_share_pct"] for h in hist}
        entry = {
            "sector_name": sname.replace("類指數", ""),
            "full_name": sname,
            "is_parent": bool(today_row["is_parent"]),
            "turnover_yi": _to_yi(today_row["turnover_ntd"]),
            "share_pct": today_row["turnover_share_pct"],
            "ma5_share_pct": ma5_share,
            "delta_ma5_pp": delta_ma5_pp,
            "turnover_ratio_ma5": turnover_ratio,
            "pct_change": pct_chg,
            "relative_strength_vs_taiex": rel_strength,
            "quadrant_code": quad_code,
            "quadrant_label": quad_label,
            "share_series": [date_to_share.get(dt, 0.0) for dt in dates],
        }
        if entry["is_parent"]:
            parent_sectors.append(entry)
        else:
            leaf_sectors.append(entry)

    leaf_sectors.sort(key=lambda x: x["share_pct"], reverse=True)
    top_inflow_sectors = sorted(leaf_sectors, key=lambda x: x["delta_ma5_pp"], reverse=True)[:6]
    top_outflow_sectors = sorted(leaf_sectors, key=lambda x: x["delta_ma5_pp"])[:6]
    rotation_matrix_sectors = leaf_sectors[:10]

    # --- 3. Per-Stock Institutional Data (TWSE + TPEX, with NTD amounts!) ---
    inst_rows = store.get_stock_insts_for_dates(dates)
    by_sym_date: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    by_sym_hist: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in inst_rows:
        by_sym_date[r["symbol"]][r["trade_date"]] = r
        by_sym_hist[r["symbol"]].append(r)

    # Precompute per-symbol streaks up to each date
    sym_streaks_by_date: dict[str, dict[str, tuple[int, int]]] = defaultdict(dict)
    for sym, hist in by_sym_hist.items():
        hist.sort(key=lambda x: x["trade_date"])
        f_acc: list[int] = []
        t_acc: list[int] = []
        for h in hist:
            f_acc.append(h["foreign_net_shares"])
            t_acc.append(h["trust_net_shares"])
            sym_streaks_by_date[sym][h["trade_date"]] = (
                _compute_streak(f_acc),
                _compute_streak(t_acc),
            )

    # --- 4. Fine-Grained Tide Themes + Multi-Day Replay Frames ---
    # First compute daily raw metrics per theme across all dates
    theme_daily_raw: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for tdef in theme_defs:
        tname = tdef["name"]
        tgroup = tdef["group"]
        syms = tdef["symbols"]
        for dt in dates:
            f_ntd = t_ntd = d_ntd = tot_ntd = turn_ntd = 0
            pct_list: list[float] = []
            constituents: list[dict[str, Any]] = []
            gooaye_hit_syms = 0

            for sym in syms:
                row = by_sym_date.get(sym, {}).get(dt)
                if not row:
                    continue
                f_ntd += row["foreign_net_ntd"]
                t_ntd += row["trust_net_ntd"]
                d_ntd += row["dealer_net_ntd"]
                tot_ntd += row["total_net_ntd"]
                turn_ntd += row["turnover_ntd"]
                if row["pct_change"] is not None:
                    pct_list.append(row["pct_change"])
                f_st, t_st = sym_streaks_by_date[sym].get(dt, (0, 0))
                g_mentions = gooaye_map.get(sym, [])
                if g_mentions:
                    gooaye_hit_syms += 1
                constituents.append(
                    {
                        "symbol": sym,
                        "name": row["name"],
                        "market": row["market"],
                        "close": row["close_price"],
                        "pct": row["pct_change"],
                        "turnover_yi": _to_yi(row["turnover_ntd"]),
                        "foreign_yi": _to_yi(row["foreign_net_ntd"]),
                        "trust_yi": _to_yi(row["trust_net_ntd"]),
                        "dealer_yi": _to_yi(row["dealer_net_ntd"]),
                        "total_yi": _to_yi(row["total_net_ntd"]),
                        "foreign_streak": f_st,
                        "trust_streak": t_st,
                        "gooaye": [
                            {"ep": g["episode_number"], "stance": g["stance"], "ref": g["section_ref"]}
                            for g in g_mentions[:2]
                        ],
                    }
                )

            constituents.sort(key=lambda x: abs(x["total_yi"]), reverse=True)
            intensity = round((tot_ntd / turn_ntd) * 100.0, 2) if turn_ntd > 0 else 0.0
            # Clamp extreme outliers for chart aesthetics while preserving true NTD values
            intensity_clamped = max(-35.0, min(35.0, intensity))
            avg_pct = round(mean(pct_list), 2) if pct_list else 0.0

            theme_daily_raw[tname].append(
                {
                    "trade_date": dt,
                    "name": tname,
                    "group": tgroup,
                    "foreign_yi": _to_yi(f_ntd),
                    "trust_yi": _to_yi(t_ntd),
                    "dealer_yi": _to_yi(d_ntd),
                    "total_yi": _to_yi(tot_ntd),
                    "turnover_yi": _to_yi(turn_ntd),
                    "avg_pct": avg_pct,
                    "flow_intensity": intensity_clamped,
                    "raw_intensity": intensity,
                    "gooaye_hits": gooaye_hit_syms,
                    "stocks": constituents,
                }
            )

    # Enrich each theme day with flow_momentum (vs prior up-to-3 days avg intensity) & Tide quadrant
    theme_by_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for tname, series in theme_daily_raw.items():
        for i, item in enumerate(series):
            prior_slice = series[max(0, i - 3) : i]
            if prior_slice:
                prev_avg = mean(p["flow_intensity"] for p in prior_slice)
                momentum = round(item["flow_intensity"] - prev_avg, 2)
            else:
                momentum = round(item["flow_intensity"] * 0.5, 2)
            # 3-day cumulative inst NTD
            win3 = series[max(0, i - 2) : i + 1]
            cum3_yi = round(sum(p["total_yi"] for p in win3), 2)
            tcode, tlabel = _classify_tide_quadrant(item["flow_intensity"], momentum)
            enriched = {
                **item,
                "flow_momentum": max(-35.0, min(35.0, momentum)),
                "cum3_yi": cum3_yi,
                "tide_code": tcode,
                "tide_label": tlabel,
            }
            theme_by_date[item["trade_date"]].append(enriched)

    replay_frames: list[dict[str, Any]] = []
    for dt in dates:
        t_list = sorted(theme_by_date.get(dt, []), key=lambda x: x["total_yi"], reverse=True)
        replay_frames.append(
            {
                "trade_date": dt,
                "market": market_by_date[dt],
                "themes": t_list,
            }
        )

    latest_themes = replay_frames[-1]["themes"] if replay_frames else []
    top_rising_themes = sorted(latest_themes, key=lambda x: x["total_yi"], reverse=True)[:6]
    top_ebbing_themes = sorted(latest_themes, key=lambda x: x["total_yi"])[:6]

    # --- 5. Market-wide Institutional Stock Movers (Ranked by NTD 億, TWSE + TPEX!) ---
    today_stocks: list[dict[str, Any]] = []
    for sym, hist in by_sym_hist.items():
        hist.sort(key=lambda x: x["trade_date"])
        cur = next((h for h in hist if h["trade_date"] == latest_date), None)
        if not cur or cur["close_price"] is None:
            continue
        f_st, t_st = sym_streaks_by_date[sym].get(latest_date, (0, 0))
        f_5d_ntd = sum(h["foreign_net_ntd"] for h in hist[-5:])
        t_5d_ntd = sum(h["trust_net_ntd"] for h in hist[-5:])
        today_stocks.append(
            {
                "symbol": sym,
                "name": cur["name"],
                "market": cur["market"],
                "close": cur["close_price"],
                "pct": cur["pct_change"],
                "foreign_yi": _to_yi(cur["foreign_net_ntd"]),
                "trust_yi": _to_yi(cur["trust_net_ntd"]),
                "dealer_yi": _to_yi(cur["dealer_net_ntd"]),
                "total_yi": _to_yi(cur["total_net_ntd"]),
                "foreign_lots": _to_lots(cur["foreign_net_shares"]),
                "trust_lots": _to_lots(cur["trust_net_shares"]),
                "foreign_streak": f_st,
                "trust_streak": t_st,
                "foreign_5d_yi": _to_yi(f_5d_ntd),
                "trust_5d_yi": _to_yi(t_5d_ntd),
                "gooaye": [
                    {"ep": g["episode_number"], "stance": g["stance"]}
                    for g in gooaye_map.get(sym, [])[:2]
                ],
            }
        )

    both_buy = sorted(
        [s for s in today_stocks if s["foreign_yi"] > 0 and s["trust_yi"] > 0],
        key=lambda x: x["foreign_yi"] + x["trust_yi"],
        reverse=True,
    )[:15]
    both_sell = sorted(
        [s for s in today_stocks if s["foreign_yi"] < 0 and s["trust_yi"] < 0],
        key=lambda x: x["foreign_yi"] + x["trust_yi"],
    )[:15]
    trust_buy_foreign_sell = sorted(
        [s for s in today_stocks if s["trust_yi"] >= 0.3 and s["foreign_yi"] <= -0.3],
        key=lambda x: x["trust_yi"],
        reverse=True,
    )[:12]
    foreign_buy_trust_sell = sorted(
        [s for s in today_stocks if s["foreign_yi"] >= 0.5 and s["trust_yi"] <= -0.3],
        key=lambda x: x["foreign_yi"],
        reverse=True,
    )[:12]
    top_foreign_buy = sorted(today_stocks, key=lambda x: x["foreign_yi"], reverse=True)[:15]
    top_trust_buy = sorted(today_stocks, key=lambda x: x["trust_yi"], reverse=True)[:15]

    # --- 6. Deterministic Key Signals ---
    signals: list[str] = []
    latest_m = market_trend[-1]
    if latest_m["margin_change_yi"] <= -50:
        signals.append(
            f"融資大舉清洗：單日融資金額大減 {abs(latest_m['margin_change_yi'])} 億元（餘額 {latest_m['margin_balance_yi']} 億），留意斷頭後籌碼沉澱訊號。"
        )
    elif latest_m["margin_change_yi"] >= 40:
        signals.append(
            f"融資快速升溫：單日融資金額大增 +{latest_m['margin_change_yi']} 億元（餘額 {latest_m['margin_balance_yi']} 億）。"
        )

    if top_rising_themes and top_rising_themes[0]["total_yi"] > 0:
        r0 = top_rising_themes[0]
        signals.append(
            f"細分板塊法人買超第一：【{r0['name']}】三大法人淨買超 {r0['total_yi']:+.2f} 億（外資 {r0['foreign_yi']:+.2f} / 投信 {r0['trust_yi']:+.2f} 億，狀態：{r0['tide_label']}）。"
        )
    if top_ebbing_themes and top_ebbing_themes[0]["total_yi"] < 0:
        e0 = top_ebbing_themes[0]
        signals.append(
            f"細分板塊法人提款第一：【{e0['name']}】三大法人淨賣超 {e0['total_yi']:+.2f} 億（外資 {e0['foreign_yi']:+.2f} / 投信 {e0['trust_yi']:+.2f} 億，狀態：{e0['tide_label']}）。"
        )

    elec_delta = round(latest_m["electronic_share_pct"] - cum5["avg_electronic_share_pct"], 2)
    if abs(elec_delta) >= 2.0:
        direction = "回流電子" if elec_delta > 0 else "流出電子、轉向傳產/金融"
        signals.append(
            f"電子大類資金比重 {latest_m['electronic_share_pct']}%（較 5 日均 {cum5['avg_electronic_share_pct']}% 變動 {elec_delta:+.2f} pp），資金明顯{direction}。"
        )
    if latest_m["foreign_net_yi"] <= -300:
        signals.append(f"外資大舉提款：單日賣超 {latest_m['foreign_net_yi']} 億元（近 5 日累計 {cum5['foreign_net_yi']} 億）。")
    elif latest_m["foreign_net_yi"] >= 200:
        signals.append(f"外資強力回補：單日買超 +{latest_m['foreign_net_yi']} 億元（近 5 日累計 {cum5['foreign_net_yi']:+.2f} 億）。")

    return {
        "latest_date": latest_date,
        "dates": dates,
        "latest_market": latest_m,
        "prev_market": market_trend[-2] if prev_day else None,
        "cum5": cum5,
        "market_trend": market_trend,
        "latest_themes": latest_themes,
        "top_rising_themes": top_rising_themes,
        "top_ebbing_themes": top_ebbing_themes,
        "replay_frames": replay_frames,
        "parent_sectors": parent_sectors,
        "leaf_sectors": leaf_sectors,
        "top_inflow_sectors": top_inflow_sectors,
        "top_outflow_sectors": top_outflow_sectors,
        "rotation_matrix_sectors": rotation_matrix_sectors,
        "institutional": {
            "both_buy": both_buy,
            "both_sell": both_sell,
            "trust_buy_foreign_sell": trust_buy_foreign_sell,
            "foreign_buy_trust_sell": foreign_buy_trust_sell,
            "top_foreign_buy": top_foreign_buy,
            "top_trust_buy": top_trust_buy,
        },
        "signals": signals,
    }
