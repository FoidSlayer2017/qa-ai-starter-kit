# Automated QA Bug Report

- **Generated:** 2026-12-29 23:02:01
- **Server Mode:** `BUG_MODE=1 (defect simulation)`
- **Total Tests:** 13 | **Passed:** 9 | **Failed/Errors:** 4

## Release Verdict: BLOCKED

Detected **4 defect(s)** requiring fix before deployment.

## Detailed Findings

### BUG-001: POST /api/cart allows ordering beyond available stock

| Field | Value |
|---|---|
| Severity | **High** |
| Priority | **P1** |
| Test Case | `test_add_to_cart_exceeds_stock` (FAILURE) |

**Steps to Reproduce**
1. Send `POST /api/cart` with `{"session_id": "s-stock", "product_id": 4, "quantity": 999}`.
2. Observe HTTP status code (product #4 only has stock=8).

**Expected Result:** HTTP 409 Conflict (`Insufficient stock`).

**Actual Result:** `AssertionError: 201 != 409`

**Root Cause Analysis:** Cart update skips inventory availability check against `product['stock']`.

**Suggested Fix:** Reject updates where `current_qty + quantity > product['stock']` with HTTP 409 Conflict.

**Quick Repro (`curl`)**
```bash
curl -i -X POST http://127.0.0.1:8080/api/cart -H 'Content-Type: application/json' -d '{"session_id":"s-stock","product_id":4,"quantity":999}'
```

### BUG-002: POST /api/cart returns HTTP 500 when product_id is missing

| Field | Value |
|---|---|
| Severity | **High** |
| Priority | **P1** |
| Test Case | `test_add_to_cart_missing_product_id_returns_400_not_500` (FAILURE) |

**Steps to Reproduce**
1. Send `POST /api/cart` with JSON `{"session_id": "s-missing", "quantity": 1}` (no `product_id`).
2. Observe unhandled server error response.

**Expected Result:** HTTP 400 Bad Request explaining that `product_id` is required.

**Actual Result:** `AssertionError: 500 != 400 : Missing product_id must return HTTP 400, got 500: {'error': 'InternalServerError: TypeError int() argument must be a string, not NoneType'}`

**Root Cause Analysis:** Handler passes `None` directly into integer conversion / lookup without checking presence and type first.

**Suggested Fix:** Add explicit schema guard for `product_id` before lookup and return HTTP 400 on missing or invalid fields.

**Quick Repro (`curl`)**
```bash
curl -i -X POST http://127.0.0.1:8080/api/cart -H 'Content-Type: application/json' -d '{"session_id":"s-missing","quantity":1}'
```

### BUG-003: POST /api/cart accepts negative item quantity

| Field | Value |
|---|---|
| Severity | **Critical** |
| Priority | **P0** |
| Test Case | `test_add_to_cart_rejects_negative_quantity` (FAILURE) |

**Steps to Reproduce**
1. Send `POST /api/cart` with JSON `{"session_id": "s-neg", "product_id": 2, "quantity": -3}`.
2. Inspect HTTP status code and returned `total_kzt`.

**Expected Result:** HTTP 400 Bad Request with clear validation error (`quantity must be a positive integer`).

**Actual Result:** `AssertionError: 201 != 400 : Negative quantity must return HTTP 400, got 201: {'session_id': 's-neg', 'total_items': -3, 'total_kzt': -43500}`

**Root Cause Analysis:** Missing lower-bound input validation on `quantity` in `_handle_add_to_cart` allows negative values to corrupt cart totals.

**Suggested Fix:** Validate `isinstance(quantity, int) and not isinstance(quantity, bool) and quantity > 0` before updating cart state.

**Quick Repro (`curl`)**
```bash
curl -i -X POST http://127.0.0.1:8080/api/cart -H 'Content-Type: application/json' -d '{"session_id":"s-neg","product_id":2,"quantity":-3}'
```

### BUG-004: POST /api/checkout overcharges customer by +2,500 KZT

| Field | Value |
|---|---|
| Severity | **Critical** |
| Priority | **P0** |
| Test Case | `test_checkout_total_matches_cart_exact` (FAILURE) |

**Steps to Reproduce**
1. Add 2x USB-C Hub (14,500 KZT each) to cart for session `s-pay`.
2. Send `POST /api/checkout` with `{"session_id": "s-pay"}`.
3. Compare `total_kzt` against expected 29,000 KZT.

**Expected Result:** `total_kzt` equals sum of cart line items (`29000` KZT).

**Actual Result:** `AssertionError: 31500 != 29000 : Checkout total mismatch: expected 29000 KZT, got 31500 KZT`

**Root Cause Analysis:** Checkout calculation injects an undocumented `+2500` KZT surcharge not reflected in cart preview or contract.

**Suggested Fix:** Remove silent surcharge or expose delivery fee explicitly in both cart preview and order schema.

**Quick Repro (`curl`)**
```bash
curl -i -X POST http://127.0.0.1:8080/api/checkout -H 'Content-Type: application/json' -d '{"session_id":"s-pay"}'
```

