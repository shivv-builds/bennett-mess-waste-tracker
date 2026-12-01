"""Automated tests for Mess Food Waste Reduction & Smart Cooking Planner."""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from analytics import format_indian
from app import create_app


class BennettMessPlannerTestCase(unittest.TestCase):
    def test_indian_number_format(self) -> None:
        self.assertEqual(format_indian(123089), "1,23,089")
        self.assertEqual(format_indian(950), "950")
        self.assertEqual(format_indian(10500), "10,500")
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "test_mess.db"
        self.app = create_app(db_path=self.db_path, seed=True)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        self.tmp_dir.cleanup()

    def test_pages_load_ok(self) -> None:
        for route in ("/", "/log", "/plan", "/opt-out", "/menu"):
            resp = self.client.get(route)
            self.assertEqual(resp.status_code, 200, f"Route {route} failed")
            self.assertIn(b"Gobble", resp.data)

    def test_dashboard_and_weekday_api(self) -> None:
        resp = self.client.get("/api/dashboard?days=28")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertGreater(data["kpis"]["cooked_kg"], 0)
        self.assertEqual(len(data["by_weekday"]), 7)
        self.assertGreater(data["savings"]["saved_kg"], 0)

    def test_add_log_with_eaten_validation(self) -> None:
        # Invalid: eaten > cooked
        bad = self.client.post(
            "/log",
            data={
                "log_date": date.today().isoformat(),
                "mess_hall_id": "1",
                "meal_slot": "Lunch",
                "menu_item_id": "4",
                "cooked_kg": "50",
                "eaten_kg": "60",
                "cost_per_kg": "90",
                "reason": "Normal Leftover",
            },
        )
        self.assertEqual(bad.status_code, 200)
        self.assertIn(b"Quantity eaten must be between 0 and quantity cooked", bad.data)

        # Valid submit redirects to dashboard
        ok = self.client.post(
            "/log",
            data={
                "log_date": date.today().isoformat(),
                "mess_hall_id": "1",
                "meal_slot": "Lunch",
                "menu_item_id": "4",
                "cooked_kg": "200",
                "eaten_kg": "175",
                "cost_per_kg": "90",
                "reason": "Normal Leftover",
            },
            follow_redirects=True,
        )
        self.assertEqual(ok.status_code, 200)

    def test_exports_csv_and_txt(self) -> None:
        csv_resp = self.client.get("/api/export/csv")
        self.assertEqual(csv_resp.status_code, 200)
        self.assertIn(b"Date,Mess Hall,Meal,Dish,Cooked (kg),Eaten (kg),Wasted (kg)", csv_resp.data)

        txt_resp = self.client.get("/api/export/txt?days=28")
        self.assertEqual(txt_resp.status_code, 200)
        self.assertIn(b"SMART COOKING PLAN SAVINGS ESTIMATE", txt_resp.data)


if __name__ == "__main__":
    unittest.main()
