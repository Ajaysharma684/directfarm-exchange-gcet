import os
from urllib.parse import quote_plus

from dotenv import load_dotenv

load_dotenv()  # reads a local .env file (never commit it)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))


class Config:
    MYSQL_USER = os.environ.get("MYSQL_USER", "root")
    MYSQL_PASSWORD = os.environ.get("MYSQL_PASSWORD", "")
    MYSQL_HOST = os.environ.get("MYSQL_HOST", "localhost")
    MYSQL_PORT = os.environ.get("MYSQL_PORT", "3306")
    MYSQL_DB = os.environ.get("MYSQL_DB", "farmer_market_db")

    # quote_plus escapes special characters (like @, #, %) so a password
    # such as "p@ss#1" doesn't get misread as part of the host.
    _encoded_password = quote_plus(MYSQL_PASSWORD)

    SQLALCHEMY_DATABASE_URI = (
        f"mysql+pymysql://{MYSQL_USER}:{_encoded_password}"
        f"@{MYSQL_HOST}:{MYSQL_PORT}/{MYSQL_DB}"
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Hosted MySQL services drop idle connections: test each connection before use
    # and recycle them before the server closes them.
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True, "pool_recycle": 280}
    # Cloud MySQL (e.g. TiDB Cloud) requires TLS: point this at the CA bundle,
    # e.g. /etc/ssl/certs/ca-certificates.crt on Debian/Ubuntu/Render.
    _ssl_ca = os.environ.get("MYSQL_SSL_CA")
    if _ssl_ca:
        SQLALCHEMY_ENGINE_OPTIONS["connect_args"] = {"ssl": {"ca": _ssl_ca}}

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("COOKIE_SECURE") == "1"  # set to 1 on HTTPS hosting
    SECRET_KEY = os.environ.get("SECRET_KEY", "change-this-secret-key")
