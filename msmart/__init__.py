"""MS Mart: billing and inventory for a small shop."""
import hmac
import os
import secrets
from decimal import Decimal

import click
import mysql.connector
from dotenv import load_dotenv
from flask import Flask, abort, jsonify, render_template, request, session

from . import db, routes, seed

SETTINGS = {
    "DB_HOST": "127.0.0.1",
    "DB_PORT": "3306",
    "DB_USER": None,
    "DB_PASSWORD": None,
    "DB_NAME": "msmart",
    "SECRET_KEY": None,
    "SHOP_NAME": "MS Mart",
    "LOW_STOCK_AT": "10",
}


def rupees(value):
    """Format with Indian digit grouping: 1234567.5 -> ₹12,34,567.50"""
    whole, paise = f"{Decimal(value):.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return "₹" + ",".join([*groups, tail]) + "." + paise


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


def check_csrf():
    if request.method == "POST":
        sent = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token", "")
        if not hmac.compare_digest(sent.encode(), session.get("csrf", "").encode()) or not sent:
            abort(400, "This page expired. Reload it and try again.")


def create_app(overrides=None):
    load_dotenv()
    app = Flask(__name__)
    app.config.update({key: os.environ.get(key, default) for key, default in SETTINGS.items()})
    app.config.update(SESSION_COOKIE_SAMESITE="Lax", MAX_CONTENT_LENGTH=256 * 1024)
    app.config.update(overrides or {})
    missing = [key for key in SETTINGS if app.config[key] is None]
    if missing:
        raise RuntimeError(f"Missing settings: {', '.join(missing)}. Copy .env.example to .env.")
    app.config["LOW_STOCK_AT"] = int(app.config["LOW_STOCK_AT"])

    app.before_request(check_csrf)
    app.teardown_appcontext(db.close_db)
    app.register_blueprint(routes.bp)
    app.add_template_filter(rupees)
    app.add_template_filter(lambda value: f"{Decimal(value).normalize():f}%", "percent")
    app.jinja_env.globals["csrf_token"] = csrf_token

    def show_error(code, message):
        if request.is_json or request.path.startswith("/api/"):
            return jsonify(error=message), code
        return render_template("error.html", message=message), code

    @app.errorhandler(400)
    def bad_request(error):
        return show_error(400, error.description)

    @app.errorhandler(404)
    def not_found(_error):
        return show_error(404, "That page or record does not exist.")

    @app.errorhandler(mysql.connector.Error)
    def database_error(error):
        app.logger.error("Database error", exc_info=error)
        return show_error(503, "The database is not available. Nothing was saved.")

    @app.cli.command("init-db")
    def init_db_command():
        """Create the database and tables."""
        db.init_db(app.config)
        click.echo("Database is ready.")

    @app.cli.command("seed")
    def seed_command():
        """Add sample products and sales to an empty database."""
        conn = db.get_db()
        click.echo(seed.run(conn))

    return app
