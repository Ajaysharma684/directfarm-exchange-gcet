"""Pytest fixtures for DirectFarm Exchange.

Tests run against a real MySQL 8.0 database (never the production one).
Override the connection with the MYSQL_* environment variables if needed.
"""
import os
import sys

os.environ.setdefault("MYSQL_USER", "fm_test")
os.environ.setdefault("MYSQL_PASSWORD", "fm_test_pw")
os.environ.setdefault("MYSQL_HOST", "localhost")
os.environ.setdefault("MYSQL_DB", "farmer_market_test")
os.environ.setdefault("SECRET_KEY", "test-secret")

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import pytest  # noqa: E402
from app import app as flask_app  # noqa: E402
from models import db, User, ProduceListing, Order  # noqa: E402

flask_app.config.update(TESTING=True)

from flask import g  # noqa: E402
from flask.testing import FlaskClient  # noqa: E402


class IsolatedClient(FlaskClient):
    """The test thread keeps one app context open, so flask.g (and Flask-Login's
    cached user) would leak between clients. Clear it before every request."""

    def open(self, *args, **kwargs):
        g.pop("_login_user", None)
        return super().open(*args, **kwargs)


flask_app.test_client_class = IsolatedClient


def _mk_user(name, email, role, locality="Greater Noida", pw="pass1234"):
    u = User(name=name, email=email, role=role, locality=locality, phone="9999900000")
    u.set_password(pw)
    db.session.add(u)
    return u


@pytest.fixture()
def app():
    with flask_app.app_context():
        db.session.remove()
        db.drop_all()
        db.create_all()
        _mk_user("Admin", "admin@t.com", "admin", locality=None)
        _mk_user("Farmer A", "fa@t.com", "farmer")
        _mk_user("Farmer B", "fb@t.com", "farmer")
        _mk_user("Buyer A", "ba@t.com", "buyer")
        _mk_user("Buyer B", "bb@t.com", "buyer")
        db.session.commit()
        yield flask_app
        db.session.remove()
        db.drop_all()


def login(client, email, pw="pass1234"):
    return client.post("/login", data={"email": email, "password": pw}, follow_redirects=False)


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def as_user(app):
    """Return a factory: as_user('fa@t.com') -> logged-in test client."""
    def _factory(email):
        c = app.test_client()
        r = login(c, email)
        assert r.status_code == 302, "login failed for " + email
        return c
    return _factory


@pytest.fixture()
def listing(app):
    """Farmer A's listing: Tomato, Vegetable, 30/kg, 120 kg, 'Sector 12, Greater Noida'."""
    fa = User.query.filter_by(email="fa@t.com").first()
    lst = ProduceListing(farmer_id=fa.id, crop_name="Tomato", category="Vegetable",
                         price_per_unit=30, unit="kg", quantity_available=120,
                         locality="Sector 12, Greater Noida")
    db.session.add(lst)
    db.session.commit()
    return lst.id
