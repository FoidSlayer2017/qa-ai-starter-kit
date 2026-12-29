"""Optional Playwright UI test template for the Demo Shop storefront.

To run after installing Playwright:
    pip install playwright pytest
    playwright install chromium
    python demo_app/server.py   # in terminal 1
    pytest playwright_template/test_ui_playwright.py   # in terminal 2
"""

from __future__ import annotations

import os

BASE_URL = os.getenv("SHOP_URL", "http://127.0.0.1:8080")


def test_storefront_renders_products_and_adds_to_cart() -> None:
    from playwright.sync_api import sync_playwright  # type: ignore[import-not-found]

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(BASE_URL, wait_until="networkidle")

        # Verify products loaded from /api/products
        cards = page.locator(".card")
        assert cards.count() == 4, f"Expected 4 product cards, got {cards.count()}"

        # Click first "Add to cart" button and verify status text updates
        cards.first.locator("button").click()
        status = page.locator("#status")
        status.wait_for(state="visible")
        assert "Cart items: 1" in status.inner_text()

        browser.close()
