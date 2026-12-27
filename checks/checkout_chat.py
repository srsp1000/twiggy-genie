"""Verify the visible ordering regression flow in an isolated browser context."""

import os
import shutil

from playwright.sync_api import expect, sync_playwright

with sync_playwright() as engine:
    browser = engine.chromium.launch(
        executable_path=os.getenv("CHROME_PATH") or shutil.which("chromium")
    )
    page = browser.new_page(viewport={"width": 1360, "height": 840})
    page.set_default_timeout(25000)
    page.goto(os.environ["BASE_URL"])
    page.wait_for_selector(".empty")

    def send(text):
        page.fill("textarea", text)
        page.press("textarea", "Enter")
        page.wait_for_selector("#send:enabled")

    send("I don't eat dairy, order paneer")
    expect(page.locator("#count")).to_have_text("0")
    expect(page.locator("#thread")).to_contain_text("I left paneer out")
    send("order 2 masala dosa and 1 gulab jamun")
    expect(page.locator("#thread")).to_contain_text("Which dish should I add first?")
    expect(page.locator("#count")).to_have_text("0")
    send("order a masala dosa")
    expect(page.locator("#count")).to_have_text("1")
    expect(page.locator("#cart")).to_contain_text("Masala Dosa")
    expect(page.locator('[data-prompt="Yes"]')).to_be_visible()
    send("ok")
    expect(page.locator("#count")).to_have_text("1")
    send("yes go ahead")
    expect(page.locator("#thread")).to_contain_text("Order placed!")
    expect(page.locator("#count")).to_have_text("0")
    send("cancel it")
    expect(page.locator("#thread")).to_contain_text("Cancelled")
    print(
        "Fresh browser passed allergy, multi-dish, preview, consent and cancellation checks."
    )
    browser.close()
