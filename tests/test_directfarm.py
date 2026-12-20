"""Functional, boundary, security and concurrency tests for DirectFarm Exchange.
Test IDs (TC-xx) map one-to-one to Table 6.1 of the project report."""
import threading
from decimal import Decimal

import pytest
from sqlalchemy import inspect

from models import db, User, ProduceListing, Order
from conftest import login


# ------------------------------------------------------------ helpers
def reg(client, **kw):
    data = dict(name="New Farmer", email="new@t.com", password="pw123456",
                role="farmer", phone="9876543210", locality="Dadri")
    data.update(kw)
    return client.post("/register", data=data, follow_redirects=False)


def new_listing(client, **kw):
    data = dict(crop_name="Onion", category="Vegetable", price_per_unit="25",
                unit="kg", quantity_available="80", locality="Dadri")
    data.update(kw)
    return client.post("/listings/new", data=data, follow_redirects=False)


def place(client, listing_id, qty):
    return client.post(f"/listings/{listing_id}", data={"quantity": str(qty)},
                       follow_redirects=False)


def set_status(client, order_id, status):
    return client.post(f"/orders/{order_id}", data={"status": status}, follow_redirects=False)


def stock(listing_id):
    db.session.expire_all()
    return ProduceListing.query.get(listing_id).quantity_available


def order_obj(order_id):
    db.session.expire_all()
    return Order.query.get(order_id)


def make_order(as_user, listing_id, qty=25, buyer="ba@t.com"):
    c = as_user(buyer)
    r = place(c, listing_id, qty)
    assert r.status_code == 302
    db.session.expire_all()
    return Order.query.order_by(Order.id.desc()).first().id


# ------------------------------------------- registration & authentication
def test_TC01_register_farmer_valid(client):
    r = reg(client)
    assert r.status_code == 302 and "/login" in r.location
    u = User.query.filter_by(email="new@t.com").first()
    assert u is not None and u.role == "farmer"
    assert u.password_hash != "pw123456" and u.check_password("pw123456")


def test_TC02_register_duplicate_email(client):
    r = reg(client, email="fa@t.com")
    assert r.status_code == 302 and "/register" in r.location
    assert User.query.filter_by(email="fa@t.com").count() == 1


@pytest.mark.parametrize("field", ["name", "email", "password", "locality"])
def test_TC03_register_missing_required_field(client, field):
    r = reg(client, **{field: ""})
    assert "/register" in r.location
    assert User.query.filter_by(email="new@t.com").first() is None


def test_TC04_register_cannot_self_assign_admin(client):
    r = reg(client, role="admin")
    assert "/register" in r.location
    assert User.query.filter_by(email="new@t.com").first() is None


@pytest.mark.parametrize("email,target", [("fa@t.com", "dashboard"), ("ba@t.com", "dashboard"),
                                          ("admin@t.com", "dashboard")])
def test_TC05_login_valid_all_roles(client, email, target):
    r = login(client, email)
    assert r.status_code == 302 and target in r.location
    assert client.get("/dashboard").status_code == 200


def test_TC06_login_invalid_password(client):
    r = login(client, "fa@t.com", pw="wrong")
    assert r.status_code == 200 and b"Invalid email or password" in r.data
    assert client.get("/dashboard").status_code == 302      # still not logged in


@pytest.mark.parametrize("url", ["/dashboard", "/listings", "/orders", "/listings/new"])
def test_TC07_protected_routes_need_login(client, url):
    r = client.get(url)
    assert r.status_code == 302 and "/login" in r.location


# -------------------------------------------------------------- RBAC
def test_TC08_buyer_cannot_open_farmer_routes(as_user, listing):
    c = as_user("ba@t.com")
    assert c.get("/listings/new").status_code == 403
    assert new_listing(c).status_code == 403
    assert c.get(f"/listings/{listing}/edit").status_code == 403


def test_TC09_farmer_and_admin_cannot_place_orders(as_user, listing):
    for who in ("fa@t.com", "admin@t.com"):
        assert place(as_user(who), listing, 5).status_code == 403
    assert Order.query.count() == 0 and stock(listing) == 120


def test_TC10_farmer_cannot_touch_other_farmers_listing(as_user, listing):
    fb = as_user("fb@t.com")
    assert fb.get(f"/listings/{listing}/edit").status_code == 403
    r = fb.post(f"/listings/{listing}/edit", data=dict(
        crop_name="Hacked", category="Fruit", price_per_unit="1", unit="kg",
        quantity_available="1", locality="X"))
    assert r.status_code == 403
    assert fb.post(f"/listings/{listing}/toggle").status_code == 403
    db.session.expire_all()
    lst = ProduceListing.query.get(listing)
    assert lst.crop_name == "Tomato" and lst.is_active is True


def test_TC11_order_visible_only_to_parties(as_user, listing):
    oid = make_order(as_user, listing)
    assert as_user("ba@t.com").get(f"/orders/{oid}").status_code == 200   # owner buyer
    assert as_user("fa@t.com").get(f"/orders/{oid}").status_code == 200   # owner farmer
    assert as_user("admin@t.com").get(f"/orders/{oid}").status_code == 200
    assert as_user("bb@t.com").get(f"/orders/{oid}").status_code == 403   # other buyer
    assert as_user("fb@t.com").get(f"/orders/{oid}").status_code == 403   # other farmer


def test_TC12_buyer_cannot_confirm_or_fulfil(as_user, listing):
    oid = make_order(as_user, listing)
    c = as_user("ba@t.com")
    for s in ("Confirmed", "Fulfilled"):
        set_status(c, oid, s)
        assert order_obj(oid).status == "Pending"


# --------------------------------------------------- farmer listings
def test_TC13_create_valid_listing(as_user):
    c = as_user("fa@t.com")
    r = new_listing(c, crop_name="Tomato", price_per_unit="28", quantity_available="150",
                    locality="Greater Noida")
    assert r.status_code == 302 and "/dashboard" in r.location
    lst = ProduceListing.query.filter_by(crop_name="Tomato").first()
    assert lst.is_active is True and lst.price_per_unit == Decimal("28.00")


@pytest.mark.parametrize("bad", [
    dict(price_per_unit="-10"), dict(price_per_unit="0"), dict(quantity_available="-5"),
    dict(price_per_unit="abc"), dict(quantity_available="nan"), dict(price_per_unit="inf"),
    dict(category="Furniture"), dict(crop_name="   "),
    dict(price_per_unit="100000000"),
])
def test_TC14_invalid_listing_rejected(as_user, bad):
    c = as_user("fa@t.com")
    r = new_listing(c, **bad)
    assert r.status_code == 302 and "/listings/new" in r.location
    assert ProduceListing.query.count() == 0


def test_TC15_edit_listing_updates_price_and_stock(as_user, listing):
    c = as_user("fa@t.com")
    r = c.post(f"/listings/{listing}/edit", data=dict(
        crop_name="Tomato", category="Vegetable", price_per_unit="30", unit="kg",
        quantity_available="120", locality="Greater Noida"))
    assert r.status_code == 302
    db.session.expire_all()
    lst = ProduceListing.query.get(listing)
    assert lst.price_per_unit == Decimal("30.00") and lst.quantity_available == Decimal("120.00")


def test_TC16_edit_listing_negative_rejected(as_user, listing):
    c = as_user("fa@t.com")
    c.post(f"/listings/{listing}/edit", data=dict(
        crop_name="Tomato", category="Vegetable", price_per_unit="-1", unit="kg",
        quantity_available="5", locality="X"))
    assert ProduceListing.query.get(listing).price_per_unit == Decimal("30.00")


def test_TC17_toggle_hides_listing_from_buyers(as_user, listing):
    f, b = as_user("fa@t.com"), as_user("ba@t.com")
    assert b"Tomato" in b.get("/listings").data
    f.post(f"/listings/{listing}/toggle")
    assert b"Tomato" not in b.get("/listings").data
    f.post(f"/listings/{listing}/toggle")
    assert b"Tomato" in b.get("/listings").data


# ------------------------------------------------------- discovery
@pytest.fixture()
def catalogue(app):
    fa = User.query.filter_by(email="fa@t.com").first()
    rows = [("Tomato", "Vegetable", "Sector 12, Greater Noida"),
            ("Apple", "Fruit", "Greater Noida West"),
            ("Wheat", "Grain", "Dadri"),
            ("Milk", "Dairy", "Sector 12, Greater Noida")]
    for n, c, loc in rows:
        db.session.add(ProduceListing(farmer_id=fa.id, crop_name=n, category=c,
                                      price_per_unit=10, unit="kg", quantity_available=50,
                                      locality=loc))
    db.session.commit()


def test_TC18_filter_locality_and_category_case_insensitive(as_user, catalogue):
    b = as_user("ba@t.com")
    html = b.get("/listings?locality=greater%20noida&category=Vegetable").data
    assert b"Tomato" in html and b"Apple" not in html and b"Wheat" not in html and b"Milk" not in html
    assert b"Tomato" in b.get("/listings?locality=GREATER NOIDA").data
    assert b"Wheat" in b.get("/listings?locality=dadri").data


def test_TC19_blank_filters_show_all_active(as_user, catalogue):
    html = as_user("ba@t.com").get("/listings?locality=&category=").data
    for n in (b"Tomato", b"Apple", b"Wheat", b"Milk"):
        assert n in html


def test_TC20_filter_no_match(as_user, catalogue):
    html = as_user("ba@t.com").get("/listings?locality=Mars").data
    assert b"No listings match your filters" in html


# ----------------------------------------------------------- ordering
def test_TC21_valid_order_total_and_stock(as_user, listing):
    oid = make_order(as_user, listing, 25)
    o = order_obj(oid)
    assert o.status == "Pending" and o.total_price == Decimal("750.00")
    assert o.quantity_ordered == Decimal("25.00")
    assert stock(listing) == Decimal("95.00")


def test_TC22_order_exceeding_stock_rejected(as_user, listing):
    make_order(as_user, listing, 25)                       # stock now 95
    r = place(as_user("bb@t.com"), listing, 200)
    assert r.status_code == 302 and f"/listings/{listing}" in r.location
    assert Order.query.count() == 1 and stock(listing) == Decimal("95.00")


def test_TC23_order_exact_remaining_stock_sells_out(as_user, listing):
    oid = make_order(as_user, listing, 120)
    assert order_obj(oid).total_price == Decimal("3600.00")
    db.session.expire_all()
    lst = ProduceListing.query.get(listing)
    assert lst.quantity_available == 0 and lst.is_active is False


@pytest.mark.parametrize("qty", ["0", "-3", "abc", "nan", "inf", ""])
def test_TC24_invalid_quantity_rejected(as_user, listing, qty):
    r = place(as_user("ba@t.com"), listing, qty)
    assert r.status_code == 302 and f"/listings/{listing}" in r.location
    assert Order.query.count() == 0 and stock(listing) == Decimal("120.00")


def test_TC25_cannot_order_inactive_listing(as_user, listing):
    as_user("fa@t.com").post(f"/listings/{listing}/toggle")
    r = place(as_user("ba@t.com"), listing, 5)
    assert r.status_code in (302, 404)
    assert Order.query.count() == 0 and stock(listing) == Decimal("120.00")


def test_TC26_order_total_rejected_if_overflows_column(as_user, app):
    fa = User.query.filter_by(email="fa@t.com").first()
    lst = ProduceListing(farmer_id=fa.id, crop_name="Saffron", category="Other",
                         price_per_unit=Decimal("99999999.00"), unit="kg",
                         quantity_available=Decimal("50"), locality="X")
    db.session.add(lst)
    db.session.commit()
    r = place(as_user("ba@t.com"), lst.id, 5)               # total 499,999,995 > DECIMAL(10,2)
    assert r.status_code == 302
    assert Order.query.count() == 0 and stock(lst.id) == Decimal("50.00")


# ------------------------------------------------- order lifecycle
def test_TC27_farmer_pending_confirmed_fulfilled(as_user, listing):
    oid = make_order(as_user, listing)
    f = as_user("fa@t.com")
    set_status(f, oid, "Confirmed")
    assert order_obj(oid).status == "Confirmed"
    set_status(f, oid, "Fulfilled")
    assert order_obj(oid).status == "Fulfilled"
    html = as_user("ba@t.com").get(f"/orders/{oid}").data      # visible to buyer
    assert b"Fulfilled" in html
    assert order_obj(oid).updated_at is not None


@pytest.mark.parametrize("path", [["Fulfilled"],                      # skip Confirmed
                                  ["Confirmed", "Pending"],           # go backwards
                                  ["Confirmed", "Fulfilled", "Cancelled"],   # cancel after fulfil
                                  ["Confirmed", "Fulfilled", "Pending"]])
def test_TC28_invalid_transitions_blocked(as_user, listing, path):
    oid = make_order(as_user, listing)
    f = as_user("fa@t.com")
    expected = "Pending"
    for s in path:
        set_status(f, oid, s)
        now = order_obj(oid).status
        if s in ("Confirmed",) and expected == "Pending":
            expected = "Confirmed"
        elif s == "Fulfilled" and expected == "Confirmed":
            expected = "Fulfilled"
        assert now == expected, f"{s} must not be accepted from {expected}"
    assert stock(listing) == Decimal("95.00")


def test_TC29_farmer_cancel_restores_stock(as_user, listing):
    oid = make_order(as_user, listing, 25)
    assert stock(listing) == Decimal("95.00")
    set_status(as_user("fa@t.com"), oid, "Cancelled")
    assert order_obj(oid).status == "Cancelled" and stock(listing) == Decimal("120.00")


def test_TC30_buyer_can_cancel_own_pending_only(as_user, listing):
    oid = make_order(as_user, listing, 25)
    b = as_user("ba@t.com")
    set_status(b, oid, "Cancelled")
    assert order_obj(oid).status == "Cancelled" and stock(listing) == Decimal("120.00")
    # a confirmed order can no longer be cancelled by the buyer
    oid2 = make_order(as_user, listing, 10)
    set_status(as_user("fa@t.com"), oid2, "Confirmed")
    set_status(b, oid2, "Cancelled")
    assert order_obj(oid2).status == "Confirmed" and stock(listing) == Decimal("110.00")
    # another buyer cannot cancel it either
    assert set_status(as_user("bb@t.com"), oid2, "Cancelled").status_code == 403


def test_TC31_cancelled_order_is_final_no_double_restore(as_user, listing):
    oid = make_order(as_user, listing, 25)
    f = as_user("fa@t.com")
    set_status(f, oid, "Cancelled")
    set_status(f, oid, "Cancelled")
    set_status(f, oid, "Confirmed")
    assert order_obj(oid).status == "Cancelled" and stock(listing) == Decimal("120.00")


def test_TC32_cancel_reactivates_sold_out_listing(as_user, listing):
    oid = make_order(as_user, listing, 120)                   # sells out -> inactive
    set_status(as_user("fa@t.com"), oid, "Cancelled")
    db.session.expire_all()
    lst = ProduceListing.query.get(listing)
    assert lst.quantity_available == Decimal("120.00") and lst.is_active is True


def test_TC33_invalid_status_value_rejected(as_user, listing):
    oid = make_order(as_user, listing)
    set_status(as_user("fa@t.com"), oid, "Shipped")
    assert order_obj(oid).status == "Pending"


def test_TC34_admin_can_manage_status(as_user, listing):
    oid = make_order(as_user, listing)
    set_status(as_user("admin@t.com"), oid, "Confirmed")
    assert order_obj(oid).status == "Confirmed"


# ------------------------------------------------------ admin dashboard
def test_TC35_admin_dashboard_matches_database(as_user, listing):
    o1 = make_order(as_user, listing, 25)                     # 750
    o2 = make_order(as_user, listing, 10)                     # 300
    o3 = make_order(as_user, listing, 5)                      # 150
    f = as_user("fa@t.com")
    set_status(f, o1, "Confirmed")
    set_status(f, o2, "Confirmed")
    set_status(f, o2, "Fulfilled")
    set_status(f, o3, "Cancelled")
    html = as_user("admin@t.com").get("/dashboard").data.decode()
    assert "₹1050.0" in html                                   # confirmed + fulfilled revenue
    assert Order.query.count() == 3
    import re
    nums = re.findall(r'stat-number">([^<]+)<', html)
    assert nums[0] == "1" and nums[1] == "3" and nums[3] == "0"   # listings, orders, pending
    assert as_user("ba@t.com").get("/dashboard").data.decode().count("Admin Dashboard") == 0


# ------------------------------------------------------------ security
def test_TC36_xss_payload_is_escaped(as_user):
    c = as_user("fa@t.com")
    new_listing(c, crop_name="<script>alert(1)</script>")
    html = as_user("ba@t.com").get("/listings").data
    assert b"<script>alert(1)</script>" not in html and b"&lt;script&gt;" in html


def test_TC37_sql_injection_in_filter_is_harmless(as_user, listing):
    b = as_user("ba@t.com")
    for payload in ["' OR '1'='1", "'; DROP TABLE user; --", "%' OR 1=1 --"]:
        r = b.get("/listings", query_string={"locality": payload})
        assert r.status_code == 200 and b"Tomato" not in r.data
    assert User.query.count() == 5


def test_TC38_unknown_ids_return_404(as_user):
    b = as_user("ba@t.com")
    assert b.get("/listings/99999").status_code == 404
    assert b.get("/orders/99999").status_code == 404


# ------------------------------------------------------- concurrency
def test_TC39_concurrent_orders_cannot_oversell(app, listing):
    """Two buyers race for the last 100 kg (2 x 100 > 120 available)."""
    results, barrier = [], threading.Barrier(2)

    def worker(email):
        with app.app_context():
            c = app.test_client()
            login(c, email)
            barrier.wait()
            results.append(place(c, listing, 100).status_code)
            db.session.remove()

    wins = 0
    for _ in range(10):                                         # repeat to expose races
        with app.app_context():
            lst = ProduceListing.query.get(listing)
            lst.quantity_available, lst.is_active = 120, True
            Order.query.delete()
            db.session.commit()
        results.clear()
        t = [threading.Thread(target=worker, args=(e,)) for e in ("ba@t.com", "bb@t.com")]
        [x.start() for x in t]
        [x.join() for x in t]
        with app.app_context():
            n = Order.query.count()
            left = ProduceListing.query.get(listing).quantity_available
        assert n == 1, f"{n} orders accepted for 120 kg stock"
        assert left == Decimal("20.00"), f"stock is {left}"
        wins += 1
    assert wins == 10


# ------------------------------------------ schema.sql vs ORM models
def test_TC40_schema_sql_matches_orm(app):
    """The hand-written schema.sql must create exactly the tables/columns the ORM expects."""
    import os
    import re
    from sqlalchemy import create_engine, text
    base = os.path.join(os.path.dirname(__file__), "..", "schema.sql")
    sql = open(base, encoding="utf-8").read().replace("farmer_market_db", "fm_schema_check")
    uri = app.config["SQLALCHEMY_DATABASE_URI"].rsplit("/", 1)[0] + "/fm_schema_check"
    eng = create_engine(uri)
    with eng.begin() as cx:
        for t in ("produce_order", "produce_listing", "user", "order"):
            cx.execute(text(f"DROP TABLE IF EXISTS `{t}`"))
        for stmt in [s.strip() for s in re.split(r";\s*\n", re.sub(r"--.*", "", sql)) if s.strip()]:
            if stmt.upper().startswith(("CREATE DATABASE", "USE ")):
                continue
            cx.execute(text(stmt))
    insp = inspect(eng)
    sql_tables = set(insp.get_table_names())
    orm_tables = set(db.metadata.tables.keys())
    assert sql_tables == orm_tables, f"schema.sql {sql_tables} != ORM {orm_tables}"
    for t in orm_tables:
        assert {c["name"] for c in insp.get_columns(t)} == {c.name for c in db.metadata.tables[t].columns}, t
    # and the app works on the schema.sql-created tables
    from sqlalchemy.orm import Session
    with Session(eng) as s:
        s.execute(text("INSERT INTO user (name,email,password_hash,role,locality) "
                       "VALUES ('x','x@x','h','buyer','L')"))
        s.commit()


# ------------------------------------------------- input length limits
def test_TC41_overlong_input_rejected_not_500(client, as_user):
    r = reg(client, name="N" * 101)
    assert r.status_code == 302 and "/register" in r.location
    c = as_user("fa@t.com")
    r = new_listing(c, crop_name="C" * 101)
    assert r.status_code == 302 and "/listings/new" in r.location
    r = new_listing(c, unit="u" * 21)
    assert r.status_code == 302 and "/listings/new" in r.location
    assert ProduceListing.query.count() == 0
