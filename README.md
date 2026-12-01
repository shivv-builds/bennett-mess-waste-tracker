# Bennett Mess Waste Tracker

A simple Python (Flask + SQLite) web app made for Bennett University mess food wastage tracking and management.

## Features
- **Dashboard (`/`)**: View total food cooked, wasted, waste %, estimated ₹ lost, meal-wise waste bars, top wasted dishes, and recent logs.
- **Add Waste Log (`/log`)**: Simple form to log food cooked vs. wasted for any mess hall and meal.
- **Meal Opt-Out (`/opt-out`)**: Students can mark meals they are skipping so mess staff know how many diners to expect.
- **Mess Menu (`/menu`)**: View all dishes and add new ones.
- **CSV Export (`/api/export/csv`)**: Download all waste logs as a spreadsheet.

## Run
```powershell
python app.py
```
Open `http://127.0.0.1:5000`.

## Test
```powershell
python -m unittest discover -s tests -v
```
