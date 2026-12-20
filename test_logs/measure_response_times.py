import os, sys, time, statistics, random
os.environ.update(MYSQL_USER="fm_test", MYSQL_PASSWORD="fm_test_pw", MYSQL_DB="farmer_market_test", SECRET_KEY="x")
sys.path.insert(0, "/home/claude/proj/farmer_market")
from app import app
from models import db, User, ProduceListing, Order
from decimal import Decimal
random.seed(7)
with app.app_context():
    db.drop_all(); db.create_all()
    users = []
    for i in range(100):
        u = User(name=f"Farmer {i}", email=f"f{i}@p.com", role="farmer", locality="Greater Noida"); u.set_password("pw"); users.append(u)
    for i in range(100):
        u = User(name=f"Buyer {i}", email=f"b{i}@p.com", role="buyer", locality="Greater Noida"); u.set_password("pw"); users.append(u)
    a = User(name="Admin", email="admin@p.com", role="admin"); a.set_password("pw"); users.append(a)
    db.session.add_all(users); db.session.commit()
    farmers = [u for u in users if u.role == "farmer"]; buyers = [u for u in users if u.role == "buyer"]
    locs = ["Sector %d, Greater Noida" % n for n in range(1, 21)]
    cats = ["Vegetable", "Fruit", "Grain", "Dairy", "Other"]
    ls = [ProduceListing(farmer_id=random.choice(farmers).id, crop_name=f"Crop {i}", category=random.choice(cats),
          price_per_unit=Decimal(random.randint(10, 90)), unit="kg", quantity_available=Decimal(5000), locality=random.choice(locs)) for i in range(1000)]
    db.session.add_all(ls); db.session.commit()
    ids = [l.id for l in ls]
    os_ = [Order(buyer_id=random.choice(buyers).id, listing_id=random.choice(ids), quantity_ordered=Decimal(2), total_price=Decimal(40),
                 status=random.choice(["Pending", "Confirmed", "Fulfilled", "Cancelled"])) for _ in range(3000)]
    db.session.add_all(os_); db.session.commit()
    print("seeded: users", User.query.count(), "listings", ProduceListing.query.count(), "orders", Order.query.count())

def client(email):
    c = app.test_client(); r = c.post("/login", data={"email": email, "password": "pw"}); assert r.status_code == 302; return c

def bench(name, fn, n=50):
    ts = []
    for _ in range(n):
        t = time.perf_counter(); r = fn(); ts.append((time.perf_counter() - t) * 1000)
        assert r.status_code in (200, 302), (name, r.status_code)
    ts.sort(); print(f"{name:55s} median {statistics.median(ts):7.1f} ms   p95 {ts[int(.95*n)-1]:7.1f} ms   (n={n})")

b = client("b0@p.com"); ad = client("admin@p.com")
bench("GET /listings  (all 1,000 active listings)", lambda: b.get("/listings"))
bench("GET /listings?category=Vegetable&locality=sector 1", lambda: b.get("/listings?category=Vegetable&locality=sector 1"))
bench("GET /listings/<id>  (listing detail)", lambda: b.get(f"/listings/{ids[10]}"))
it = iter(ids[100:200] * 2)
bench("POST /listings/<id>  (place order, row lock + commit)", lambda: b.post(f"/listings/{next(it)}", data={"quantity": "1"}))
bench("GET /dashboard  (admin, SQL aggregation, 3,000+ orders)", lambda: ad.get("/dashboard"))
bench("GET /orders  (admin, 3,000+ orders rendered)", lambda: ad.get("/orders"), n=20)
