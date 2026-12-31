"""Web pages and the small JSON API used by the billing screen."""
from datetime import date, timedelta

from flask import (
    Blueprint, Response, abort, current_app, flash, jsonify, redirect,
    render_template, request, url_for,
)

from . import services
from .db import get_db
from .invoice import build_invoice
from .services import ValidationError

bp = Blueprint("shop", __name__)


@bp.get("/")
def new_bill():
    return render_template("new_bill.html", products=services.list_products(get_db(), active_only=True))


@bp.get("/api/products/<barcode>")
def product_lookup(barcode):
    product = services.find_for_sale(get_db(), barcode)
    if product is None:
        return jsonify(error=f"No product on sale has barcode {barcode}."), 404
    return jsonify(
        barcode=product["barcode"],
        name=product["name"],
        stock=product["stock"],
        # Whole paise and hundredths of a percent keep JavaScript off decimals.
        price_paise=int(product["unit_price"] * 100),
        tax_basis_points=int(product["tax_rate"] * 100),
    )


@bp.post("/api/bills")
def save_bill():
    data = request.get_json()
    if not isinstance(data, dict):
        abort(400, "Invalid bill.")
    try:
        bill_id = services.create_bill(get_db(), data.get("customer_name"), data.get("items"))
    except ValidationError as error:
        return jsonify(error=str(error)), 422
    return jsonify(id=bill_id, url=url_for("shop.bill", bill_id=bill_id)), 201


@bp.get("/bills")
def bills():
    return render_template("bills.html", bills=services.list_bills(get_db()))


def bill_or_404(bill_id):
    return services.get_bill(get_db(), bill_id) or abort(404)


@bp.get("/bills/<int:bill_id>")
def bill(bill_id):
    return render_template("bill.html", bill=bill_or_404(bill_id))


@bp.get("/bills/<int:bill_id>/invoice.pdf")
def invoice(bill_id):
    pdf = build_invoice(bill_or_404(bill_id), current_app.config["SHOP_NAME"])
    return Response(
        pdf,
        mimetype="application/pdf",
        headers={"Content-Disposition": f'inline; filename="invoice-{bill_id}.pdf"'},
    )


@bp.get("/inventory")
def inventory():
    search = request.args.get("q", "").strip()[:100]
    low_only = request.args.get("low") == "1"
    limit = current_app.config["LOW_STOCK_AT"]
    products = services.list_products(get_db(), search, limit if low_only else None)
    return render_template(
        "inventory.html", products=products, search=search, low_only=low_only, limit=limit
    )


@bp.route("/products/new", methods=["GET", "POST"])
def new_product():
    if request.method == "POST":
        try:
            services.add_product(get_db(), request.form)
        except ValidationError as error:
            return render_template("product.html", product=request.form, is_new=True, error=str(error)), 422
        flash("Product added.")
        return redirect(url_for("shop.inventory"))
    return render_template("product.html", product={}, is_new=True)


@bp.route("/products/<int:product_id>", methods=["GET", "POST"])
def edit_product(product_id):
    product = services.get_product(get_db(), product_id) or abort(404)
    if request.method == "POST":
        try:
            services.update_product(get_db(), product_id, request.form)
        except ValidationError as error:
            shown = {**request.form.to_dict(), "id": product_id, "stock": product["stock"]}
            return render_template("product.html", product=shown, is_new=False, error=str(error)), 422
        flash("Product saved.")
        return redirect(url_for("shop.inventory"))
    return render_template("product.html", product=product, is_new=False)


@bp.post("/products/<int:product_id>/stock")
def receive_stock(product_id):
    product = services.get_product(get_db(), product_id) or abort(404)
    try:
        added = services.receive_stock(get_db(), product_id, request.form.get("quantity", ""))
    except ValidationError as error:
        return render_template("product.html", product=product, is_new=False, error=str(error)), 422
    flash(f"Added {added} to {product['name']}.")
    return redirect(url_for("shop.edit_product", product_id=product_id))


@bp.get("/reports")
def reports():
    end, start, error = date.today(), date.today() - timedelta(days=13), None
    try:
        chosen_start = date.fromisoformat(request.args.get("start") or start.isoformat())
        chosen_end = date.fromisoformat(request.args.get("end") or end.isoformat())
        report = services.sales_report(get_db(), chosen_start, chosen_end)
        start, end = chosen_start, chosen_end
    except (ValueError, OverflowError):
        error = "Enter valid dates. Showing the last 14 days instead."
    except ValidationError as problem:
        error = f"{problem} Showing the last 14 days instead."
    if error:
        report = services.sales_report(get_db(), start, end)
    return render_template(
        "reports.html", report=report, start=start, end=end, error=error
    ), 422 if error else 200
