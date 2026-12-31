# MS Mart

A billing and inventory web app for a small shop, built with Python, Flask and MySQL.

Scan a barcode and the app looks up the price, adds GST, checks the stock and prints a PDF invoice. Saving a bill reduces the stock in the same database transaction.

![Billing screen with two items and the total to pay](docs/billing.jpg)

## Features

- **Billing:** barcode lookup, automatic GST, live totals and PDF invoices
- **Inventory:** search, low-stock warnings, stock deliveries, and products that can be taken off sale without losing their history
- **Sales report:** totals by day and top products for any period up to a year

| Inventory | Sales |
|---|---|
| ![Inventory list](docs/inventory.jpg) | ![Sales report](docs/sales.jpg) |

The screenshots use made-up sample data.

## Database

```mermaid
erDiagram
    PRODUCTS ||--o{ BILL_ITEMS : "sold as"
    BILLS ||--|{ BILL_ITEMS : contains
    PRODUCTS {
        int id PK
        varchar barcode UK
        varchar name
        varchar brand
        decimal unit_price
        decimal tax_rate
        int stock
        boolean is_active
    }
    BILLS {
        int id PK
        varchar customer_name
        datetime created_at
        decimal subtotal
        decimal tax_total
        decimal total
    }
    BILL_ITEMS {
        int id PK
        int bill_id FK
        int product_id FK
        varchar product_name
        int quantity
        decimal unit_price
        decimal tax_rate
        decimal line_subtotal
        decimal line_tax
        decimal line_total
    }
```

## Design decisions

- **Two counters cannot sell the same last unit.** Each product row is locked with `SELECT ... FOR UPDATE` before its stock is checked. Rows are locked in barcode order so that two bills do not deadlock.
- **A bill is saved completely or not at all.** The bill, its items and the stock changes share one transaction.
- **Old invoices never change.** Each line stores the name, price and GST rate at the time of sale.
- **Money is exact.** Amounts use `DECIMAL` in MySQL and `Decimal` in Python. GST is rounded half up on each line.
- **The browser is not trusted.** It sends only barcodes and quantities; the server looks up prices and calculates totals. Queries are parameterized and forms have CSRF tokens.

## Run it

You need Python 3.10 or newer and MySQL 8.0.16 or newer. It was built and tested on Python 3.13 and MySQL 8.4 on Windows.

1. In MySQL, create a user for the app. The second grant is only needed to run the tests.

   ```sql
   CREATE USER 'msmart'@'localhost' IDENTIFIED BY 'choose-a-password';
   GRANT ALL ON `msmart`.* TO 'msmart'@'localhost';
   GRANT ALL ON `msmart\_test%`.* TO 'msmart'@'localhost';
   ```

2. Install the packages (Windows PowerShell):

   ```powershell
   python -m venv .venv
   .venv\Scripts\Activate.ps1
   pip install -r requirements-dev.txt
   ```

   On macOS or Linux, activate with `source .venv/bin/activate`.

3. Copy `.env.example` to `.env`, then set `DB_PASSWORD` and `SECRET_KEY`.

4. Create the tables, add sample data if you want it, and start the app:

   ```powershell
   flask --app msmart init-db
   flask --app msmart seed
   flask --app msmart run
   ```

5. Open http://127.0.0.1:5000 and add barcode `1001`.

## Tests

```powershell
pytest -n 4
```

The 68 tests run against a real MySQL server in separate `msmart_test_*` databases, which are deleted afterwards. They cover GST rounding, rollback after a failure, simultaneous sales of the last units, input validation, and a full sale from lookup to PDF.

## Project layout

| File | Purpose |
|---|---|
| `msmart/services.py` | Business rules: products, billing and reports |
| `msmart/routes.py` | Web pages and the JSON API |
| `msmart/schema.sql` | Tables and constraints |
| `msmart/invoice.py` | PDF invoices |
| `msmart/static/billing.js` | Billing screen |

## Limitations

- There is no login, so run it only on a trusted computer. Do not put it on the internet as it is.
- Bills cannot be returned or cancelled.
- Invoices show the total GST per line. They do not include a GSTIN or a CGST/SGST split, so they are not full tax invoices.
- PDF invoices support Latin letters only.
