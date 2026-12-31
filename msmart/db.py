"""Database connections and schema setup."""
from pathlib import Path

import mysql.connector
from flask import current_app, g

SCHEMA = Path(__file__).with_name("schema.sql")


def connect(config, database=True):
    options = {
        "host": config["DB_HOST"],
        "port": int(config["DB_PORT"]),
        "user": config["DB_USER"],
        "password": config["DB_PASSWORD"],
        "charset": "utf8mb4",
        "autocommit": False,
    }
    if database:
        options["database"] = config["DB_NAME"]
    return mysql.connector.connect(**options)


def get_db():
    """Return this request's connection, opening it on first use."""
    if "db" not in g:
        g.db = connect(current_app.config)
    return g.db


def close_db(_error=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()  # uncommitted work is rolled back


def fetch_all(conn, sql, params=()):
    with conn.cursor(dictionary=True) as cursor:
        cursor.execute(sql, params)
        return cursor.fetchall()


def fetch_one(conn, sql, params=()):
    rows = fetch_all(conn, sql, params)
    return rows[0] if rows else None


def init_db(config):
    """Create the database if needed, then any missing tables."""
    name = config["DB_NAME"]
    if not name.replace("_", "").isalnum():
        raise ValueError("DB_NAME may only contain letters, digits and underscores")
    conn = connect(config, database=False)
    try:
        with conn.cursor() as cursor:
            cursor.execute(f"CREATE DATABASE IF NOT EXISTS `{name}` CHARACTER SET utf8mb4")
            cursor.execute(f"USE `{name}`")
            for statement in SCHEMA.read_text(encoding="utf-8").split(";"):
                if statement.strip():
                    cursor.execute(statement)
        conn.commit()
    finally:
        conn.close()
