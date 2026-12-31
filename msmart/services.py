"""Business rules. Nothing in this file knows about HTTP or HTML."""
import re
from datetime import datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

import mysql.connector
from mysql.connector import errorcode

from .db import fetch_all, fetch_one

PAISA = Decimal("0.01")
MAX_PRICE = Decimal("99999999.99")
MAX_QUANTITY = 100_000
MAX_STOCK = 1_000_000
BARCODE = re.compile(r"[A-Za-z0-9-]{1,32}")


class ValidationError(Exception):
    """The input cannot be accepted. The message is safe to show to the user."""


# ---------- validation ----------

def clean_text(value, label, max_length, required=True):
    text = " ".join(str(value or "").split())
    if required and not text:
        raise ValidationError(f"{label} is required.")
    if len(text) > max_length:
        raise ValidationError(f"{label} must be {max_length} characters or fewer.")
    return text


def clean_barcode(value):
    text = str(value or "").strip()
    if not BARCODE.fullmatch(text):
        raise ValidationError("Barcode must be 1-32 letters, digits or hyphens.")
    return text


def clean_decimal(value, label, minimum, maximum):
    try:
        number = Decimal(str(value).strip())
    except InvalidOperation:
        raise ValidationError(f"{label} must be a number.") from None
    if not number.is_finite() or not minimum <= number <= maximum:
        raise ValidationError(f"{label} must be between {minimum} and {maximum}.")
    if number != number.quantize(PAISA):
        raise ValidationError(f"{label} can have at most 2 decimal places.")
    return number.quantize(PAISA)


def clean_int(value, label, minimum, maximum):
    text = str(value).strip()
    if not re.fullmatch(r"[0-9]{1,9}", text) or not minimum <= int(text) <= maximum:
        raise ValidationError(f"{label} must be a whole number from {minimum} to {maximum}.")
    return int(text)


# ---------- products ----------

def _clean_product(data):
    return (
        clean_barcode(data.get("barcode")),
        clean_text(data.get("name"), "Name", 100),
        clean_text(data.get("brand"), "Brand", 60, required=False),
        clean_decimal(data.get("unit_price", ""), "Price", PAISA, MAX_PRICE),
        clean_decimal(data.get("tax_rate", ""), "GST rate", Decimal(0), Decimal(100)),
    )


def _write_product(conn, sql, params):
    try:
        with conn.cursor() as cursor:
            cursor.execute(sql, params)
            row_id = cursor.lastrowid
        conn.commit()
        return row_id
    except mysql.connector.IntegrityError as error:
        conn.rollback()
        if error.errno == errorcode.ER_DUP_ENTRY:
            raise ValidationError("Another product already uses this barcode.") from None
        raise


def add_product(conn, data):
    stock = clean_int(data.get("stock", ""), "Opening stock", 0, MAX_STOCK)
    return _write_product(
        conn,
        """INSERT INTO products (barcode, name, brand, unit_price, tax_rate, stock)
           VALUES (%s, %s, %s, %s, %s, %s)""",
        (*_clean_product(data), stock),
    )


def update_product(conn, product_id, data):
    """Edit details. Stock is left out so an edit cannot overwrite a sale."""
    _write_product(
        conn,
        """UPDATE products SET barcode = %s, name = %s, brand = %s, unit_price = %s,
           tax_rate = %s, is_active = %s WHERE id = %s""",
        (*_clean_product(data), bool(data.get("is_active")), product_id),
    )


def receive_stock(conn, product_id, quantity):
    """Add delivered units to the current stock in one atomic statement."""
    quantity = clean_int(quantity, "Quantity received", 1, MAX_QUANTITY)
    with conn.cursor() as cursor:
        cursor.execute(
            "UPDATE products SET stock = stock + %s WHERE id = %s AND stock + %s <= %s",
            (quantity, product_id, quantity, MAX_STOCK),
        )
        changed = cursor.rowcount
    conn.commit()
    if not changed:
        raise ValidationError(f"Stock cannot go above {MAX_STOCK}.")
    return quantity


def get_product(conn, product_id):
    return fetch_one(conn, "SELECT * FROM products WHERE id = %s", (product_id,))


def find_for_sale(conn, barcode):
    return fetch_one(
        conn, "SELECT * FROM products WHERE barcode = %s AND is_active", (barcode,)
    )


def list_products(conn, search="", low_stock_at=None, active_only=False):
    where, params = ["TRUE"], []
    if search:
        # '!' is the escape character, so a typed % or _ is matched literally.
        term = re.sub(r"([!%_])", r"!\1", search)
        where.append(
            "(name LIKE %s ESCAPE '!' OR brand LIKE %s ESCAPE '!' OR barcode LIKE %s ESCAPE '!')"
        )
        params += [f"%{term}%"] * 3
    if low_stock_at is not None:
        where.append("is_active AND stock <= %s")
        params.append(low_stock_at)
    if active_only:
        where.append("is_active")
    return fetch_all(
        conn,
        f"SELECT * FROM products WHERE {' AND '.join(where)} ORDER BY is_active DESC, name",
        params,
    )


# ---------- billing ----------

def line_amounts(unit_price, tax_rate, quantity):
    """Return (subtotal, tax, total) for one line. Prices exclude GST."""
    subtotal = unit_price * quantity
    tax = (subtotal * tax_rate / 100).quantize(PAISA, ROUND_HALF_UP)
    return subtotal, tax, subtotal + tax


def _clean_items(items):
    if not isinstance(items, list) or not items:
        raise ValidationError("Add at least one item to the bill.")
    if len(items) > 200:
        raise ValidationError("A bill can have at most 200 lines.")
    quantities = {}
    for item in items:
        if not isinstance(item, dict):
            raise ValidationError("The bill contains an invalid item.")
        # MySQL compares barcodes without case, so merge duplicates the same way.
        barcode = clean_barcode(item.get("barcode")).upper()
        quantity = clean_int(item.get("quantity"), "Quantity", 1, MAX_QUANTITY)
        quantities[barcode] = quantities.get(barcode, 0) + quantity
    return quantities


def create_bill(conn, customer_name, items, created_at=None):
    """Save a bill and reduce stock as one transaction. Returns the bill ID.

    Prices always come from the database, never from the browser. Each product
    row is locked before its stock is checked, so two counters cannot both sell
    the last unit. Locking in sorted order keeps two bills from deadlocking.
    """
    customer = clean_text(customer_name, "Customer name", 100, required=False) or "Walk-in customer"
    quantities = _clean_items(items)
    lines = []
    try:
        with conn.cursor(dictionary=True) as cursor:
            for barcode in sorted(quantities):
                quantity = quantities[barcode]
                cursor.execute(
                    "SELECT * FROM products WHERE barcode = %s AND is_active FOR UPDATE",
                    (barcode,),
                )
                product = cursor.fetchone()
                if product is None:
                    raise ValidationError(f"No product on sale has barcode {barcode}.")
                if product["stock"] < quantity:
                    raise ValidationError(
                        f"Only {product['stock']} of {product['name']} left in stock."
                    )
                amounts = line_amounts(product["unit_price"], product["tax_rate"], quantity)
                lines.append((product, quantity, amounts))

            subtotal, tax, total = (sum(line[2][i] for line in lines) for i in range(3))
            cursor.execute(
                """INSERT INTO bills (customer_name, created_at, subtotal, tax_total, total)
                   VALUES (%s, %s, %s, %s, %s)""",
                (customer, created_at or datetime.now(), subtotal, tax, total),
            )
            bill_id = cursor.lastrowid
            for product, quantity, amounts in lines:
                cursor.execute(
                    """INSERT INTO bill_items (bill_id, product_id, product_name, quantity,
                       unit_price, tax_rate, line_subtotal, line_tax, line_total)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                    (bill_id, product["id"], product["name"], quantity,
                     product["unit_price"], product["tax_rate"], *amounts),
                )
                cursor.execute(
                    "UPDATE products SET stock = stock - %s WHERE id = %s",
                    (quantity, product["id"]),
                )
        conn.commit()
        return bill_id
    except Exception:
        conn.rollback()
        raise


def get_bill(conn, bill_id):
    bill = fetch_one(conn, "SELECT * FROM bills WHERE id = %s", (bill_id,))
    if bill:
        bill["lines"] = fetch_all(
            conn, "SELECT * FROM bill_items WHERE bill_id = %s ORDER BY id", (bill_id,)
        )
    return bill


def list_bills(conn, limit=100):
    return fetch_all(
        conn,
        """SELECT b.*, SUM(i.quantity) AS units FROM bills b
           JOIN bill_items i ON i.bill_id = b.id
           GROUP BY b.id ORDER BY b.created_at DESC, b.id DESC LIMIT %s""",
        (limit,),
    )


# ---------- reports ----------

def sales_report(conn, start, end):
    """Summarise sales from start to end, both dates included."""
    if start > end:
        raise ValidationError("The start date must be on or before the end date.")
    if (end - start).days > 366:
        raise ValidationError("Choose a period of one year or less.")
    period = (
        datetime.combine(start, time.min),
        datetime.combine(end + timedelta(days=1), time.min),
    )
    summary = fetch_one(
        conn,
        """SELECT COUNT(*) AS bills, COALESCE(SUM(subtotal), 0) AS subtotal,
           COALESCE(SUM(tax_total), 0) AS tax, COALESCE(SUM(total), 0) AS total
           FROM bills WHERE created_at >= %s AND created_at < %s""",
        period,
    )
    days = fetch_all(
        conn,
        """SELECT DATE(created_at) AS day, COUNT(*) AS bills, SUM(total) AS total
           FROM bills WHERE created_at >= %s AND created_at < %s
           GROUP BY DATE(created_at) ORDER BY day DESC""",
        period,
    )
    products = fetch_all(
        conn,
        """SELECT p.name, SUM(i.quantity) AS units, SUM(i.line_total) AS total
           FROM bill_items i JOIN bills b ON b.id = i.bill_id
           JOIN products p ON p.id = i.product_id
           WHERE b.created_at >= %s AND b.created_at < %s
           GROUP BY p.id, p.name ORDER BY total DESC, p.name LIMIT 10""",
        period,
    )
    return {"summary": summary, "days": days, "products": products}
