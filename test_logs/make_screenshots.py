import os, time
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:5000"
OUT = "/home/claude/shots"

def shot(page, name):
    h = page.evaluate("Math.ceil(document.querySelector('main').getBoundingClientRect().bottom + window.scrollY) + 40")
    h = max(h, 360)
    page.screenshot(path=f"{OUT}/{name}.png", clip={"x": 0, "y": 0, "width": 760, "height": h}, full_page=True)

def login(page, email, pw):
    page.goto(BASE + "/login")
    page.fill("input[name=email]", email); page.fill("input[name=password]", pw)
    page.click("button[type=submit]")
    page.wait_for_url("**/dashboard")

def logout(page):
    page.goto(BASE + "/logout")

def register(page, role, name, email, phone, locality, pw):
    page.goto(BASE + "/register")
    page.select_option("select[name=role]", role)
    page.fill("input[name=name]", name); page.fill("input[name=email]", email)
    page.fill("input[name=phone]", phone); page.fill("input[name=locality]", locality)
    page.fill("input[name=password]", pw)
    page.click("button[type=submit]")
    page.wait_for_url("**/login")

def add_listing(page, crop, cat, price, unit, qty, loc, snap=None):
    page.goto(BASE + "/listings/new")
    page.fill("input[name=crop_name]", crop); page.select_option("select[name=category]", cat)
    page.fill("input[name=price_per_unit]", price); page.fill("input[name=unit]", unit)
    page.fill("input[name=quantity_available]", qty)
    page.fill("input[name=locality]", loc)
    if snap: shot(page, snap)
    page.click("button[type=submit]")
    page.wait_for_url("**/dashboard")

def order(page, crop, qty):
    page.goto(BASE + "/listings")
    page.locator(f".listing-card:has-text('{crop}') a").first.click()
    page.fill("input[name=quantity]", qty)
    return page

with sync_playwright() as p:
    b = p.chromium.launch()
    ctx = b.new_context(viewport={"width": 760, "height": 700}, device_scale_factor=2)
    page = ctx.new_page()

    # B.1 login screen (demo credentials typed, not submitted)
    page.goto(BASE + "/login")
    page.fill("input[name=email]", "farmer@farmmarket.com"); page.fill("input[name=password]", "farmer123")
    shot(page, "B1_login")

    register(page, "farmer", "Rajesh Kumar", "rajesh.kumar@example.com", "9812345670", "Sector 12, Greater Noida", "farmer123")
    register(page, "buyer", "Suresh Gupta", "suresh.gupta@example.com", "9871234560", "Sector 12, Greater Noida", "buyer123")
    shot(page, "B0_after_register") if False else None

    login(page, "rajesh.kumar@example.com", "farmer123")
    add_listing(page, "Fresh Tomatoes", "Vegetable", "32.00", "kg", "100.00", "Sector 12, Greater Noida", snap="B3_new_listing")
    add_listing(page, "Red Onions", "Vegetable", "28.00", "kg", "120.00", "Sector 12, Greater Noida")
    add_listing(page, "Organic Wheat", "Grain", "35.00", "kg", "150.00", "Sector 12, Greater Noida")
    add_listing(page, "Green Peas", "Vegetable", "55.00", "kg", "10.00", "Sector 12, Greater Noida")
    add_listing(page, "Desi Potatoes", "Vegetable", "22.00", "kg", "200.00", "Knowledge Park II, Greater Noida")
    add_listing(page, "Buffalo Milk", "Dairy", "64.00", "litre", "40.00", "Alpha 1, Greater Noida")
    logout(page)

    login(page, "suresh.gupta@example.com", "buyer123")
    shot(page, "B_buyer_dashboard")
    # B.4 browse with filters applied through the UI
    page.goto(BASE + "/listings")
    page.select_option("select[name=category]", "Vegetable")
    page.wait_for_load_state("networkidle")
    page.fill("input[name=locality]", "greater noida")
    page.click(".filter-bar button")
    page.wait_for_load_state("networkidle")
    shot(page, "B4_browse")

    # B.5 listing detail + order form (quantity typed)
    order(page, "Fresh Tomatoes", "15")
    shot(page, "B5_listing_detail")
    page.click("button:has-text('Place Order')"); page.wait_for_url("**/orders/*")
    for crop, q in (("Red Onions", "20"), ("Desi Potatoes", "10"), ("Green Peas", "10")):
        order(page, crop, q); page.click("button:has-text('Place Order')"); page.wait_for_url("**/orders/*")
    logout(page)

    login(page, "rajesh.kumar@example.com", "farmer123")
    def set_status(oid, s):
        page.goto(f"{BASE}/orders/{oid}")
        page.select_option("select[name=status]", s)
        page.click("button:has-text('Update')"); page.wait_for_load_state("networkidle")
    set_status(1, "Confirmed")
    page.goto(f"{BASE}/orders/1"); shot(page, "B6_order_detail")
    set_status(2, "Confirmed"); set_status(2, "Fulfilled")
    set_status(4, "Confirmed"); set_status(4, "Fulfilled")
    page.goto(BASE + "/dashboard"); shot(page, "B2_farmer_dashboard")
    logout(page)

    login(page, "admin@farmmarket.com", "admin123")
    shot(page, "B7_admin_dashboard")
    b.close()
print("shots done")
