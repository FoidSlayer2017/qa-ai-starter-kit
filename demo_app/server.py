"""Self-contained mini-shop REST API + HTML storefront for QA automation demos.

Run normally:
    python demo_app/server.py

Run with intentional defects for AI bug-report generation:
    python demo_app/server.py --bug-mode
"""

from __future__ import annotations

import argparse
import json
import os
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlparse


PRODUCTS: dict[int, dict[str, Any]] = {
    1: {"id": 1, "name": "Mechanical Keyboard", "price_kzt": 25000, "stock": 10},
    2: {"id": 2, "name": "USB-C Hub 7-in-1", "price_kzt": 14500, "stock": 25},
    3: {"id": 3, "name": "Laptop Stand Aluminum", "price_kzt": 12000, "stock": 15},
    4: {"id": 4, "name": "Wireless Mouse Pro", "price_kzt": 18000, "stock": 8},
}


INDEX_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>Demo Shop — QA AI Starter Kit</title>
  <style>
    body { font-family: Segoe UI, sans-serif; background: #0f172a; color: #f8fafc; margin: 0; padding: 32px; }
    h1 { color: #38bdf8; }
    .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 16px; margin-top: 24px; }
    .card { background: #1e293b; border: 1px solid #334155; border-radius: 12px; padding: 16px; }
    .price { color: #4ade80; font-weight: 700; margin: 8px 0; }
    button { background: #38bdf8; color: #0f172a; border: 0; border-radius: 8px; padding: 8px 14px; font-weight: 600; cursor: pointer; }
    #status { margin-top: 20px; color: #cbd5e1; }
  </style>
</head>
<body>
  <h1>Demo Tech Shop</h1>
  <p>Minimal storefront built for automated UI (Playwright) and REST API testing.</p>
  <div id="products" class="grid"></div>
  <div id="status">Cart items: 0</div>
  <script>
    async function loadProducts() {
      const res = await fetch('/api/products');
      const data = await res.json();
      const box = document.getElementById('products');
      box.innerHTML = data.items.map(p => `
        <div class="card" data-product-id="${p.id}">
          <h3>${p.name}</h3>
          <div class="price">${p.price_kzt.toLocaleString()} KZT</div>
          <div>Stock: ${p.stock}</div>
          <button onclick="addToCart(${p.id})">Add to cart</button>
        </div>
      `).join('');
    }
    async function addToCart(productId) {
      const res = await fetch('/api/cart', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({session_id: 'browser-demo', product_id: productId, quantity: 1})
      });
      const data = await res.json();
      document.getElementById('status').textContent = 'Cart items: ' + (data.total_items || 0);
    }
    loadProducts();
  </script>
</body>
</html>
"""


class ShopState:
    """Thread-safe in-memory store for carts and orders."""

    def __init__(self, bug_mode: bool = False) -> None:
        self.bug_mode = bug_mode
        self.lock = threading.Lock()
        self.carts: dict[str, dict[int, int]] = {}
        self.orders: dict[str, dict[str, Any]] = {}
        self.used_idempotency_keys: dict[str, dict[str, Any]] = {}

    def reset(self) -> None:
        with self.lock:
            self.carts.clear()
            self.orders.clear()
            self.used_idempotency_keys.clear()


def make_handler(state: ShopState) -> type[BaseHTTPRequestHandler]:
    class ShopHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            # Silence default stderr access logs during tests.
            return

        def _send_json(self, status: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self) -> tuple[dict[str, Any] | None, str | None]:
            raw_len = self.headers.get("Content-Length", "0")
            try:
                length = int(raw_len)
            except ValueError:
                return None, "Invalid Content-Length header"
            raw = self.rfile.read(length) if length > 0 else b""
            if not raw:
                return {}, None
            try:
                data = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return None, "Malformed JSON payload"
            if not isinstance(data, dict):
                return None, "JSON root must be an object"
            return data, None

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/":
                body = INDEX_HTML.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if path == "/health":
                self._send_json(200, {"status": "ok", "bug_mode": state.bug_mode})
                return

            if path == "/api/products":
                self._send_json(200, {"items": list(PRODUCTS.values()), "count": len(PRODUCTS)})
                return

            if path.startswith("/api/products/"):
                pid_raw = path.rsplit("/", 1)[-1]
                if not pid_raw.isdigit():
                    self._send_json(400, {"error": "Product id must be a positive integer"})
                    return
                product = PRODUCTS.get(int(pid_raw))
                if not product:
                    self._send_json(404, {"error": "Product not found"})
                    return
                self._send_json(200, product)
                return

            if path.startswith("/api/cart/"):
                session_id = path.rsplit("/", 1)[-1].strip()
                with state.lock:
                    cart = dict(state.carts.get(session_id, {}))
                items = []
                total_kzt = 0
                for pid, qty in cart.items():
                    prod = PRODUCTS[pid]
                    line_total = prod["price_kzt"] * qty
                    total_kzt += line_total
                    items.append({"product_id": pid, "name": prod["name"], "quantity": qty, "line_total_kzt": line_total})
                self._send_json(200, {"session_id": session_id, "items": items, "total_items": sum(cart.values()), "total_kzt": total_kzt})
                return

            self._send_json(404, {"error": "Not found"})

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path

            payload, err = self._read_json()
            if err is not None:
                self._send_json(400, {"error": err})
                return
            assert payload is not None

            if path == "/api/cart":
                self._handle_add_to_cart(payload)
                return

            if path == "/api/checkout":
                self._handle_checkout(payload)
                return

            self._send_json(404, {"error": "Not found"})

        def _handle_add_to_cart(self, payload: dict[str, Any]) -> None:
            session_id = payload.get("session_id")
            product_id = payload.get("product_id")
            quantity = payload.get("quantity", 1)

            if state.bug_mode:
                # Intentional Defect #1: missing type/value guard crashes on missing product_id
                if product_id is None:
                    self._send_json(500, {"error": "InternalServerError: TypeError int() argument must be a string, not NoneType"})
                    return
                # Intentional Defect #2: accepts negative / zero quantities!
                pid = int(product_id)
                qty = int(quantity)
                if pid not in PRODUCTS:
                    self._send_json(404, {"error": "Product not found"})
                    return
                with state.lock:
                    cart = state.carts.setdefault(str(session_id or "default"), {})
                    cart[pid] = cart.get(pid, 0) + qty
                    total_items = sum(cart.values())
                    total_kzt = sum(PRODUCTS[k]["price_kzt"] * v for k, v in cart.items())
                self._send_json(201, {"session_id": session_id, "total_items": total_items, "total_kzt": total_kzt})
                return

            # Fixed / expected behavior
            if not isinstance(session_id, str) or not session_id.strip():
                self._send_json(400, {"error": "session_id is required and must be a non-empty string"})
                return
            if not isinstance(product_id, int) or isinstance(product_id, bool) or product_id not in PRODUCTS:
                self._send_json(404 if isinstance(product_id, int) else 400, {"error": "Valid product_id is required"})
                return
            if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity <= 0:
                self._send_json(400, {"error": "quantity must be a positive integer"})
                return

            product = PRODUCTS[product_id]
            with state.lock:
                cart = state.carts.setdefault(session_id.strip(), {})
                new_qty = cart.get(product_id, 0) + quantity
                if new_qty > product["stock"]:
                    self._send_json(409, {"error": f"Insufficient stock. Available: {product['stock']}"})
                    return
                cart[product_id] = new_qty
                total_items = sum(cart.values())
                total_kzt = sum(PRODUCTS[k]["price_kzt"] * v for k, v in cart.items())

            self._send_json(201, {"session_id": session_id.strip(), "total_items": total_items, "total_kzt": total_kzt})

        def _handle_checkout(self, payload: dict[str, Any]) -> None:
            session_id = payload.get("session_id")
            if not isinstance(session_id, str) or not session_id.strip():
                self._send_json(400, {"error": "session_id is required"})
                return
            session_id = session_id.strip()
            idempotency_key = self.headers.get("Idempotency-Key", "").strip()

            with state.lock:
                if idempotency_key and idempotency_key in state.used_idempotency_keys:
                    self._send_json(200, state.used_idempotency_keys[idempotency_key])
                    return

                cart = state.carts.get(session_id)
                if not cart:
                    self._send_json(400, {"error": "Cart is empty"})
                    return

                total_kzt = sum(PRODUCTS[pid]["price_kzt"] * qty for pid, qty in cart.items())
                if state.bug_mode:
                    # Intentional Defect #3: double-charges delivery fee silently on checkout
                    total_kzt += 2500

                order = {
                    "order_id": str(uuid.uuid4())[:8],
                    "session_id": session_id,
                    "status": "confirmed",
                    "items_count": sum(cart.values()),
                    "total_kzt": total_kzt,
                }
                state.orders[order["order_id"]] = order
                if idempotency_key:
                    state.used_idempotency_keys[idempotency_key] = order
                state.carts.pop(session_id, None)

            self._send_json(201, order)

    return ShopHandler


def create_server(host: str = "127.0.0.1", port: int = 0, bug_mode: bool = False) -> tuple[ThreadingHTTPServer, ShopState]:
    state = ShopState(bug_mode=bug_mode)
    server = ThreadingHTTPServer((host, port), make_handler(state))
    return server, state


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Demo Shop API server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--bug-mode", action="store_true", help="Enable intentional QA defects")
    args = parser.parse_args()

    bug_mode = args.bug_mode or os.getenv("BUG_MODE", "0") == "1"
    server, _ = create_server(args.host, args.port, bug_mode=bug_mode)
    print(f"Demo Shop running at http://{args.host}:{server.server_port} (bug_mode={bug_mode})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
