from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from decimal import Decimal
from threading import Barrier

import mysql.connector
import pytest

from msmart import db, services
from msmart.services import ValidationError, create_bill, get_bill, line_amounts


def item(barcode="A1", quantity=1):
    return {"barcode": barcode, "quantity": quantity}


def count_bills(conn):
    return db.fetch_one(conn, "SELECT COUNT(*) AS n FROM bills")["n"]


@pytest.mark.parametrize("price, rate, quantity, tax", [
    ("100.00", "18", 2, "36.00"),
    ("0.10", "5", 1, "0.01"),    # exactly half a paisa rounds up
    ("33.33", "5", 1, "1.67"),
    ("55.00", "0", 3, "0.00"),
])
def test_line_tax_rounding(price, rate, quantity, tax):
    subtotal, actual, total = line_amounts(Decimal(price), Decimal(rate), quantity)
    assert actual == Decimal(tax)
    assert total == subtotal + actual


def test_bill_saves_totals_and_reduces_stock(conn, make_product, stock):
    first = make_product("A1", unit_price="100.00", tax_rate="18", stock="10")
    second = make_product("B2", unit_price="50.50", tax_rate="5", stock="4")
    bill = get_bill(conn, create_bill(conn, " Asha ", [item("A1", 2), item("B2", 1)]))
    assert bill["customer_name"] == "Asha"
    assert bill["subtotal"] == Decimal("250.50")
    assert bill["tax_total"] == Decimal("38.53")
    assert bill["total"] == Decimal("289.03")
    assert sum(line["line_total"] for line in bill["lines"]) == bill["total"]
    assert (stock(first), stock(second)) == (8, 3)


def test_repeated_barcode_is_merged(conn, make_product, stock):
    product = make_product("a1", stock="5")
    bill = get_bill(conn, create_bill(conn, "", [item("a1", 2), item("A1", 3)]))
    assert [line["quantity"] for line in bill["lines"]] == [5]
    assert bill["customer_name"] == "Walk-in customer"
    assert stock(product) == 0


def test_repeated_barcode_cannot_exceed_stock(conn, make_product, stock):
    product = make_product(stock="5")
    with pytest.raises(ValidationError, match="Only 5"):
        create_bill(conn, "", [item(quantity=3), item(quantity=3)])
    assert stock(product) == 5


def test_one_short_item_cancels_the_whole_bill(conn, make_product, stock):
    first, second = make_product("A1", stock="10"), make_product("B2", stock="1")
    with pytest.raises(ValidationError):
        create_bill(conn, "", [item("A1", 1), item("B2", 2)])
    assert (stock(first), stock(second)) == (10, 1)
    assert count_bills(conn) == 0


def test_failure_after_writing_rolls_everything_back(conn, make_product, stock):
    """Make the last stock update fail after the bill row has been inserted."""
    first, second = make_product("A1"), make_product("B2")
    with conn.cursor() as cursor:
        cursor.execute("ALTER TABLE products ADD CONSTRAINT boom CHECK (barcode <> 'B2' OR stock = 10)")
    try:
        with pytest.raises(mysql.connector.Error):
            create_bill(conn, "", [item("A1"), item("B2")])
        assert (stock(first), stock(second)) == (10, 10)
        assert count_bills(conn) == 0
    finally:
        with conn.cursor() as cursor:
            cursor.execute("ALTER TABLE products DROP CHECK boom")


def sell_together(app, orders):
    """Run the orders at the same moment, each on its own connection."""
    barrier = Barrier(len(orders))

    def sell(items):
        conn = db.connect(app.config)
        try:
            barrier.wait(timeout=10)
            create_bill(conn, "", items)
            return "sold"
        except ValidationError:
            return "refused"
        finally:
            conn.close()

    with ThreadPoolExecutor(len(orders)) as pool:
        return list(pool.map(sell, orders))


def test_two_counters_cannot_oversell(app, make_product, stock):
    product = make_product(stock="3")
    results = sell_together(app, [[item()]] * 8)
    assert (results.count("sold"), results.count("refused")) == (3, 5)
    assert stock(product) == 0


def test_opposite_item_order_does_not_deadlock(app, make_product, stock):
    first, second = make_product("A1", stock="50"), make_product("B2", stock="50")
    orders = [[item("A1"), item("B2")], [item("B2"), item("A1")]] * 4
    assert sell_together(app, orders) == ["sold"] * 8
    assert (stock(first), stock(second)) == (42, 42)


@pytest.mark.parametrize("items", [
    [], None, "A1", ["A1"], [item(quantity=0)], [item(quantity=-1)], [item(quantity="abc")],
    [item(quantity=1.5)], [item(quantity=None)], [item("missing")], [item("A1'; DROP TABLE bills")],
])
def test_bad_items_are_refused(conn, make_product, stock, items):
    product = make_product()
    with pytest.raises(ValidationError):
        create_bill(conn, "", items)
    assert stock(product) == 10
    assert count_bills(conn) == 0


def test_old_bill_keeps_its_price_and_name(conn, make_product):
    product = make_product()
    bill_id = create_bill(conn, "", [item()])
    services.update_product(conn, product, {
        "barcode": "A1", "name": "Renamed", "unit_price": "999", "tax_rate": "5", "is_active": "1"})
    line = get_bill(conn, bill_id)["lines"][0]
    assert (line["product_name"], line["unit_price"]) == ("Product A1", Decimal("100.00"))


def test_product_not_on_sale_cannot_be_billed(conn, make_product):
    product = make_product()
    services.update_product(conn, product, {
        "barcode": "A1", "name": "Old", "unit_price": "1", "tax_rate": "0"})
    with pytest.raises(ValidationError, match="No product on sale"):
        create_bill(conn, "", [item()])


def test_report_includes_whole_end_day_and_nothing_outside(conn, make_product):
    make_product(stock="50")
    for when in (datetime(2026, 1, 1, 23, 59, 59), datetime(2026, 1, 2), datetime(2026, 1, 3, 23, 59, 59),
                 datetime(2026, 1, 4)):
        create_bill(conn, "", [item()], when)
    report = services.sales_report(conn, date(2026, 1, 2), date(2026, 1, 3))
    assert report["summary"]["bills"] == 2
    assert report["summary"]["total"] == Decimal("236.00")
    assert [row["day"] for row in report["days"]] == [date(2026, 1, 3), date(2026, 1, 2)]
    assert report["products"] == [{"name": "Product A1", "units": 2, "total": Decimal("236.00")}]


def test_report_refuses_reversed_dates(conn):
    with pytest.raises(ValidationError):
        services.sales_report(conn, date(2026, 1, 2), date(2026, 1, 1))
