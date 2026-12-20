-- Optional manual reference. SQLAlchemy's `flask --app app.py init-db`
-- creates exactly these tables automatically; you don't have to run this by hand.
-- (tests/test_directfarm.py::test_TC40 checks that this file and models.py stay in sync.)

CREATE DATABASE IF NOT EXISTS farmer_market_db
  CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;

USE farmer_market_db;

CREATE TABLE IF NOT EXISTS user (
    id INT AUTO_INCREMENT PRIMARY KEY,
    name VARCHAR(100) NOT NULL,
    email VARCHAR(120) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    role ENUM('farmer','buyer','admin') NOT NULL DEFAULT 'buyer',
    phone VARCHAR(20),
    locality VARCHAR(100),
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS produce_listing (
    id INT AUTO_INCREMENT PRIMARY KEY,
    farmer_id INT NOT NULL,
    crop_name VARCHAR(100) NOT NULL,
    category ENUM('Vegetable','Fruit','Grain','Dairy','Other') NOT NULL,
    price_per_unit DECIMAL(10,2) NOT NULL,
    unit VARCHAR(20) NOT NULL,
    quantity_available DECIMAL(10,2) NOT NULL,
    locality VARCHAR(100) NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (farmer_id) REFERENCES user(id),
    CONSTRAINT ck_listing_price_positive CHECK (price_per_unit > 0),
    CONSTRAINT ck_listing_qty_non_negative CHECK (quantity_available >= 0)
);

CREATE TABLE IF NOT EXISTS produce_order (
    id INT AUTO_INCREMENT PRIMARY KEY,
    buyer_id INT NOT NULL,
    listing_id INT NOT NULL,
    quantity_ordered DECIMAL(10,2) NOT NULL,
    total_price DECIMAL(10,2) NOT NULL,
    status ENUM('Pending','Confirmed','Fulfilled','Cancelled') NOT NULL DEFAULT 'Pending',
    order_date DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    FOREIGN KEY (buyer_id) REFERENCES user(id),
    FOREIGN KEY (listing_id) REFERENCES produce_listing(id),
    CONSTRAINT ck_order_qty_positive CHECK (quantity_ordered > 0)
);
