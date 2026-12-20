import csv
import io
import logging
import re
import time
import os
import secrets
import smtplib
from email.message import EmailMessage
from werkzeug.security import generate_password_hash, check_password_hash
from collections import defaultdict
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from functools import wraps

from flask import (
    Flask, render_template, redirect, url_for, flash,
    request, abort, jsonify, Response
)
from flask_login import (
    LoginManager, login_user, logout_user, login_required, current_user
)
from sqlalchemy import case, func

from config import Config
from models import db, User, ProduceListing, Order, CATEGORIES, ORDER_STATUSES

app = Flask(__name__)
app.config.from_object(Config)
if os.environ.get("BEHIND_PROXY") == "1":
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
db.init_app(app)

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = "login"
login_manager.login_message = "Please log in to access this page."

audit_logger = logging.getLogger("directfarm_audit")
if not audit_logger.handlers:
    audit_logger.setLevel(logging.INFO)
    handler = logging.FileHandler("directfarm_audit.log", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(message)s"))
    audit_logger.addHandler(handler)


@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))


@app.after_request
def add_security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


TWO_PLACES = Decimal("0.01")
MAX_AMOUNT = Decimal("99999999.99")

SELLER_TRANSITIONS = {
    "Pending": {"Confirmed", "Cancelled"},
    "Confirmed": {"Fulfilled", "Cancelled"},
}
BUYER_TRANSITIONS = {
    "Pending": {"Cancelled"},
}

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}$")
PHONE_RE = re.compile(r"^[0-9]{10}$")

LOGIN_ATTEMPTS = defaultdict(list)
RATE_LIMIT_WINDOW = 60
RATE_LIMIT_MAX = 5


RESET_OTPS = {}
# Showing the OTP on screen lets anyone reset any account's password, so it is
# off unless debugging locally or DEMO_SHOW_OTP=1 is set on a throw-away demo.
SHOW_DEMO_OTP = os.environ.get("DEMO_SHOW_OTP") == "1"
OTP_EXPIRY_SECONDS = 300
OTP_MAX_ATTEMPTS = 5


def send_otp_email(to_email, otp):
    smtp_email = os.environ.get("SMTP_EMAIL")
    smtp_password = os.environ.get("SMTP_PASSWORD")
    if not smtp_email or not smtp_password:
        print(f"[DirectFarm OTP] {to_email} -> {otp}")
        return False

    msg = EmailMessage()
    msg["Subject"] = "DirectFarm Exchange - Password Reset OTP"
    msg["From"] = smtp_email
    msg["To"] = to_email
    msg.set_content(
        f"Your DirectFarm Exchange password reset OTP is: {otp}\n\n"
        f"This code expires in 5 minutes. Do not share it with anyone."
    )
    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
        server.login(smtp_email, smtp_password)
        server.send_message(msg)
    return True


def is_rate_limited(key):
    if app.config.get("TESTING"):
        return False
    now = time.time()
    LOGIN_ATTEMPTS[key] = [t for t in LOGIN_ATTEMPTS[key] if now - t < RATE_LIMIT_WINDOW]
    return len(LOGIN_ATTEMPTS[key]) >= RATE_LIMIT_MAX


def record_failed_login(key):
    if not app.config.get("TESTING"):
        LOGIN_ATTEMPTS[key].append(time.time())


def log_event(action, details=""):
    actor = f"{current_user.email}({current_user.role})" if current_user.is_authenticated else "anonymous"
    audit_logger.info(f"{action} | actor={actor} | ip={request.remote_addr} | {details}")


def role_required(*roles):
    def decorator(fn):
        @wraps(fn)
        @login_required
        def wrapper(*args, **kwargs):
            if current_user.role not in roles:
                log_event("ACCESS_DENIED", f"path={request.path}")
                abort(403)
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def parse_amount(raw):
    try:
        value = Decimal(str(raw).strip())
        if not value.is_finite():
            return None
        return value.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        return None


def read_listing_form(form, fallback_locality=None):
    crop_name = form.get("crop_name", "").strip()
    category = form.get("category", "")
    unit = form.get("unit", "").strip()
    locality = form.get("locality", "").strip() or (fallback_locality or "")

    if not all([crop_name, category, form.get("price_per_unit"), unit,
                form.get("quantity_available"), locality]):
        return None, "Please fill in all fields."
    if category not in CATEGORIES:
        return None, "Invalid category."
    if len(crop_name) > 100 or len(unit) > 20 or len(locality) > 100:
        return None, "Crop name, unit or locality is too long."

    price = parse_amount(form.get("price_per_unit"))
    qty = parse_amount(form.get("quantity_available"))
    if price is None or qty is None:
        return None, "Price and quantity must be numbers."
    if price <= 0 or price > MAX_AMOUNT:
        return None, "Price must be greater than zero (maximum 99,999,999.99)."
    if qty < 0 or qty > MAX_AMOUNT:
        return None, "Quantity must be zero or more (maximum 99,999,999.99)."

    return dict(crop_name=crop_name, category=category, price_per_unit=price, unit=unit,
                quantity_available=qty, locality=locality), None


def next_statuses(order, listing):
    if current_user.role == "admin" or (
            current_user.role == "farmer" and listing.farmer_id == current_user.id):
        table = SELLER_TRANSITIONS
    elif current_user.role == "buyer" and order.buyer_id == current_user.id:
        table = BUYER_TRANSITIONS
    else:
        return []
    return [s for s in ORDER_STATUSES if s in table.get(order.status, set())]


def serialize_listing(item):
    return {
        "id": item.id,
        "crop_name": item.crop_name,
        "category": item.category,
        "price_per_unit": f"{item.price_per_unit:.2f}",
        "unit": item.unit,
        "quantity_available": f"{item.quantity_available:.2f}",
        "locality": item.locality,
        "farmer_name": item.farmer.name if item.farmer else "",
        "is_active": item.is_active,
        "detail_url": url_for("listing_detail", listing_id=item.id),
    }


# ---------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------

@app.route("/")
def index():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))
    return redirect(url_for("login"))


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        role = request.form.get("role")
        phone = request.form.get("phone", "").strip()
        locality = request.form.get("locality", "").strip()

        if not name or not email or not password or not locality or role not in ("farmer", "buyer"):
            flash("Please fill in all required fields.", "danger")
            return redirect(url_for("register"))

        if len(name) > 100 or len(email) > 120 or len(phone) > 20 or len(locality) > 100:
            flash("One of the fields is too long.", "danger")
            return redirect(url_for("register"))

        if email != email.lower():
            flash("Capital letters are not allowed in the email. Use lowercase only.", "danger")
            return redirect(url_for("register"))

        if not EMAIL_RE.fullmatch(email):
            flash("Please enter a valid email address.", "danger")
            return redirect(url_for("register"))

        if not PHONE_RE.fullmatch(phone):
            flash("Phone number must be exactly 10 digits (numbers only).", "danger")
            return redirect(url_for("register"))

        if User.query.filter_by(email=email).first():
            flash("An account with that email already exists.", "danger")
            return redirect(url_for("register"))

        user = User(name=name, email=email, role=role, phone=phone, locality=locality)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()

        log_event("USER_REGISTERED", f"email={email} role={role}")
        flash("Registration successful. Please log in.", "success")
        return redirect(url_for("login"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        rate_key = f"{request.remote_addr}:{email}"

        if is_rate_limited(rate_key):
            log_event("LOGIN_RATE_LIMITED", f"email={email}")
            flash("Too many failed login attempts. Please wait 1 minute and try again.", "danger")
            return render_template("login.html"), 429

        user = User.query.filter_by(email=email).first()

        if user and user.check_password(password):
            LOGIN_ATTEMPTS.pop(rate_key, None)
            login_user(user)
            log_event("LOGIN_SUCCESS", f"email={email}")
            return redirect(url_for("dashboard"))

        record_failed_login(rate_key)
        log_event("LOGIN_FAILED", f"email={email}")
        flash("Invalid email or password.", "danger")

    return render_template("login.html")


@app.route("/logout")
@login_required
def logout():
    log_event("LOGOUT")
    logout_user()
    return redirect(url_for("login"))
@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        user = User.query.filter_by(email=email).first()
        if not user:
            flash("No account found with that email.", "danger")
            return redirect(url_for("forgot_password"))

        otp = f"{secrets.randbelow(900000) + 100000}"
        RESET_OTPS[email] = {
            "otp_hash": generate_password_hash(otp),
            "expires_at": time.time() + OTP_EXPIRY_SECONDS,
            "attempts": 0,
        }

        try:
            sent = send_otp_email(email, otp)
        except Exception:
            sent = False

        log_event("OTP_GENERATED", f"email={email} delivery={'email' if sent else 'demo'}")
        if sent:
            flash("A 6-digit OTP has been sent to your email.", "success")
        elif app.debug or app.config.get("TESTING") or SHOW_DEMO_OTP:
            # Local demo only: without SMTP the OTP is shown on screen.
            flash(f"Your 6-digit OTP is: {otp} (valid for 5 minutes).", "success")
        else:
            RESET_OTPS.pop(email, None)
            flash("Password reset by email is not available right now. Please contact the administrator.", "danger")
            return redirect(url_for("forgot_password"))

        return redirect(url_for("reset_password", email=email))

    return render_template("forgot_password.html")


@app.route("/reset-password", methods=["GET", "POST"])
def reset_password():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))

    email_prefill = request.args.get("email", "").strip().lower()

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        otp = request.form.get("otp", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        if not all([email, otp, password, confirm]):
            flash("Please fill in all fields.", "danger")
            return redirect(url_for("reset_password", email=email))

        if len(password) < 6:
            flash("Password must be at least 6 characters.", "danger")
            return redirect(url_for("reset_password", email=email))

        if password != confirm:
            flash("Passwords do not match.", "danger")
            return redirect(url_for("reset_password", email=email))

        record = RESET_OTPS.get(email)
        if not record:
            flash("No active OTP found. Please request a new OTP.", "danger")
            return redirect(url_for("forgot_password"))

        if time.time() > record["expires_at"]:
            RESET_OTPS.pop(email, None)
            flash("OTP has expired. Please request a new one.", "danger")
            return redirect(url_for("forgot_password"))

        if not check_password_hash(record["otp_hash"], otp):
            record["attempts"] += 1
            remaining = OTP_MAX_ATTEMPTS - record["attempts"]
            if remaining <= 0:
                RESET_OTPS.pop(email, None)
                log_event("OTP_LOCKED", f"email={email}")
                flash("Too many wrong OTP attempts. Please request a new OTP.", "danger")
                return redirect(url_for("forgot_password"))
            flash(f"Invalid OTP. {remaining} attempt(s) left.", "danger")
            return redirect(url_for("reset_password", email=email))

        user = User.query.filter_by(email=email).first()
        if not user:
            flash("Account not found.", "danger")
            return redirect(url_for("forgot_password"))

        user.set_password(password)
        db.session.commit()
        RESET_OTPS.pop(email, None)
        LOGIN_ATTEMPTS.pop(f"{request.remote_addr}:{email}", None)

        log_event("PASSWORD_RESET", f"email={email}")
        flash("Password reset successful. Please log in with your new password.", "success")
        return redirect(url_for("login"))

    record = RESET_OTPS.get(email_prefill)
    remaining_sec = max(0, int(record["expires_at"] - time.time())) if record else 0
    return render_template("reset_password.html", email=email_prefill, remaining_sec=remaining_sec)


# ---------------------------------------------------------------------
# Dashboard (role-based)
# ---------------------------------------------------------------------

@app.route("/dashboard")
@login_required
def dashboard():
    if current_user.role == "farmer":
        listings = (
            ProduceListing.query.filter_by(farmer_id=current_user.id)
            .order_by(ProduceListing.created_at.desc())
            .all()
        )
        listing_ids = [item.id for item in listings]
        incoming_orders = (
            Order.query.filter(Order.listing_id.in_(listing_ids))
            .order_by(Order.order_date.desc())
            .limit(10)
            .all()
            if listing_ids else []
        )
        return render_template("dashboard_farmer.html", listings=listings, incoming_orders=incoming_orders)

    elif current_user.role == "buyer":
        query = ProduceListing.query.filter_by(is_active=True)
        if current_user.locality:
            locality_priority = case(
                (ProduceListing.locality.ilike(f"%{current_user.locality}%"), 0),
                else_=1,
            )
            query = query.order_by(locality_priority, ProduceListing.created_at.desc())
        else:
            query = query.order_by(ProduceListing.created_at.desc())

        recent_listings = query.limit(8).all()
        my_orders = (
            Order.query.filter_by(buyer_id=current_user.id)
            .order_by(Order.order_date.desc())
            .limit(10)
            .all()
        )
        return render_template("dashboard_buyer.html", recent_listings=recent_listings, my_orders=my_orders)

    elif current_user.role == "admin":
        category_counts = dict(
            db.session.query(ProduceListing.category, func.count(ProduceListing.id))
            .group_by(ProduceListing.category).all()
        )
        status_counts = dict(
            db.session.query(Order.status, func.count(Order.id))
            .group_by(Order.status).all()
        )
        total_revenue = (
            db.session.query(func.coalesce(func.sum(Order.total_price), 0))
            .filter(Order.status.in_(("Confirmed", "Fulfilled")))
            .scalar()
        )
        return render_template(
            "dashboard_admin.html",
            total_listings=ProduceListing.query.count(),
            total_orders=Order.query.count(),
            category_counts=category_counts,
            status_counts=status_counts,
            total_revenue=Decimal(total_revenue).quantize(TWO_PLACES),
            categories=CATEGORIES,
            statuses=ORDER_STATUSES,
        )

    abort(403)


# ---------------------------------------------------------------------
# Produce listings
# ---------------------------------------------------------------------

@app.route("/listings/new", methods=["GET", "POST"])
@role_required("farmer")
def new_listing():
    if request.method == "POST":
        values, error = read_listing_form(request.form, fallback_locality=current_user.locality)
        if error:
            flash(error, "danger")
            return redirect(url_for("new_listing"))

        item = ProduceListing(farmer_id=current_user.id, **values)
        db.session.add(item)
        db.session.commit()

        log_event("LISTING_CREATED", f"listing_id={item.id} crop={item.crop_name}")
        flash("Listing published.", "success")
        return redirect(url_for("dashboard"))

    return render_template("new_listing.html", categories=CATEGORIES, default_locality=current_user.locality)


@app.route("/listings/<int:listing_id>/edit", methods=["GET", "POST"])
@role_required("farmer")
def edit_listing(listing_id):
    listing = ProduceListing.query.get_or_404(listing_id)
    if listing.farmer_id != current_user.id:
        abort(403)

    if request.method == "POST":
        values, error = read_listing_form(request.form)
        if error:
            flash(error, "danger")
            return redirect(url_for("edit_listing", listing_id=listing.id))

        for field, value in values.items():
            setattr(listing, field, value)
        db.session.commit()

        log_event("LISTING_UPDATED", f"listing_id={listing.id}")
        flash("Listing updated.", "success")
        return redirect(url_for("dashboard"))

    return render_template("edit_listing.html", listing=listing, categories=CATEGORIES)


@app.route("/listings/<int:listing_id>/toggle", methods=["POST"])
@role_required("farmer")
def toggle_listing(listing_id):
    listing = ProduceListing.query.get_or_404(listing_id)
    if listing.farmer_id != current_user.id:
        abort(403)
    listing.is_active = not listing.is_active
    db.session.commit()
    log_event("LISTING_TOGGLED", f"listing_id={listing.id} is_active={listing.is_active}")
    flash(f"Listing marked as {'active' if listing.is_active else 'inactive'}.", "success")
    return redirect(url_for("dashboard"))


@app.route("/listings")
@login_required
def listing_browse():
    category_filter = request.args.get("category")
    locality_filter = request.args.get("locality", "").strip()

    query = ProduceListing.query.filter_by(is_active=True)

    if category_filter:
        query = query.filter_by(category=category_filter)
    if locality_filter:
        query = query.filter(ProduceListing.locality.ilike(f"%{locality_filter}%"))

    if current_user.role == "buyer" and current_user.locality and not locality_filter:
        locality_priority = case(
            (ProduceListing.locality.ilike(f"%{current_user.locality}%"), 0),
            else_=1,
        )
        listings = query.order_by(locality_priority, ProduceListing.created_at.desc()).all()
    else:
        listings = query.order_by(ProduceListing.created_at.desc()).all()

    return render_template(
        "listing_browse.html",
        listings=listings,
        categories=CATEGORIES,
        category_filter=category_filter,
        locality_filter=locality_filter,
    )


def place_order(listing_id):
    if current_user.role != "buyer":
        abort(403)

    qty = parse_amount(request.form.get("quantity", ""))
    if qty is None or qty <= 0:
        flash("Enter a valid quantity.", "danger")
        return redirect(url_for("listing_detail", listing_id=listing_id))

    listing = (
        ProduceListing.query.filter_by(id=listing_id)
        .with_for_update().populate_existing().first_or_404()
    )

    if not listing.is_active:
        db.session.rollback()
        flash("This listing is no longer available.", "danger")
        return redirect(url_for("listing_browse"))

    if qty > listing.quantity_available:
        db.session.rollback()
        flash("Not enough quantity available.", "danger")
        return redirect(url_for("listing_detail", listing_id=listing.id))

    total_price = (qty * listing.price_per_unit).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
    if total_price > MAX_AMOUNT:
        db.session.rollback()
        flash("Order value is too large.", "danger")
        return redirect(url_for("listing_detail", listing_id=listing.id))

    order = Order(
        buyer_id=current_user.id,
        listing_id=listing.id,
        quantity_ordered=qty,
        total_price=total_price,
        status="Pending",
    )
    listing.quantity_available = listing.quantity_available - qty
    if listing.quantity_available == 0:
        listing.is_active = False

    db.session.add(order)
    db.session.commit()

    log_event("ORDER_PLACED", f"order_id={order.id} listing_id={listing.id} qty={qty} total={total_price}")
    flash("Order placed successfully.", "success")
    return redirect(url_for("order_detail", order_id=order.id))


@app.route("/listings/<int:listing_id>", methods=["GET", "POST"])
@login_required
def listing_detail(listing_id):
    if request.method == "POST":
        return place_order(listing_id)

    listing = ProduceListing.query.get_or_404(listing_id)
    return render_template("listing_detail.html", listing=listing)


# ---------------------------------------------------------------------
# Orders & Printable Receipt
# ---------------------------------------------------------------------

@app.route("/orders")
@login_required
def order_list():
    if current_user.role == "buyer":
        orders = Order.query.filter_by(buyer_id=current_user.id).order_by(Order.order_date.desc()).all()
    elif current_user.role == "farmer":
        listing_ids = [item.id for item in ProduceListing.query.filter_by(farmer_id=current_user.id).all()]
        orders = (
            Order.query.filter(Order.listing_id.in_(listing_ids)).order_by(Order.order_date.desc()).all()
            if listing_ids else []
        )
    else:
        orders = Order.query.order_by(Order.order_date.desc()).all()

    return render_template("order_list.html", orders=orders)


@app.route("/orders/<int:order_id>", methods=["GET", "POST"])
@login_required
def order_detail(order_id):
    query = Order.query.filter_by(id=order_id)
    if request.method == "POST":
        query = query.with_for_update().populate_existing()
    order = query.first_or_404()
    listing = order.listing

    is_owner_buyer = current_user.role == "buyer" and order.buyer_id == current_user.id
    is_owner_farmer = current_user.role == "farmer" and listing.farmer_id == current_user.id
    is_admin = current_user.role == "admin"

    if not (is_owner_buyer or is_owner_farmer or is_admin):
        abort(403)

    allowed = next_statuses(order, listing)

    if request.method == "POST":
        new_status = request.form.get("status")
        if new_status not in ORDER_STATUSES:
            flash("Invalid status.", "danger")
            return redirect(url_for("order_detail", order_id=order.id))
        if new_status not in allowed:
            if is_owner_buyer:
                abort(403)
            flash(f"An order cannot be moved from {order.status} to {new_status}.", "danger")
            return redirect(url_for("order_detail", order_id=order.id))

        if new_status == "Cancelled":
            stock_row = (
                ProduceListing.query.filter_by(id=order.listing_id)
                .with_for_update().populate_existing().first()
            )
            was_sold_out = stock_row.quantity_available <= 0
            stock_row.quantity_available = stock_row.quantity_available + order.quantity_ordered
            if was_sold_out:
                stock_row.is_active = True

        old_status = order.status
        order.status = new_status
        db.session.commit()
        log_event("ORDER_STATUS_CHANGED", f"order_id={order.id} {old_status}->{new_status}")
        flash("Order status updated.", "success")
        return redirect(url_for("order_detail", order_id=order.id))

    return render_template(
        "order_detail.html", order=order, listing=listing, next_statuses=allowed
    )


@app.route("/orders/<int:order_id>/receipt")
@login_required
def order_receipt(order_id):
    order = Order.query.get_or_404(order_id)
    listing = order.listing

    is_owner_buyer = current_user.role == "buyer" and order.buyer_id == current_user.id
    is_owner_farmer = current_user.role == "farmer" and listing.farmer_id == current_user.id
    if not (is_owner_buyer or is_owner_farmer or current_user.role == "admin"):
        abort(403)

    html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Receipt - Order #{order.id} | DirectFarm Exchange</title>
<style>
  body {{ font-family: system-ui, -apple-system, sans-serif; background: #f6f8f5; color: #1f2937; margin: 0; padding: 24px; }}
  .receipt {{ max-width: 620px; margin: 0 auto; background: #fff; border: 1px solid #e5e7eb; border-radius: 10px; padding: 28px; }}
  .header {{ display: flex; justify-content: space-between; align-items: center; border-bottom: 2px solid #2e6b4a; padding-bottom: 12px; margin-bottom: 20px; }}
  .brand {{ color: #2e6b4a; font-size: 20px; font-weight: 700; }}
  .row {{ display: flex; justify-content: space-between; padding: 8px 0; border-bottom: 1px solid #f1f5f9; }}
  .total {{ font-size: 18px; font-weight: 700; color: #2e6b4a; border-bottom: none; padding-top: 14px; }}
  .note {{ margin-top: 16px; font-size: 13px; color: #4b5563; background: #f0f7f2; padding: 10px 12px; border-radius: 6px; }}
  .actions {{ margin-top: 20px; display: flex; gap: 10px; }}
  button, a {{ background: #2e6b4a; color: #fff; border: none; padding: 8px 16px; border-radius: 6px; cursor: pointer; text-decoration: none; font-size: 14px; }}
  a.secondary {{ background: #e5e7eb; color: #1f2937; }}
  @media print {{ .actions {{ display: none; }} body {{ background: #fff; padding: 0; }} .receipt {{ border: none; }} }}
</style>
</head>
<body>
  <div class="receipt">
    <div class="header">
      <div class="brand">DirectFarm Exchange</div>
      <div>Order Receipt #{order.id}</div>
    </div>
    <div class="row"><span>Date</span><strong>{order.order_date.strftime('%d %b %Y, %I:%M %p')}</strong></div>
    <div class="row"><span>Status</span><strong>{order.status}</strong></div>
    <div class="row"><span>Crop</span><strong>{listing.crop_name} ({listing.category})</strong></div>
    <div class="row"><span>Farmer</span><strong>{listing.farmer.name} ({listing.farmer.phone or 'N/A'})</strong></div>
    <div class="row"><span>Buyer</span><strong>{order.buyer.name} ({order.buyer.phone or 'N/A'})</strong></div>
    <div class="row"><span>Pickup Locality</span><strong>{listing.locality}</strong></div>
    <div class="row"><span>Quantity</span><strong>{order.quantity_ordered:.2f} {listing.unit}</strong></div>
    <div class="row"><span>Platform Commission</span><strong>₹0.00 (0%)</strong></div>
    <div class="row total"><span>Total Payable (Direct to Farmer)</span><span>₹{order.total_price:.2f}</span></div>
    <div class="note">Zero-commission direct exchange record generated by DirectFarm Exchange.</div>
    <div class="actions">
      <button onclick="window.print()">Print / Save PDF</button>
      <a class="secondary" href="{url_for('order_detail', order_id=order.id)}">Back to Order</a>
    </div>
  </div>
</body>
</html>"""
    return Response(html, mimetype="text/html")


# ---------------------------------------------------------------------
# REST JSON APIs & CSV Export (Dynamic Functionality)
# ---------------------------------------------------------------------

@app.route("/api/listings")
@login_required
def api_listings():
    category_filter = request.args.get("category", "").strip()
    locality_filter = request.args.get("locality", "").strip()
    search_q = request.args.get("q", "").strip()
    sort_by = request.args.get("sort", "newest")

    query = ProduceListing.query.filter_by(is_active=True)

    if category_filter and category_filter in CATEGORIES:
        query = query.filter_by(category=category_filter)
    if locality_filter:
        query = query.filter(ProduceListing.locality.ilike(f"%{locality_filter}%"))
    if search_q:
        query = query.filter(ProduceListing.crop_name.ilike(f"%{search_q}%"))

    if sort_by == "price_asc":
        query = query.order_by(ProduceListing.price_per_unit.asc())
    elif sort_by == "price_desc":
        query = query.order_by(ProduceListing.price_per_unit.desc())
    elif current_user.role == "buyer" and current_user.locality and not locality_filter:
        locality_priority = case(
            (ProduceListing.locality.ilike(f"%{current_user.locality}%"), 0),
            else_=1,
        )
        query = query.order_by(locality_priority, ProduceListing.created_at.desc())
    else:
        query = query.order_by(ProduceListing.created_at.desc())

    items = query.all()
    return jsonify({
        "count": len(items),
        "listings": [serialize_listing(item) for item in items],
    })


@app.route("/api/price-guide")
@login_required
def api_price_guide():
    category = request.args.get("category", "").strip()
    crop_name = request.args.get("crop_name", "").strip()

    query = db.session.query(
        func.count(ProduceListing.id),
        func.avg(ProduceListing.price_per_unit),
        func.min(ProduceListing.price_per_unit),
        func.max(ProduceListing.price_per_unit),
    ).filter(ProduceListing.is_active.is_(True))

    if category and category in CATEGORIES:
        query = query.filter(ProduceListing.category == category)
    if crop_name:
        query = query.filter(ProduceListing.crop_name.ilike(f"%{crop_name}%"))

    count, avg_p, min_p, max_p = query.first()
    if not count:
        return jsonify({"count": 0, "avg_price": None, "min_price": None, "max_price": None})

    return jsonify({
        "count": int(count),
        "avg_price": f"{Decimal(avg_p).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)}",
        "min_price": f"{Decimal(min_p).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)}",
        "max_price": f"{Decimal(max_p).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)}",
    })


@app.route("/api/analytics/summary")
@role_required("admin")
def api_analytics_summary():
    total_orders = Order.query.count()
    fulfilled = Order.query.filter_by(status="Fulfilled").count()
    confirmed = Order.query.filter_by(status="Confirmed").count()
    cancelled = Order.query.filter_by(status="Cancelled").count()
    pending = Order.query.filter_by(status="Pending").count()

    revenue = (
        db.session.query(func.coalesce(func.sum(Order.total_price), 0))
        .filter(Order.status.in_(("Confirmed", "Fulfilled")))
        .scalar()
    )
    top_localities = (
        db.session.query(ProduceListing.locality, func.count(Order.id).label("orders"))
        .join(Order, Order.listing_id == ProduceListing.id)
        .group_by(ProduceListing.locality)
        .order_by(func.count(Order.id).desc())
        .limit(5)
        .all()
    )
    fulfillment_rate = round((fulfilled / total_orders) * 100, 1) if total_orders else 0.0

    return jsonify({
        "total_listings": ProduceListing.query.count(),
        "active_listings": ProduceListing.query.filter_by(is_active=True).count(),
        "total_orders": total_orders,
        "fulfillment_rate_pct": fulfillment_rate,
        "confirmed_revenue": f"{Decimal(revenue).quantize(TWO_PLACES)}",
        "status_breakdown": {
            "Pending": pending,
            "Confirmed": confirmed,
            "Fulfilled": fulfilled,
            "Cancelled": cancelled,
        },
        "top_localities": [{"locality": loc, "orders": cnt} for loc, cnt in top_localities],
    })


@app.route("/export/orders.csv")
@role_required("farmer", "admin")
def export_orders_csv():
    if current_user.role == "farmer":
        listing_ids = [i.id for i in ProduceListing.query.filter_by(farmer_id=current_user.id).all()]
        orders = (
            Order.query.filter(Order.listing_id.in_(listing_ids)).order_by(Order.order_date.desc()).all()
            if listing_ids else []
        )
    else:
        orders = Order.query.order_by(Order.order_date.desc()).all()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "Order ID", "Date", "Crop", "Category", "Farmer", "Buyer",
        "Locality", "Quantity", "Unit", "Total Price (INR)", "Status"
    ])
    for o in orders:
        writer.writerow([
            o.id,
            o.order_date.strftime("%Y-%m-%d %H:%M"),
            o.listing.crop_name,
            o.listing.category,
            o.listing.farmer.name,
            o.buyer.name,
            o.listing.locality,
            f"{o.quantity_ordered:.2f}",
            o.listing.unit,
            f"{o.total_price:.2f}",
            o.status,
        ])

    log_event("ORDERS_CSV_EXPORTED", f"rows={len(orders)}")
    return Response(
        buf.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=directfarm_orders.csv"},
    )


# ---------------------------------------------------------------------
# CLI: create tables + seed demo accounts
# ---------------------------------------------------------------------
@app.route("/api/admin/orders")
@role_required("admin")
def api_admin_orders():
    orders = Order.query.order_by(Order.order_date.desc()).all()
    data = []
    for o in orders:
        listing = o.listing
        buyer = o.buyer
        farmer = listing.farmer
        data.append({
            "id": o.id,
            "crop_name": listing.crop_name,
            "category": listing.category,
            "quantity": f"{o.quantity_ordered:.2f}",
            "unit": listing.unit,
            "total_price": f"{o.total_price:.2f}",
            "status": o.status,
            "order_date": o.order_date.strftime("%d %b %Y, %I:%M %p"),
            "next_statuses": next_statuses(o, listing),
            "buyer": {
                "name": buyer.name,
                "email": buyer.email,
                "phone": buyer.phone or "N/A",
                "locality": buyer.locality or "N/A",
            },
            "farmer": {
                "name": farmer.name,
                "email": farmer.email,
                "phone": farmer.phone or "N/A",
                "locality": listing.locality,
            },
            "detail_url": url_for("order_detail", order_id=o.id),
            "receipt_url": url_for("order_receipt", order_id=o.id),
        })
    return jsonify({"count": len(data), "orders": data})


@app.route("/api/admin/orders/<int:order_id>/status", methods=["POST"])
@role_required("admin")
def api_admin_update_order_status(order_id):
    payload = request.get_json(silent=True) or request.form
    new_status = payload.get("status", "").strip()

    order = Order.query.filter_by(id=order_id).with_for_update().populate_existing().first_or_404()
    listing = order.listing
    allowed = next_statuses(order, listing)

    if new_status not in ORDER_STATUSES or new_status not in allowed:
        db.session.rollback()
        return jsonify({"ok": False, "error": f"Cannot move from {order.status} to {new_status}."}), 400

    if new_status == "Cancelled":
        stock_row = (
            ProduceListing.query.filter_by(id=order.listing_id)
            .with_for_update().populate_existing().first()
        )
        was_sold_out = stock_row.quantity_available <= 0
        stock_row.quantity_available = stock_row.quantity_available + order.quantity_ordered
        if was_sold_out:
            stock_row.is_active = True

    old_status = order.status
    order.status = new_status
    db.session.commit()
    log_event("ORDER_STATUS_CHANGED", f"order_id={order.id} {old_status}->{new_status}")

    return jsonify({
        "ok": True,
        "status": order.status,
        "next_statuses": next_statuses(order, listing),
    })


@app.route("/api/admin/users")
@role_required("admin")
def api_admin_users():
    users = User.query.order_by(User.created_at.desc()).all()
    data = []
    for u in users:
        data.append({
            "id": u.id,
            "name": u.name,
            "email": u.email,
            "role": u.role,
            "phone": u.phone or "N/A",
            "locality": u.locality or "N/A",
            "created_at": u.created_at.strftime("%d %b %Y") if u.created_at else "",
            "listings_count": len(u.listings),
            "orders_count": len(u.orders),
        })
    return jsonify({"count": len(data), "users": data})


@app.route("/api/admin/activity")
@role_required("admin")
def api_admin_activity():
    try:
        with open("directfarm_audit.log", "r", encoding="utf-8") as f:
            lines = [line.strip() for line in f.readlines() if line.strip()]
    except FileNotFoundError:
        lines = []
    return jsonify({"logs": list(reversed(lines[-30:]))})


@app.route("/export/users.csv")
@role_required("admin")
def export_users_csv():
    users = User.query.order_by(User.created_at.desc()).all()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["User ID", "Name", "Email", "Role", "Phone", "Locality", "Registered Date"])
    for u in users:
        writer.writerow([
            u.id,
            u.name,
            u.email,
            u.role,
            u.phone or "",
            u.locality or "",
            u.created_at.strftime("%Y-%m-%d %H:%M") if u.created_at else "",
        ])
    log_event("USERS_CSV_EXPORTED", f"rows={len(users)}")
    return Response(
        buf.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=directfarm_users.csv"},
    )

@app.cli.command("init-db")
def init_db():
    db.create_all()

    admin_email = os.environ.get("ADMIN_EMAIL", "admin@farmmarket.com")
    admin_password = os.environ.get("ADMIN_PASSWORD", "admin123")
    if not User.query.filter_by(email=admin_email).first():
        my_admin = User(name="Demo Admin", email=admin_email, role="admin")
        my_admin.set_password(admin_password)
        db.session.add(my_admin)

    if not User.query.filter_by(email="farmer@farmmarket.com").first():
        farmer = User(
            name="Demo Farmer", email="farmer@farmmarket.com", role="farmer",
            locality="Sector 12", phone="9999900000",
        )
        farmer.set_password("farmer123")
        db.session.add(farmer)

    if not User.query.filter_by(email="buyer@farmmarket.com").first():
        buyer = User(
            name="Demo Buyer", email="buyer@farmmarket.com", role="buyer",
            locality="Sector 12", phone="9999911111",
        )
        buyer.set_password("buyer123")
        db.session.add(buyer)

    db.session.commit()
    print("Database initialized.")
    print(f"Admin login:  {admin_email} / (ADMIN_PASSWORD, default admin123)")
    print("Farmer login: farmer@farmmarket.com / farmer123")
    print("Buyer login:  buyer@farmmarket.com / buyer123")


if __name__ == "__main__":
    app.run(debug=True)


# cd farmer_market
# python -m flask --app app.py init-db