"""Tests run on a real MySQL server, in databases named msmart_test_*.

Each parallel worker gets its own database, so workers never share data and
the shop's real database is never touched.
"""
import os

import pytest

from msmart import create_app, db
from msmart.services import add_product


@pytest.fixture(scope="session")
def app():
    worker = os.environ.get("PYTEST_XDIST_WORKER", "main")
    name = f"msmart_test_{worker}"
    app = create_app({"TESTING": True, "SECRET_KEY": "test-only", "DB_NAME": name,
                      "SHOP_NAME": "Test Shop", "LOW_STOCK_AT": 10})

    def drop():
        conn = db.connect(app.config, database=False)
        with conn.cursor() as cursor:
            cursor.execute(f"DROP DATABASE IF EXISTS `{name}`")
        conn.close()

    drop()
    db.init_db(app.config)
    yield app
    drop()


@pytest.fixture
def conn(app):
    conn = db.connect(app.config)
    with conn.cursor() as cursor:
        for table in ("bill_items", "bills", "products"):
            cursor.execute(f"DELETE FROM {table}")
    conn.commit()
    yield conn
    conn.close()


@pytest.fixture
def make_product(conn):
    def make(barcode="A1", **changes):
        data = {"barcode": barcode, "name": f"Product {barcode}", "brand": "Brand",
                "unit_price": "100.00", "tax_rate": "18", "stock": "10", **changes}
        return add_product(conn, data)
    return make


@pytest.fixture
def client(app, conn):
    client = app.test_client()
    with client.session_transaction() as session:
        session["csrf"] = "token"
    return client


@pytest.fixture
def stock(app):
    """Read stock on a new connection, so only committed changes are seen."""
    def read(product_id):
        other = db.connect(app.config)
        try:
            return db.fetch_one(other, "SELECT stock FROM products WHERE id = %s", (product_id,))["stock"]
        finally:
            other.close()
    return read
