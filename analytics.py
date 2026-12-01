"""Wastage analysis, weekday breakdown, Smart Cooking Plan (x1.10 buffer), and savings check."""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from typing import Any

MEAL_SLOTS = ("Breakfast", "Lunch", "Snacks", "Dinner")
WEEKDAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
SAFETY_BUFFER = 1.10  # 10% safety buffer from project write-up


def format_indian(value: float | int) -> str:
    """Format an integer in Indian numbering style (e.g. 123089 -> 1,23,089)."""
    num = int(round(float(value or 0)))
    sign = "-" if num < 0 else ""
    s = str(abs(num))
    if len(s) <= 3:
        return f"{sign}{s}"
    last3 = s[-3:]
    rest = s[:-3]
    groups = []
    while len(rest) > 2:
        groups.append(rest[-2:])
        rest = rest[:-2]
    if rest:
        groups.append(rest)
    groups.reverse()
    return f"{sign}{','.join(groups)},{last3}"


def _filter_sql(days: int, mess_hall_id: int | None, meal_slot: str | None) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if days > 0:
        clauses.append("w.log_date >= ?")
        params.append((date.today() - timedelta(days=days - 1)).isoformat())
    if mess_hall_id:
        clauses.append("w.mess_hall_id = ?")
        params.append(mess_hall_id)
    if meal_slot and meal_slot != "All":
        clauses.append("w.meal_slot = ?")
        params.append(meal_slot)
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    return where_sql, params


def _build_item_averages(conn: sqlite3.Connection) -> tuple[dict[tuple[int, int], tuple[float, int]], dict[int, float]]:
    """Return {(menu_item_id, py_weekday): (avg_eaten, count)} and {menu_item_id: overall_avg_eaten}."""
    rows = conn.execute(
        "SELECT menu_item_id, log_date, eaten_kg FROM waste_logs"
    ).fetchall()

    by_item_day: dict[tuple[int, int], list[float]] = {}
    by_item_all: dict[int, list[float]] = {}

    for r in rows:
        item_id = r["menu_item_id"]
        py_wd = date.fromisoformat(r["log_date"]).weekday()
        eaten = float(r["eaten_kg"])
        by_item_day.setdefault((item_id, py_wd), []).append(eaten)
        by_item_all.setdefault(item_id, []).append(eaten)

    day_avg = {k: (sum(v) / len(v), len(v)) for k, v in by_item_day.items()}
    all_avg = {k: sum(v) / len(v) for k, v in by_item_all.items()}
    return day_avg, all_avg


def get_dashboard_summary(
    conn: sqlite3.Connection,
    days: int = 28,
    mess_hall_id: int | None = None,
    meal_slot: str | None = None,
) -> dict[str, Any]:
    where_sql, params = _filter_sql(days, mess_hall_id, meal_slot)

    totals = conn.execute(
        f"""
        SELECT
            COALESCE(SUM(w.cooked_kg), 0) AS cooked_kg,
            COALESCE(SUM(w.eaten_kg), 0) AS eaten_kg,
            COALESCE(SUM(w.wasted_kg), 0) AS wasted_kg,
            COALESCE(SUM(w.wasted_kg * w.cost_per_kg), 0) AS money_lost
        FROM waste_logs w
        {where_sql}
        """,
        params,
    ).fetchone()

    cooked_kg = round(totals["cooked_kg"], 1)
    eaten_kg = round(totals["eaten_kg"], 1)
    wasted_kg = round(totals["wasted_kg"], 1)
    waste_pct = round((wasted_kg / cooked_kg * 100), 1) if cooked_kg > 0 else 0.0
    money_lost = round(totals["money_lost"], 0)

    # Meal-wise breakdown
    slot_rows = conn.execute(
        f"""
        SELECT w.meal_slot, ROUND(SUM(w.cooked_kg), 1) AS cooked_kg, ROUND(SUM(w.wasted_kg), 1) AS wasted_kg
        FROM waste_logs w {where_sql}
        GROUP BY w.meal_slot
        """,
        params,
    ).fetchall()
    slot_map = {r["meal_slot"]: dict(r) for r in slot_rows}
    by_slot = []
    for slot in MEAL_SLOTS:
        row = slot_map.get(slot, {"meal_slot": slot, "cooked_kg": 0.0, "wasted_kg": 0.0})
        c = row["cooked_kg"] or 0.0
        w = row["wasted_kg"] or 0.0
        by_slot.append({
            "meal_slot": slot,
            "cooked_kg": c,
            "wasted_kg": w,
            "waste_pct": round((w / c * 100), 1) if c > 0 else 0.0,
        })

    # Weekday breakdown (Mon-Sun)
    raw_logs = conn.execute(
        f"""
        SELECT w.log_date, w.menu_item_id, w.cooked_kg, w.eaten_kg, w.wasted_kg, w.cost_per_kg
        FROM waste_logs w {where_sql}
        """,
        params,
    ).fetchall()

    wd_stats: dict[int, dict[str, float]] = {i: {"cooked": 0.0, "wasted": 0.0} for i in range(7)}
    for r in raw_logs:
        wd = date.fromisoformat(r["log_date"]).weekday()
        wd_stats[wd]["cooked"] += r["cooked_kg"]
        wd_stats[wd]["wasted"] += r["wasted_kg"]

    by_weekday = []
    for i, name in enumerate(WEEKDAY_NAMES):
        c = round(wd_stats[i]["cooked"], 1)
        w = round(wd_stats[i]["wasted"], 1)
        by_weekday.append({
            "weekday": name[:3],
            "full_name": name,
            "is_weekend": i >= 5,
            "cooked_kg": c,
            "wasted_kg": w,
            "waste_pct": round((w / c * 100), 1) if c > 0 else 0.0,
        })

    # Savings Check (comparing actual waste vs. Smart Cooking Plan = avg_eaten * 1.10)
    day_avg, all_avg = _build_item_averages(conn)
    plan_wasted_kg = 0.0
    plan_money_lost = 0.0
    for r in raw_logs:
        wd = date.fromisoformat(r["log_date"]).weekday()
        avg_val, cnt = day_avg.get((r["menu_item_id"], wd), (0.0, 0))
        base_eaten = avg_val if cnt >= 2 else all_avg.get(r["menu_item_id"], r["eaten_kg"])
        recommended_cook = base_eaten * SAFETY_BUFFER
        est_waste = max(0.0, recommended_cook - r["eaten_kg"])
        plan_wasted_kg += est_waste
        plan_money_lost += est_waste * r["cost_per_kg"]

    savings = {
        "actual_waste_kg": wasted_kg,
        "plan_waste_kg": round(plan_wasted_kg, 1),
        "saved_kg": round(max(0.0, wasted_kg - plan_wasted_kg), 1),
        "actual_loss": money_lost,
        "plan_loss": round(plan_money_lost, 0),
        "saved_money": round(max(0.0, money_lost - plan_money_lost), 0),
    }

    # Top wasted dishes
    dish_rows = conn.execute(
        f"""
        SELECT
            mi.name, mi.meal_slot,
            ROUND(SUM(w.cooked_kg), 1) AS cooked_kg,
            ROUND(SUM(w.wasted_kg), 1) AS wasted_kg,
            ROUND(SUM(w.wasted_kg * w.cost_per_kg), 0) AS money_lost
        FROM waste_logs w
        JOIN menu_items mi ON mi.id = w.menu_item_id
        {where_sql}
        GROUP BY mi.id
        ORDER BY (SUM(w.wasted_kg) / NULLIF(SUM(w.cooked_kg), 0)) DESC
        LIMIT 6
        """,
        params,
    ).fetchall()
    top_dishes = []
    for r in dish_rows:
        c = r["cooked_kg"] or 0.0
        w = r["wasted_kg"] or 0.0
        top_dishes.append({
            "name": r["name"],
            "meal_slot": r["meal_slot"],
            "cooked_kg": c,
            "wasted_kg": w,
            "waste_pct": round((w / c * 100), 1) if c > 0 else 0.0,
            "money_lost": r["money_lost"] or 0.0,
        })

    # Daily trend
    trend_rows = conn.execute(
        f"""
        SELECT w.log_date, ROUND(SUM(w.cooked_kg), 1) AS cooked_kg, ROUND(SUM(w.wasted_kg), 1) AS wasted_kg
        FROM waste_logs w {where_sql}
        GROUP BY w.log_date
        ORDER BY w.log_date ASC
        """,
        params,
    ).fetchall()
    daily_trend = [
        {
            "date": r["log_date"],
            "label": r["log_date"][5:],
            "cooked_kg": r["cooked_kg"] or 0.0,
            "wasted_kg": r["wasted_kg"] or 0.0,
        }
        for r in trend_rows
    ]

    # Gobble Ground vs First Floor
    hall_rows = conn.execute(
        f"""
        SELECT
            mh.code, mh.name,
            ROUND(COALESCE(SUM(w.cooked_kg), 0), 1) AS cooked_kg,
            ROUND(COALESCE(SUM(w.wasted_kg), 0), 1) AS wasted_kg,
            ROUND(COALESCE(SUM(w.wasted_kg * w.cost_per_kg), 0), 0) AS money_lost
        FROM mess_halls mh
        LEFT JOIN waste_logs w ON w.mess_hall_id = mh.id
        {where_sql.replace("WHERE", "AND") if where_sql else ""}
        GROUP BY mh.id
        ORDER BY mh.id
        """,
        params,
    ).fetchall()
    by_hall = []
    for r in hall_rows:
        c = r["cooked_kg"] or 0.0
        w = r["wasted_kg"] or 0.0
        by_hall.append({
            "code": r["code"],
            "name": r["name"],
            "cooked_kg": c,
            "wasted_kg": w,
            "waste_pct": round((w / c * 100), 1) if c > 0 else 0.0,
            "money_lost": r["money_lost"] or 0.0,
        })

    # Recent logs
    recent_rows = conn.execute(
        f"""
        SELECT
            w.id, w.log_date, mh.code AS mess_hall_code, mh.name AS mess_hall_name,
            w.meal_slot, mi.name AS dish_name, w.cooked_kg, w.eaten_kg, w.wasted_kg,
            ROUND(CASE WHEN w.cooked_kg > 0 THEN (w.wasted_kg / w.cooked_kg * 100) ELSE 0 END, 1) AS waste_pct,
            ROUND(w.wasted_kg * w.cost_per_kg, 0) AS money_lost,
            w.reason
        FROM waste_logs w
        JOIN mess_halls mh ON mh.id = w.mess_hall_id
        JOIN menu_items mi ON mi.id = w.menu_item_id
        {where_sql}
        ORDER BY w.log_date DESC, w.id DESC
        LIMIT 25
        """,
        params,
    ).fetchall()

    tip = "Keep logging daily meals to unlock weekday-based cooking recommendations."
    if top_dishes:
        worst = top_dishes[0]
        tip = (
            f"'{worst['name']}' has the highest waste ({worst['waste_pct']}%). "
            f"Following the Smart Cooking Plan (Avg Eaten x 1.10) could save ~₹{format_indian(savings['saved_money'])}!"
        )

    return {
        "kpis": {
            "cooked_kg": cooked_kg,
            "eaten_kg": eaten_kg,
            "wasted_kg": wasted_kg,
            "waste_pct": waste_pct,
            "money_lost": money_lost,
        },
        "by_slot": by_slot,
        "by_weekday": by_weekday,
        "by_hall": by_hall,
        "daily_trend": daily_trend,
        "top_dishes": top_dishes,
        "recent_logs": [dict(r) for r in recent_rows],
        "savings": savings,
        "tip": tip,
    }


def get_cooking_plan(conn: sqlite3.Connection, target_date: str) -> dict[str, Any]:
    """Recommend cooking quantities for a chosen date: Avg eaten (same item, same weekday) * 1.10."""
    target_obj = date.fromisoformat(target_date)
    py_wd = target_obj.weekday()
    weekday_name = WEEKDAY_NAMES[py_wd]

    day_avg, all_avg = _build_item_averages(conn)
    items = conn.execute("SELECT id, name, meal_slot, cost_per_kg FROM menu_items ORDER BY meal_slot, name").fetchall()

    plan_rows = []
    for it in items:
        item_id = it["id"]
        avg_val, cnt = day_avg.get((item_id, py_wd), (0.0, 0))
        if cnt >= 2:
            avg_eaten = round(avg_val, 1)
            source = f"{weekday_name} avg ({cnt} records)"
        else:
            avg_eaten = round(all_avg.get(item_id, 0.0), 1)
            source = "All-days fallback (< 2 weekday records)"

        recommended_kg = round(avg_eaten * SAFETY_BUFFER, 1)
        plan_rows.append({
            "name": it["name"],
            "meal_slot": it["meal_slot"],
            "avg_eaten_kg": avg_eaten,
            "recommended_cook_kg": recommended_kg,
            "source": source,
        })

    return {
        "target_date": target_date,
        "weekday": weekday_name,
        "is_weekend": py_wd >= 5,
        "rows": plan_rows,
    }


def get_opt_out_summary(conn: sqlite3.Connection, target_date: str) -> list[dict[str, Any]]:
    halls = conn.execute("SELECT id, name, code, registered_students FROM mess_halls ORDER BY id").fetchall()
    counts = conn.execute(
        """
        SELECT mess_hall_id, meal_slot, COUNT(*) AS cnt
        FROM meal_opt_outs
        WHERE opt_out_date = ?
        GROUP BY mess_hall_id, meal_slot
        """,
        (target_date,),
    ).fetchall()
    count_map = {(r["mess_hall_id"], r["meal_slot"]): r["cnt"] for r in counts}

    rows = []
    for h in halls:
        for slot in MEAL_SLOTS:
            opt_cnt = count_map.get((h["id"], slot), 0)
            rows.append({
                "mess_hall_code": h["code"],
                "mess_hall_name": h["name"],
                "meal_slot": slot,
                "registered": h["registered_students"],
                "opt_outs": opt_cnt,
                "expected_diners": max(0, h["registered_students"] - opt_cnt),
            })
    return rows


def generate_text_report(conn: sqlite3.Connection, days: int = 28) -> str:
    """Create a plain-text summary report matching the project write-up."""
    data = get_dashboard_summary(conn, days=days)
    k = data["kpis"]
    s = data["savings"]
    lines = [
        "==============================================================",
        "  BENNETT UNIVERSITY - MESS FOOD WASTE & SMART COOKING REPORT",
        "  Project by Shivansh and Dhani",
        "==============================================================",
        f"Report Window : Last {days} days (as of {date.today().isoformat()})",
        f"Total Cooked  : {k['cooked_kg']} kg",
        f"Total Eaten   : {k['eaten_kg']} kg",
        f"Total Wasted  : {k['wasted_kg']} kg ({k['waste_pct']}%)",
        f"Est. Cost Lost: Rs {format_indian(k['money_lost'])}",
        "",
        "--- SMART COOKING PLAN SAVINGS ESTIMATE (Avg Eaten x 1.10) ---",
        f"Actual Waste       : {s['actual_waste_kg']} kg (Rs {format_indian(s['actual_loss'])})",
        f"With Cooking Plan  : {s['plan_waste_kg']} kg (Rs {format_indian(s['plan_loss'])})",
        f"Estimated Savings  : {s['saved_kg']} kg (Rs {format_indian(s['saved_money'])})",
        "",
        "--- WEEKDAY BREAKDOWN ---",
    ]
    for w in data["by_weekday"]:
        tag = " [WEEKEND]" if w["is_weekend"] else ""
        lines.append(f"{w['full_name']:<10}: {w['wasted_kg']:>6} kg wasted / {w['cooked_kg']:>6} kg cooked ({w['waste_pct']}%){tag}")

    lines.append("")
    lines.append("--- TOP WASTED DISHES ---")
    for d in data["top_dishes"]:
        lines.append(f"{d['name']:<28}: {d['wasted_kg']:>6} kg ({d['waste_pct']}%) | Rs {format_indian(d['money_lost'])}")

    return "\n".join(lines) + "\n"
