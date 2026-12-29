"""Automated REST API test suite for Demo Shop (stdlib unittest only).

Runs the server on an ephemeral localhost port inside the same process.
Set environment variable BUG_MODE=1 to verify defect detection.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from demo_app.server import PRODUCTS, create_server  # noqa: E402


class TestDemoShopAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.bug_mode = os.getenv("BUG_MODE", "0") == "1"
        cls.server, cls.state = create_server(host="127.0.0.1", port=0, bug_mode=cls.bug_mode)
        cls.base_url = f"http://127.0.0.1:{cls.server.server_port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def setUp(self) -> None:
        self.state.reset()

    def _request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | str | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, Any], float]:
        url = f"{self.base_url}{path}"
        req_headers = dict(headers or {})
        data: bytes | None = None
        if isinstance(body, dict):
            data = json.dumps(body).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json")
        elif isinstance(body, str):
            data = body.encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json")

        req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
        start = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                elapsed_ms = (time.perf_counter() - start) * 1000
                raw = resp.read().decode("utf-8")
                return resp.status, json.loads(raw), elapsed_ms
        except urllib.error.HTTPError as err:
            elapsed_ms = (time.perf_counter() - start) * 1000
            raw = err.read().decode("utf-8")
            return err.code, json.loads(raw), elapsed_ms

    def test_health_endpoint(self) -> None:
        status, data, latency_ms = self._request("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(data["status"], "ok")
        self.assertLess(latency_ms, 500, "Health endpoint should respond under 500ms")

    def test_list_products_schema(self) -> None:
        status, data, _ = self._request("GET", "/api/products")
        self.assertEqual(status, 200)
        self.assertEqual(data["count"], len(PRODUCTS))
        required_keys = {"id", "name", "price_kzt", "stock"}
        for item in data["items"]:
            self.assertTrue(required_keys.issubset(item.keys()))
            self.assertGreater(item["price_kzt"], 0)
            self.assertGreaterEqual(item["stock"], 0)

    def test_get_single_product_found(self) -> None:
        status, data, _ = self._request("GET", "/api/products/1")
        self.assertEqual(status, 200)
        self.assertEqual(data["id"], 1)
        self.assertEqual(data["name"], PRODUCTS[1]["name"])

    def test_get_single_product_not_found(self) -> None:
        status, data, _ = self._request("GET", "/api/products/9999")
        self.assertEqual(status, 404)
        self.assertIn("error", data)

    def test_get_single_product_invalid_id(self) -> None:
        status, data, _ = self._request("GET", "/api/products/abc")
        self.assertEqual(status, 400)
        self.assertIn("error", data)

    def test_add_to_cart_happy_path(self) -> None:
        status, data, _ = self._request(
            "POST",
            "/api/cart",
            {"session_id": "s-happy", "product_id": 1, "quantity": 2},
        )
        self.assertEqual(status, 201)
        self.assertEqual(data["total_items"], 2)
        self.assertEqual(data["total_kzt"], PRODUCTS[1]["price_kzt"] * 2)

    def test_add_to_cart_rejects_negative_quantity(self) -> None:
        status, data, _ = self._request(
            "POST",
            "/api/cart",
            {"session_id": "s-neg", "product_id": 2, "quantity": -3},
        )
        self.assertEqual(status, 400, f"Negative quantity must return HTTP 400, got {status}: {data}")
        self.assertIn("error", data)

    def test_add_to_cart_missing_product_id_returns_400_not_500(self) -> None:
        status, data, _ = self._request(
            "POST",
            "/api/cart",
            {"session_id": "s-missing", "quantity": 1},
        )
        self.assertEqual(status, 400, f"Missing product_id must return HTTP 400, got {status}: {data}")
        self.assertIn("error", data)

    def test_add_to_cart_exceeds_stock(self) -> None:
        status, data, _ = self._request(
            "POST",
            "/api/cart",
            {"session_id": "s-stock", "product_id": 4, "quantity": 999},
        )
        self.assertEqual(status, 409)
        self.assertIn("Insufficient stock", data["error"])

    def test_add_to_cart_malformed_json(self) -> None:
        status, data, _ = self._request("POST", "/api/cart", "{bad-json")
        self.assertEqual(status, 400)
        self.assertIn("Malformed JSON", data["error"])

    def test_checkout_total_matches_cart_exact(self) -> None:
        self._request("POST", "/api/cart", {"session_id": "s-pay", "product_id": 2, "quantity": 2})
        status, order, _ = self._request("POST", "/api/checkout", {"session_id": "s-pay"})
        expected = PRODUCTS[2]["price_kzt"] * 2
        self.assertEqual(status, 201)
        self.assertEqual(order["status"], "confirmed")
        self.assertEqual(
            order["total_kzt"],
            expected,
            f"Checkout total mismatch: expected {expected} KZT, got {order['total_kzt']} KZT",
        )

    def test_checkout_idempotency_key_prevents_duplicate_order(self) -> None:
        self._request("POST", "/api/cart", {"session_id": "s-idem", "product_id": 3, "quantity": 1})
        headers = {"Idempotency-Key": "idem-abc-123"}
        status1, order1, _ = self._request("POST", "/api/checkout", {"session_id": "s-idem"}, headers=headers)
        status2, order2, _ = self._request("POST", "/api/checkout", {"session_id": "s-idem"}, headers=headers)
        self.assertEqual(status1, 201)
        self.assertEqual(status2, 200)
        self.assertEqual(order1["order_id"], order2["order_id"])

    def test_checkout_empty_cart_returns_400(self) -> None:
        status, data, _ = self._request("POST", "/api/checkout", {"session_id": "s-empty"})
        self.assertEqual(status, 400)
        self.assertIn("empty", data["error"].lower())


if __name__ == "__main__":
    unittest.main(verbosity=2)
