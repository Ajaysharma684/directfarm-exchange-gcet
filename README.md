# DirectFarm Exchange – Farmer-to-Local Market Direct Exchange Platform

A locality-first, zero-commission Flask + MySQL web application where farmers list produce and local
buyers order it directly. Three roles: **farmer**, **buyer**, **admin**.

## Features
- Farmer: create / edit / activate-deactivate produce listings (price, unit, stock, locality)
- Buyer: browse and filter by locality (case-insensitive, partial match) and category, place direct orders
  (total price calculated automatically, stock validated and reserved)
- Order life-cycle: Pending -> Confirmed -> Fulfilled, or Cancelled (cancel restores stock)
- Admin: KPIs, listings by category, orders by status, all orders
- Role-based access control, hashed passwords, server-side validation, row-level locking against overselling

## Setup
1. Install Python 3.10+ and MySQL 8.0, then create a database: `CREATE DATABASE farmer_market_db;`
2. `python -m venv venv` and activate it
   (Windows: `venv\Scripts\activate`, Linux/macOS: `source venv/bin/activate`)
3. `pip install -r requirements.txt`
4. Set `MYSQL_USER`, `MYSQL_PASSWORD`, `MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_DB` and a strong `SECRET_KEY`
   (environment variables or a `.env` file: copy `.env.example` to `.env` and edit it; never commit `.env`).
   Optional: `ADMIN_EMAIL` / `ADMIN_PASSWORD` set the admin created by `init-db`
5. `flask --app app.py init-db` (creates the tables and demo accounts)
6. `python app.py` and open http://127.0.0.1:5000

Demo accounts: admin@farmmarket.com / admin123, farmer@farmmarket.com / farmer123,
buyer@farmmarket.com / buyer123 (change them before any real deployment).

**Live hosting:** see [DEPLOY.md](DEPLOY.md) (Render + TiDB Cloud, free). GitHub Pages cannot run this Flask app.

`schema.sql` is an optional hand-run copy of the same schema that `init-db` creates.

## Tests
```
pip install -r requirements-dev.txt
# a separate MySQL database and user for the tests, e.g.
#   CREATE DATABASE farmer_market_test;  CREATE DATABASE fm_schema_check;
#   GRANT ALL ON farmer_market_test.* TO 'fm_test'@'localhost';  (same for fm_schema_check)
set MYSQL_USER=fm_test MYSQL_PASSWORD=fm_test_pw MYSQL_DB=farmer_market_test   (use export on Linux/macOS)
pytest tests -v
```
41 test cases (TC-01 .. TC-41, 65 pytest items) cover registration, login, RBAC, listing validation,
filtering, ordering, order life-cycle, admin KPIs, XSS / SQL-injection resistance, concurrent orders and a
schema.sql-vs-ORM consistency check. **The tests drop and re-create all tables of the test database - never
point them at real data.**

## Project structure
```
farmer_market/
|-- app.py              routes, RBAC, validation, order rules
|-- config.py           configuration (reads environment variables)
|-- models.py           SQLAlchemy models: User, ProduceListing, Order (table produce_order)
|-- schema.sql          MySQL DDL (same schema as init-db)
|-- requirements.txt / requirements-dev.txt
|-- static/css/style.css
|-- templates/          12 Jinja2 templates
`-- tests/              conftest.py, test_directfarm.py
```
