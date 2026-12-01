"""SQLite database setup and 28 days of Bennett University (Gobble) sample data."""

from __future__ import annotations

import os
import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

DEFAULT_DB_PATH = Path(__file__).resolve().parent / "mess_waste.db"


def get_db_path() -> Path:
    env_path = os.environ.get("MESS_DB_PATH")
    return Path(env_path) if env_path else DEFAULT_DB_PATH


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path or get_db_path())
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS mess_halls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    code TEXT NOT NULL UNIQUE,
    registered_students INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS menu_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    meal_slot TEXT NOT NULL,
    cost_per_kg REAL NOT NULL DEFAULT 95.0
);

CREATE TABLE IF NOT EXISTS waste_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    log_date TEXT NOT NULL,
    mess_hall_id INTEGER NOT NULL,
    meal_slot TEXT NOT NULL,
    menu_item_id INTEGER NOT NULL,
    cooked_kg REAL NOT NULL,
    eaten_kg REAL NOT NULL,
    wasted_kg REAL NOT NULL,
    cost_per_kg REAL NOT NULL,
    reason TEXT NOT NULL,
    notes TEXT DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    FOREIGN KEY (mess_hall_id) REFERENCES mess_halls(id),
    FOREIGN KEY (menu_item_id) REFERENCES menu_items(id)
);

CREATE TABLE IF NOT EXISTS meal_opt_outs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_roll TEXT NOT NULL,
    student_name TEXT NOT NULL,
    mess_hall_id INTEGER NOT NULL,
    opt_out_date TEXT NOT NULL,
    meal_slot TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    UNIQUE(student_roll, opt_out_date, meal_slot),
    FOREIGN KEY (mess_hall_id) REFERENCES mess_halls(id)
);
"""


def init_db(db_path: Path | None = None, seed: bool = True) -> None:
    conn = get_connection(db_path)
    try:
        conn.executescript(SCHEMA_SQL)
        conn.commit()
        if seed and conn.execute("SELECT COUNT(*) FROM mess_halls").fetchone()[0] == 0:
            seed_sample_data(conn)
    finally:
        conn.close()


def seed_sample_data(conn: sqlite3.Connection) -> None:
    """Seed Gobble Ground & First Floor and 28 days of sample data matching the project write-up."""
    halls = [
        ("Gobble - Ground Floor", "GGF", 1800),
        ("Gobble - First Floor", "GFF", 1600),
    ]
    conn.executemany(
        "INSERT INTO mess_halls (name, code, registered_students) VALUES (?, ?, ?)",
        halls,
    )

    items = [
        ("Upma", "Breakfast", 75.0),
        ("Aloo Paratha & Curd", "Breakfast", 90.0),
        ("Idli Sambar", "Breakfast", 85.0),
        ("Kadhi Chawal", "Lunch", 90.0),
        ("Chole Bhature", "Lunch", 110.0),
        ("Rajma Chawal", "Lunch", 95.0),
        ("Samosa & Chai", "Snacks", 105.0),
        ("Veg Maggi & Coffee", "Snacks", 115.0),
        ("Mix Veg Roti", "Dinner", 105.0),
        ("Paneer Butter Masala & Naan", "Dinner", 160.0),
        ("Dal Tadka & Rice", "Dinner", 80.0),
    ]
    conn.executemany(
        "INSERT INTO menu_items (name, meal_slot, cost_per_kg) VALUES (?, ?, ?)",
        items,
    )

    hall_rows = conn.execute("SELECT id, registered_students FROM mess_halls ORDER BY id").fetchall()
    item_rows = conn.execute("SELECT id, name, meal_slot, cost_per_kg FROM menu_items ORDER BY id").fetchall()

    by_slot: dict[str, list[sqlite3.Row]] = {}
    for it in item_rows:
        by_slot.setdefault(it["meal_slot"], []).append(it)

    rng = random.Random(42)
    today = date.today()
    reasons_high = ["Weekend Out-pass", "Low Student Turnout", "Fixed Batch Overcooked", "Taste / Spice Feedback"]
    reasons_low = ["Normal Leftover", "Popular Dish", "Accurate Prep"]

    # Target waste rates aligned with the project write-up
    dish_waste_range = {
        "Upma": (0.29, 0.37),
        "Mix Veg Roti": (0.28, 0.36),
        "Kadhi Chawal": (0.27, 0.35),
        "Chole Bhature": (0.03, 0.07),
        "Paneer Butter Masala & Naan": (0.04, 0.09),
    }

    logs = []
    for offset in range(27, -1, -1):
        d_obj = today - timedelta(days=offset)
        d = d_obj.isoformat()
        is_weekend = d_obj.weekday() >= 5

        for hall in hall_rows:
            for slot in ("Breakfast", "Lunch", "Snacks", "Dinner"):
                item = by_slot[slot][(offset + hall["id"]) % len(by_slot[slot])]
                cooked = round(hall["registered_students"] * rng.uniform(0.14, 0.22), 1)

                low_r, high_r = dish_waste_range.get(item["name"], (0.12, 0.22))
                waste_rate = rng.uniform(low_r, high_r)
                if is_weekend:
                    waste_rate = min(0.45, waste_rate + rng.uniform(0.05, 0.09))

                wasted = round(cooked * waste_rate, 1)
                eaten = round(max(0.0, cooked - wasted), 1)
                reason = rng.choice(reasons_high if waste_rate >= 0.20 else reasons_low)

                logs.append((
                    d,
                    hall["id"],
                    slot,
                    item["id"],
                    cooked,
                    eaten,
                    wasted,
                    item["cost_per_kg"],
                    reason,
                    "Weekend dip" if is_weekend and waste_rate >= 0.22 else "",
                ))

    conn.executemany(
        """
        INSERT INTO waste_logs (
            log_date, mess_hall_id, meal_slot, menu_item_id,
            cooked_kg, eaten_kg, wasted_kg, cost_per_kg, reason, notes
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        logs,
    )

    today_str = today.isoformat()
    tomorrow_str = (today + timedelta(days=1)).isoformat()
    opt_outs = [
        ("E25CSEU0104", "Aarav Sharma", hall_rows[0]["id"], today_str, "Dinner", "Going Home"),
        ("E25CSEU0218", "Ananya Verma", hall_rows[0]["id"], today_str, "Dinner", "Eating Out"),
        ("E25ECEU0045", "Rohan Gupta", hall_rows[1]["id"], today_str, "Lunch", "Skipping Meal"),
        ("E25CSEU0311", "Diya Nair", hall_rows[1]["id"], tomorrow_str, "Lunch", "Going Home"),
    ]
    conn.executemany(
        """
        INSERT INTO meal_opt_outs (student_roll, student_name, mess_hall_id, opt_out_date, meal_slot, reason)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        opt_outs,
    )
    conn.commit()
