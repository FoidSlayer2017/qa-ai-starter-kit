"""Automated SQL QA Data-Integrity Suite (SQLite, stdlib only).

Demonstrates practical SQL skills expected for Junior QA Automation roles:
JOIN, LEFT JOIN orphan detection, GROUP BY / HAVING duplicates, boundary checks,
and financial reconciliation between orders and order_items.
"""

from __future__ import annotations

import sqlite3
import unittest


def create_seeded_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        PRAGMA foreign_keys = ON;

        CREATE TABLE users (
            id INTEGER PRIMARY KEY,
            email TEXT NOT NULL UNIQUE,
            full_name TEXT NOT NULL,
            city TEXT NOT NULL
        );

        CREATE TABLE products (
            id INTEGER PRIMARY KEY,
            sku TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            price_kzt INTEGER NOT NULL,
            stock INTEGER NOT NULL
        );

        CREATE TABLE orders (
            id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL,
            status TEXT NOT NULL,
            total_kzt INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(id)
        );

        CREATE TABLE order_items (
            id INTEGER PRIMARY KEY,
            order_id INTEGER NOT NULL,
            product_id INTEGER NOT NULL,
            quantity INTEGER NOT NULL,
            unit_price_kzt INTEGER NOT NULL,
            FOREIGN KEY (order_id) REFERENCES orders(id),
            FOREIGN KEY (product_id) REFERENCES products(id)
        );

        INSERT INTO users (id, email, full_name, city) VALUES
            (1, 'aidos@example.kz', 'Aidos N.', 'Almaty'),
            (2, 'dana@example.kz', 'Dana K.', 'Astana'),
            (3, 'timur@example.kz', 'Timur B.', 'Almaty');

        INSERT INTO products (id, sku, name, price_kzt, stock) VALUES
            (10, 'KB-01', 'Mechanical Keyboard', 25000, 12),
            (20, 'HB-07', 'USB-C Hub 7-in-1', 14500, 20),
            (30, 'MS-PRO', 'Wireless Mouse Pro', 18000, 8),
            (40, 'ST-AL', 'Laptop Stand', 12000, 15);

        INSERT INTO orders (id, user_id, status, total_kzt, created_at) VALUES
            (100, 1, 'confirmed', 54000, '2026-12-20 10:15:00'),
            (101, 2, 'confirmed', 25000, '2026-12-21 14:30:00'),
            (102, 1, 'cancelled', 12000, '2026-12-22 18:05:00');

        INSERT INTO order_items (id, order_id, product_id, quantity, unit_price_kzt) VALUES
            (1, 100, 20, 2, 14500),
            (2, 100, 10, 1, 25000),
            (3, 101, 10, 1, 25000),
            (4, 102, 40, 1, 12000);
        """
    )
    return conn


class TestSQLDataIntegrity(unittest.TestCase):
    def setUp(self) -> None:
        self.conn = create_seeded_db()

    def tearDown(self) -> None:
        self.conn.close()

    def test_no_duplicate_user_emails_case_insensitive(self) -> None:
        rows = self.conn.execute(
            """
            SELECT LOWER(email) AS normalized, COUNT(*) AS cnt
            FROM users
            GROUP BY LOWER(email)
            HAVING COUNT(*) > 1
            """
        ).fetchall()
        self.assertEqual(len(rows), 0, f"Duplicate emails found: {[dict(r) for r in rows]}")

    def test_no_negative_prices_or_stock(self) -> None:
        rows = self.conn.execute(
            "SELECT id, sku, price_kzt, stock FROM products WHERE price_kzt <= 0 OR stock < 0"
        ).fetchall()
        self.assertEqual(len(rows), 0, f"Invalid product rows: {[dict(r) for r in rows]}")

    def test_order_totals_match_sum_of_order_items(self) -> None:
        mismatches = self.conn.execute(
            """
            SELECT o.id, o.total_kzt AS stored_total,
                   COALESCE(SUM(oi.quantity * oi.unit_price_kzt), 0) AS computed_total
            FROM orders o
            LEFT JOIN order_items oi ON oi.order_id = o.id
            GROUP BY o.id, o.total_kzt
            HAVING stored_total != computed_total
            """
        ).fetchall()
        self.assertEqual(len(mismatches), 0, f"Order total mismatches: {[dict(r) for r in mismatches]}")

    def test_no_orphan_order_items_without_order(self) -> None:
        orphans = self.conn.execute(
            """
            SELECT oi.id
            FROM order_items oi
            LEFT JOIN orders o ON o.id = oi.order_id
            WHERE o.id IS NULL
            """
        ).fetchall()
        self.assertEqual(len(orphans), 0)

    def test_all_order_items_have_positive_quantity(self) -> None:
        bad = self.conn.execute(
            "SELECT id, quantity FROM order_items WHERE quantity <= 0"
        ).fetchall()
        self.assertEqual(len(bad), 0)

    def test_confirmed_order_status_domain_check(self) -> None:
        bad = self.conn.execute(
            """
            SELECT id, status FROM orders
            WHERE status NOT IN ('pending', 'confirmed', 'shipped', 'cancelled')
            """
        ).fetchall()
        self.assertEqual(len(bad), 0)

    def test_revenue_by_city_aggregation(self) -> None:
        rows = self.conn.execute(
            """
            SELECT u.city, SUM(o.total_kzt) AS city_revenue
            FROM orders o
            INNER JOIN users u ON u.id = o.user_id
            WHERE o.status = 'confirmed'
            GROUP BY u.city
            ORDER BY city_revenue DESC
            """
        ).fetchall()
        result = {r["city"]: r["city_revenue"] for r in rows}
        self.assertEqual(result, {"Almaty": 54000, "Astana": 25000})

    def test_unit_price_matches_catalog_price(self) -> None:
        drifts = self.conn.execute(
            """
            SELECT oi.id, oi.unit_price_kzt, p.price_kzt
            FROM order_items oi
            INNER JOIN products p ON p.id = oi.product_id
            WHERE oi.unit_price_kzt != p.price_kzt
            """
        ).fetchall()
        self.assertEqual(len(drifts), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
