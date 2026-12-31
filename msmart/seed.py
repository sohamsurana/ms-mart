"""Made-up sample data for trying the app."""
import random
from datetime import datetime, timedelta

from .db import fetch_one
from .services import add_product, create_bill

PRODUCTS = [
    # barcode, name, brand, price before GST, GST %, opening stock
    ("1001", "Basmati rice 5 kg", "Sample Farms", "520.00", "5", "80"),
    ("1002", "Toor dal 1 kg", "Sample Farms", "148.00", "5", "90"),
    ("1003", "Sunflower oil 1 L", "Goldleaf", "139.50", "5", "75"),
    ("1004", "Whole wheat atta 10 kg", "Sample Farms", "410.00", "5", "60"),
    ("1005", "Masala tea 500 g", "Hillside", "265.00", "5", "70"),
    ("1006", "Glucose biscuits 250 g", "Crispo", "28.50", "18", "200"),
    ("1007", "Bath soap, pack of 4", "Freshly", "132.00", "18", "85"),
    ("1008", "Detergent powder 1 kg", "Brightwash", "118.00", "18", "70"),
    ("1009", "Toothpaste 150 g", "Freshly", "92.00", "18", "28"),
    ("1010", "Notebook, 200 pages", "Paperline", "55.00", "0", "24"),
]
CUSTOMERS = ["", "Asha", "Ravi", "Meera", "Imran", "Neha"]


def run(conn):
    if fetch_one(conn, "SELECT id FROM products LIMIT 1"):
        return "The database already has products, so nothing was added."
    for row in PRODUCTS:
        fields = ("barcode", "name", "brand", "unit_price", "tax_rate", "stock")
        add_product(conn, dict(zip(fields, row)))

    rng = random.Random(7)  # fixed seed: the same sample every time
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    count = 0
    for days_ago in range(13, 0, -1):
        for hour in sorted(rng.sample(range(9, 21), rng.randint(1, 4))):
            chosen = rng.sample(PRODUCTS, rng.randint(1, 4))
            items = [{"barcode": p[0], "quantity": rng.randint(1, 2)} for p in chosen]
            when = today - timedelta(days=days_ago) + timedelta(hours=hour, minutes=rng.randint(0, 59))
            create_bill(conn, rng.choice(CUSTOMERS), items, when)
            count += 1
    return f"Added {len(PRODUCTS)} sample products and {count} sample bills."
