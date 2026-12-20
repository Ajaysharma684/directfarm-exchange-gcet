from datetime import datetime
from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash

db = SQLAlchemy()

ROLES = ["farmer", "buyer", "admin"]
CATEGORIES = ["Vegetable", "Fruit", "Grain", "Dairy", "Other"]
ORDER_STATUSES = ["Pending", "Confirmed", "Fulfilled", "Cancelled"]


class User(UserMixin, db.Model):
    __tablename__ = "user"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.Enum(*ROLES, name="user_role"), nullable=False, default="buyer")
    phone = db.Column(db.String(20))
    locality = db.Column(db.String(100))  # required for farmer/buyer by the app; admin has none
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    listings = db.relationship("ProduceListing", backref="farmer", lazy=True)
    orders = db.relationship("Order", backref="buyer", lazy=True)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class ProduceListing(db.Model):
    __tablename__ = "produce_listing"
    __table_args__ = (
        db.CheckConstraint("price_per_unit > 0", name="ck_listing_price_positive"),
        db.CheckConstraint("quantity_available >= 0", name="ck_listing_qty_non_negative"),
    )

    id = db.Column(db.Integer, primary_key=True)
    farmer_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    crop_name = db.Column(db.String(100), nullable=False)
    category = db.Column(db.Enum(*CATEGORIES, name="produce_category"), nullable=False)
    price_per_unit = db.Column(db.Numeric(10, 2), nullable=False)
    unit = db.Column(db.String(20), nullable=False)  # kg, dozen, litre, etc.
    quantity_available = db.Column(db.Numeric(10, 2), nullable=False)
    locality = db.Column(db.String(100), nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    orders = db.relationship("Order", backref="listing", lazy=True)


class Order(db.Model):
    # "order" is an SQL reserved word, so the table is called produce_order
    # (this is also the name used in schema.sql).
    __tablename__ = "produce_order"
    __table_args__ = (
        db.CheckConstraint("quantity_ordered > 0", name="ck_order_qty_positive"),
    )

    id = db.Column(db.Integer, primary_key=True)
    buyer_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    listing_id = db.Column(db.Integer, db.ForeignKey("produce_listing.id"), nullable=False)
    quantity_ordered = db.Column(db.Numeric(10, 2), nullable=False)
    total_price = db.Column(db.Numeric(10, 2), nullable=False)  # price snapshot at order time
    status = db.Column(db.Enum(*ORDER_STATUSES, name="order_status"), nullable=False, default="Pending")
    order_date = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
