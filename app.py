"""Mess Food Waste Reduction & Smart Cooking Planner — Bennett University."""

from __future__ import annotations

import csv
import io
import sqlite3
from datetime import date
from pathlib import Path
from typing import Any

from flask import Flask, Response, g, jsonify, redirect, render_template, request, url_for

from analytics import (
    MEAL_SLOTS,
    format_indian,
    generate_text_report,
    get_cooking_plan,
    get_dashboard_summary,
    get_opt_out_summary,
)
from db import get_connection, get_db_path, init_db


def _parse_int(val: Any, default: int | None = None) -> int | None:
    if val is None or val == "" or val == "all":
        return default
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def create_app(db_path: Path | None = None, seed: bool = True) -> Flask:
    app = Flask(__name__)
    app.config["DB_PATH"] = Path(db_path) if db_path else get_db_path()
    app.jinja_env.filters["indian"] = format_indian
    init_db(app.config["DB_PATH"], seed=seed)

    @app.before_request
    def open_db() -> None:
        g.db = get_connection(app.config["DB_PATH"])

    @app.teardown_request
    def close_db(_exc: BaseException | None) -> None:
        conn = g.pop("db", None)
        if conn is not None:
            conn.close()

    def get_refs() -> dict[str, Any]:
        halls = [dict(r) for r in g.db.execute("SELECT * FROM mess_halls ORDER BY id").fetchall()]
        items = [dict(r) for r in g.db.execute("SELECT * FROM menu_items ORDER BY meal_slot, name").fetchall()]
        return {
            "mess_halls": halls,
            "menu_items": items,
            "meal_slots": list(MEAL_SLOTS),
            "today": date.today().isoformat(),
        }

    # --- Pages ---

    @app.route("/")
    def dashboard_page() -> str:
        days = _parse_int(request.args.get("days"), default=28) or 28
        hall_id = _parse_int(request.args.get("mess_hall_id"), default=None)
        slot = request.args.get("meal_slot") or "All"

        summary = get_dashboard_summary(g.db, days=days, mess_hall_id=hall_id, meal_slot=slot)
        refs = get_refs()
        return render_template(
            "dashboard.html",
            active_page="dashboard",
            summary=summary,
            selected_days=days,
            selected_hall=hall_id,
            selected_slot=slot,
            **refs,
        )

    @app.route("/log", methods=["GET", "POST"])
    def log_page() -> Any:
        error = None
        if request.method == "POST":
            try:
                log_date = (request.form.get("log_date") or "").strip()
                hall_id = _parse_int(request.form.get("mess_hall_id"))
                slot = (request.form.get("meal_slot") or "").strip()
                item_id = _parse_int(request.form.get("menu_item_id"))
                cooked_kg = float(request.form.get("cooked_kg") or 0)
                eaten_kg = float(request.form.get("eaten_kg") or 0)
                cost_input = request.form.get("cost_per_kg")
                reason = (request.form.get("reason") or "Normal Leftover").strip()
                notes = (request.form.get("notes") or "").strip()

                if not log_date or not hall_id or slot not in MEAL_SLOTS or not item_id:
                    raise ValueError("Please fill all required fields.")
                if cooked_kg <= 0 or eaten_kg < 0 or eaten_kg > cooked_kg:
                    raise ValueError("Quantity eaten must be between 0 and quantity cooked (kg).")

                wasted_kg = round(cooked_kg - eaten_kg, 1)
                item = g.db.execute("SELECT cost_per_kg FROM menu_items WHERE id = ?", (item_id,)).fetchone()
                cost_per_kg = float(cost_input) if cost_input else (item["cost_per_kg"] if item else 95.0)
                if cost_per_kg <= 0:
                    raise ValueError("Cost per kg must be greater than 0.")

                g.db.execute(
                    """
                    INSERT INTO waste_logs (log_date, mess_hall_id, meal_slot, menu_item_id, cooked_kg, eaten_kg, wasted_kg, cost_per_kg, reason, notes)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (log_date, hall_id, slot, item_id, round(cooked_kg, 1), round(eaten_kg, 1), wasted_kg, round(cost_per_kg, 1), reason, notes),
                )
                g.db.commit()
                return redirect(url_for("dashboard_page"))
            except ValueError as err:
                error = str(err)

        refs = get_refs()
        return render_template("log.html", active_page="log", error=error, **refs)

    @app.route("/log/delete/<int:log_id>", methods=["POST"])
    def delete_log_page(log_id: int) -> Any:
        g.db.execute("DELETE FROM waste_logs WHERE id = ?", (log_id,))
        g.db.commit()
        return redirect(url_for("dashboard_page"))

    @app.route("/plan")
    def plan_page() -> str:
        target_date = request.args.get("date") or date.today().isoformat()
        try:
            date.fromisoformat(target_date)
        except ValueError:
            target_date = date.today().isoformat()

        plan = get_cooking_plan(g.db, target_date)
        summary = get_dashboard_summary(g.db, days=28)
        return render_template(
            "plan.html",
            active_page="plan",
            plan=plan,
            savings=summary["savings"],
        )

    @app.route("/opt-out", methods=["GET", "POST"])
    def opt_out_page() -> Any:
        error = None
        target_date = request.args.get("date") or date.today().isoformat()

        if request.method == "POST":
            roll = (request.form.get("student_roll") or "").strip().upper()
            name = (request.form.get("student_name") or "").strip()
            hall_id = _parse_int(request.form.get("mess_hall_id"))
            opt_date = (request.form.get("opt_out_date") or "").strip()
            slot = (request.form.get("meal_slot") or "").strip()
            reason = (request.form.get("reason") or "Going Home").strip()

            if not roll or not name or not hall_id or not opt_date or slot not in MEAL_SLOTS:
                error = "Please fill in Roll No, Name, Mess Hall, Date, and Meal."
            else:
                try:
                    g.db.execute(
                        """
                        INSERT INTO meal_opt_outs (student_roll, student_name, mess_hall_id, opt_out_date, meal_slot, reason)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (roll, name, hall_id, opt_date, slot, reason),
                    )
                    g.db.commit()
                    return redirect(url_for("opt_out_page", date=opt_date))
                except sqlite3.IntegrityError:
                    error = f"{roll} already opted out for {slot} on {opt_date}."

        opt_outs = [
            dict(r)
            for r in g.db.execute(
                """
                SELECT o.*, mh.code AS mess_hall_code
                FROM meal_opt_outs o
                JOIN mess_halls mh ON mh.id = o.mess_hall_id
                ORDER BY o.opt_out_date DESC, o.id DESC
                LIMIT 30
                """
            ).fetchall()
        ]
        summary = get_opt_out_summary(g.db, target_date)
        refs = get_refs()
        return render_template(
            "opt_out.html",
            active_page="opt_out",
            error=error,
            target_date=target_date,
            opt_outs=opt_outs,
            summary=summary,
            **refs,
        )

    @app.route("/opt-out/delete/<int:opt_id>", methods=["POST"])
    def delete_opt_out_page(opt_id: int) -> Any:
        g.db.execute("DELETE FROM meal_opt_outs WHERE id = ?", (opt_id,))
        g.db.commit()
        return redirect(url_for("opt_out_page"))

    @app.route("/menu", methods=["GET", "POST"])
    def menu_page() -> Any:
        error = None
        if request.method == "POST":
            name = (request.form.get("name") or "").strip()
            slot = (request.form.get("meal_slot") or "").strip()
            try:
                cost = float(request.form.get("cost_per_kg") or 0)
            except ValueError:
                cost = 0
            if not name or slot not in MEAL_SLOTS or cost <= 0:
                error = "Please enter a valid dish name, meal slot, and positive cost/kg."
            else:
                try:
                    g.db.execute(
                        "INSERT INTO menu_items (name, meal_slot, cost_per_kg) VALUES (?, ?, ?)",
                        (name, slot, round(cost, 1)),
                    )
                    g.db.commit()
                    return redirect(url_for("menu_page"))
                except sqlite3.IntegrityError:
                    error = f"'{name}' is already in the menu."

        items = [
            dict(r)
            for r in g.db.execute(
                """
                SELECT
                    mi.*,
                    ROUND(COALESCE(SUM(w.cooked_kg), 0), 1) AS total_cooked,
                    ROUND(COALESCE(SUM(w.wasted_kg), 0), 1) AS total_wasted
                FROM menu_items mi
                LEFT JOIN waste_logs w ON w.menu_item_id = mi.id
                GROUP BY mi.id
                ORDER BY mi.meal_slot, mi.name
                """
            ).fetchall()
        ]
        return render_template("menu.html", active_page="menu", items=items, meal_slots=list(MEAL_SLOTS), error=error)

    # --- JSON & Export endpoints ---

    @app.route("/api/health")
    def api_health() -> Response:
        return jsonify({"status": "ok"})

    @app.route("/api/dashboard")
    def api_dashboard() -> Response:
        days = _parse_int(request.args.get("days"), default=28) or 28
        hall_id = _parse_int(request.args.get("mess_hall_id"))
        slot = request.args.get("meal_slot") or "All"
        return jsonify(get_dashboard_summary(g.db, days=days, mess_hall_id=hall_id, meal_slot=slot))

    @app.route("/api/export/csv")
    def api_export_csv() -> Response:
        rows = g.db.execute(
            """
            SELECT w.log_date, mh.name, w.meal_slot, mi.name, w.cooked_kg, w.eaten_kg, w.wasted_kg,
                   ROUND(w.wasted_kg * w.cost_per_kg, 0), w.reason
            FROM waste_logs w
            JOIN mess_halls mh ON mh.id = w.mess_hall_id
            JOIN menu_items mi ON mi.id = w.menu_item_id
            ORDER BY w.log_date DESC, w.id DESC
            """
        ).fetchall()

        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["Date", "Mess Hall", "Meal", "Dish", "Cooked (kg)", "Eaten (kg)", "Wasted (kg)", "Loss (INR)", "Reason"])
        for r in rows:
            writer.writerow(list(r))

        return Response(
            buf.getvalue(),
            mimetype="text/csv",
            headers={"Content-Disposition": f"attachment; filename=bennett_mess_waste_{date.today().isoformat()}.csv"},
        )

    @app.route("/api/export/txt")
    def api_export_txt() -> Response:
        days = _parse_int(request.args.get("days"), default=28) or 28
        report_text = generate_text_report(g.db, days=days)
        return Response(
            report_text,
            mimetype="text/plain",
            headers={"Content-Disposition": f"attachment; filename=bennett_mess_report_{date.today().isoformat()}.txt"},
        )

    return app


if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=5000, debug=False)
