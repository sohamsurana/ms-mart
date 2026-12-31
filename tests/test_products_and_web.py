from io import BytesIO

import pytest
from pypdf import PdfReader

from msmart import create_app, rupees, seed, services
from msmart.services import ValidationError

TOKEN = {"X-CSRF-Token": "token"}
FORM = {"csrf_token": "token", "barcode": "N1", "name": "New item", "brand": "", "unit_price": "12.50",
        "tax_rate": "5", "stock": "7"}


# ---------- products ----------

@pytest.mark.parametrize("change", [
    {"barcode": ""}, {"barcode": "has space"}, {"barcode": "x" * 33}, {"name": " "}, {"name": "x" * 101},
    {"unit_price": "0"}, {"unit_price": "-1"}, {"unit_price": "abc"}, {"unit_price": "NaN"},
    {"unit_price": "Infinity"}, {"unit_price": "1.999"}, {"unit_price": "1e30"},
    {"tax_rate": "101"}, {"tax_rate": "-1"}, {"stock": "-1"}, {"stock": "1.5"}, {"stock": ""},
])
def test_bad_product_is_refused(conn, make_product, change):
    with pytest.raises(ValidationError):
        make_product(**change)
    assert services.list_products(conn) == []


def test_duplicate_barcode_is_refused(make_product):
    make_product("A1")
    with pytest.raises(ValidationError, match="already uses"):
        make_product("a1")


def test_receive_stock_adds_and_has_a_limit(conn, make_product, stock):
    product = make_product(stock="999990")
    services.receive_stock(conn, product, "10")
    assert stock(product) == 1_000_000
    with pytest.raises(ValidationError):
        services.receive_stock(conn, product, "1")


def test_search_treats_wildcards_as_text(conn, make_product):
    make_product("A1", name="100% juice")
    make_product("B2", name="Apple")
    assert [p["name"] for p in services.list_products(conn, "%")] == ["100% juice"]
    assert len(services.list_products(conn, "app")) == 1


def test_low_stock_filter(conn, make_product):
    make_product("A1", stock="10")
    make_product("B2", stock="11")
    assert [p["barcode"] for p in services.list_products(conn, low_stock_at=10)] == ["A1"]


# ---------- web ----------

def test_pages_load_when_empty_and_when_seeded(client, conn):
    pages = ["/", "/bills", "/inventory", "/inventory?low=1&q=x", "/products/new", "/reports"]
    assert [client.get(page).status_code for page in pages] == [200] * len(pages)
    assert "Added 10 sample products" in seed.run(conn)
    assert "nothing was added" in seed.run(conn)
    assert [client.get(page).status_code for page in pages] == [200] * len(pages)


def test_full_sale_through_the_web(client, make_product, stock):
    product = make_product("A1", name="Tea & <b>milk</b>")
    assert client.get("/api/products/A1").json["price_paise"] == 10000
    saved = client.post("/api/bills", headers=TOKEN, json={
        "customer_name": "<script>x</script>",
        "items": [{"barcode": "A1", "quantity": 2, "unit_price": "0.01"}],
    })
    assert saved.status_code == 201
    assert stock(product) == 8

    page = client.get(saved.json["url"]).text
    assert "₹236.00" in page  # the price sent by the browser was ignored
    assert "<script>x" not in page and "&lt;script&gt;" in page

    pdf = client.get(saved.json["url"] + "/invoice.pdf")
    assert pdf.mimetype == "application/pdf"
    text = PdfReader(BytesIO(pdf.data)).pages[0].extract_text()
    assert "Test Shop" in text and "236.00" in text and "Tea & <b>milk</b>" in text


def test_sale_errors_are_json(client, make_product):
    make_product(stock="1")
    response = client.post("/api/bills", headers=TOKEN, json={"items": [{"barcode": "A1", "quantity": 2}]})
    assert response.status_code == 422
    assert response.json["error"] == "Only 1 of Product A1 left in stock."
    assert client.get("/api/products/none").status_code == 404
    assert client.post("/api/bills", headers=TOKEN, json=[]).status_code == 400


def test_product_forms(client, conn):
    assert client.post("/products/new", data=FORM).status_code == 302
    product = services.list_products(conn)[0]
    conn.commit()  # start a new snapshot
    url = f"/products/{product['id']}"
    assert client.post(url, data={**FORM, "name": "Changed", "stock": "500", "is_active": "1"}).status_code == 302
    assert client.post(f"{url}/stock", data={"csrf_token": "token", "quantity": "3"}).status_code == 302
    changed = services.get_product(conn, product["id"])
    assert (changed["name"], changed["stock"]) == ("Changed", 10)  # 7 + 3; an edit never sets stock
    bad = client.post(url, data={**FORM, "unit_price": "abc"})
    assert bad.status_code == 422 and "Price must be a number" in bad.text


@pytest.mark.parametrize("headers", [{}, {"X-CSRF-Token": "wrong"}, {"X-CSRF-Token": "é"}])
def test_requests_without_a_valid_token_are_refused(client, conn, headers):
    assert client.post("/products/new", data={**FORM, "csrf_token": ""}, headers=headers).status_code == 400
    assert services.list_products(conn) == []


def test_empty_session_token_is_refused(app, conn):
    assert app.test_client().post("/products/new", data={**FORM, "csrf_token": ""}).status_code == 400


@pytest.mark.parametrize("query", [
    "start=nope", "start=2026-02-02&end=2026-01-01", "start=2000-01-01&end=2026-01-01", "end=9999-12-31&start=9999-12-31",
])
def test_bad_report_dates_show_a_message(client, query):
    response = client.get(f"/reports?{query}")
    assert response.status_code == 422
    assert "Showing the last 14 days" in response.text


@pytest.mark.parametrize("path", ["/bills/999999", "/bills/999999/invoice.pdf", "/products/999999", "/nowhere"])
def test_missing_records_are_404(client, path):
    assert client.get(path).status_code == 404


def test_database_failure_shows_a_safe_message(app):
    broken = create_app({**app.config, "DB_PORT": "1"})
    response = broken.test_client().get("/bills")
    assert response.status_code == 503
    assert "database is not available" in response.text


@pytest.mark.parametrize("value, text", [
    ("0", "₹0.00"), ("999.5", "₹999.50"), ("1000", "₹1,000.00"), ("1234567.5", "₹12,34,567.50"),
])
def test_indian_number_format(value, text):
    assert rupees(value) == text
