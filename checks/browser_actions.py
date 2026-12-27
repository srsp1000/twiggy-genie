"""Run from the repo root against a test instance with STEP_SECONDS=3."""

import os
import secrets
import shutil

from playwright.sync_api import expect, sync_playwright

BASE = os.getenv("BASE_URL", "http://127.0.0.1:3000")
with sync_playwright() as engine:
    browser = engine.chromium.launch(
        executable_path=os.getenv("CHROME_PATH") or shutil.which("chromium")
    )
    errors = []

    def new():
        p = browser.new_page(viewport={"width": 1360, "height": 840})
        p.on("pageerror", lambda err: errors.append(str(err)))
        p.set_default_timeout(12000)
        p.goto(BASE)
        p.wait_for_selector(".empty")
        return p

    def done():
        p.wait_for_selector("#send:enabled")

    def send(text):
        p.fill("textarea", text)
        p.press("textarea", "Enter")
        done()

    def click(selector):
        p.locator(selector).first.click()
        done()

    def count(n):
        expect(p.locator("#count")).to_have_text(str(n))

    def profile(city="Hyderabad", budget=6000):
        p.click("#location")
        p.select_option("[name=city]", city)
        p.fill("[name=budget]", str(budget))
        p.click("#profile button.primary")
        p.wait_for_selector("dialog", state="hidden")
        expect(p.locator("#location")).to_contain_text(city)

    for i in [1, 2, 3]:
        p = new()
        click(f".suggestions button:nth-child({i})")
        p.wait_for_selector(".choice button")
        count(0)
        p.close()
    print("All three home cards open read-only options", flush=True)
    p = new()
    profile()
    send("give some suggestoins")
    send("spicy")
    current = p.locator(".picker").last
    expect(current.locator(".choice")).to_have_count(5)
    count(0)
    first = current.locator(".choice").first.get_attribute("data-dish")
    for width in (320, 360, 390, 768, 1024, 1360):
        p.set_viewport_size({"width": width, "height": 840})
        p.wait_for_timeout(200)
        assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")
        assert p.evaluate(
            "document.querySelector('#account').getBoundingClientRect().right<=innerWidth"
        )
        assert current.evaluate("el=>el.scrollWidth<=el.clientWidth")
    if os.getenv("CAPTURE"):
        p.screenshot(path=os.environ["CAPTURE"])
    click('[data-prompt="Show more options"]')
    assert not current.locator('[data-dish="' + first + '"]').count()
    click('[data-prompt="First page"]')
    assert current.locator(".choice").first.get_attribute("data-dish") == first
    send("is there any thing else")
    send("other than biryanin")
    expect(current).not_to_contain_text("Biryani")
    send("spicy")
    count(0)
    expect(current).not_to_contain_text("Biryani")
    click('[data-prompt="Browse all"]')
    send("spicy")
    p.locator(".trace summary").last.click()
    expect(p.locator(".trace").last).to_contain_text("Search restaurants")
    send("yes")
    count(0)
    click(".choice button")
    count(1)
    expect(p.locator("#cart")).to_contain_text("Veg Dum Biryani")
    click('[data-prompt="No"]')
    count(1)
    send("other than biryanin")
    click(".choice button")
    click('[data-prompt="No"]')
    expect(p.locator("#cart")).to_contain_text("Veg Dum Biryani")
    send("spicy")
    click(".choice button")
    click('[data-prompt="Replace cart"]')
    expect(p.locator("#cart")).to_contain_text("Dosa")
    count(1)
    print(
        "Input, trace, 6 widths, pagination, exclusions, add, decline and switch passed",
        flush=True,
    )
    click('[aria-label="Increase"]')
    count(2)
    click('[aria-label="Decrease"]')
    count(1)
    click('[aria-label="Decrease"]')
    count(0)
    p.set_viewport_size({"width": 390, "height": 844})
    p.click("#mobilecart")
    p.click('[data-action="closecart"]')
    send("show spicy")
    click(".choice button")
    p.click("#mobilecart")
    click('[data-action="clear"]')
    count(0)
    p.click('[data-action="closecart"]')
    p.click('[aria-label="Edit food preferences"]')
    p.select_option("[name=city]", "Bengaluru")
    p.select_option("[name=diet]", "jain")
    p.check("[value=peanut]")
    p.fill("[name=address]", "Test Road")
    p.click("#profile summary")
    p.fill("[name=lat]", "12.9716")
    p.fill("[name=lng]", "77.5946")
    p.click("#profile button.primary")
    p.wait_for_selector("dialog", state="hidden")
    p.click("#mobilecart")
    expect(p.locator("#prefs")).to_contain_text("Jain")
    expect(p.locator("#prefs")).to_contain_text("No peanut")
    p.click("#prefs button")
    p.select_option("[name=diet]", "veg")
    p.click("#profile button.primary")
    p.wait_for_selector("dialog", state="hidden")
    p.click('[data-action="closecart"]')
    p.set_viewport_size({"width": 1360, "height": 840})
    print(
        "Cart quantity, deletion, drawer, clear cart and profile controls passed",
        flush=True,
    )
    send("order 8 masala dosas")
    count(8)
    click('[data-prompt="Review order"]')
    click('[data-prompt="Yes"]')
    expect(p.locator(".actions")).to_contain_text("confirm amount")
    click('[data-prompt="Yes"]')
    count(0)
    click('#thread [data-action="orders"]')
    click('dialog [data-prompt^="Cancel order"]')
    expect(p.locator("#thread")).to_contain_text("Cancelled")
    p.click("#orders")
    expect(p.locator("dialog")).to_contain_text("Cancelled")
    p.click("#close")
    send("order dosa")
    click('[data-prompt="Yes"]')
    for stage in ("Accepted", "Preparing", "Out for delivery", "Delivered"):
        expect(p.locator("#thread")).to_contain_text(stage, timeout=30000)
    send("my usual")
    count(1)
    click('[data-action="clear"]')
    count(0)
    print(
        "Review, double approval, orders, cancel, pushed status and usual passed",
        flush=True,
    )
    p.click(".brand")
    p.wait_for_selector(".empty")
    p.click("#account")
    p.click('[data-action="signup"]')
    p.click('dialog [data-action="account"]')
    p.click('[data-action="signup"]')
    mail = "test-" + secrets.token_hex(6) + "@example.org"
    password = secrets.token_urlsafe(18)
    p.fill("[name=email]", mail)
    p.fill("[name=password]", password)
    p.click("#signup button.primary")
    expect(p.locator("#account")).to_have_text("T")
    p.click("#account")
    expect(p.locator("dialog")).to_contain_text(mail)
    p.click('dialog [data-action="profile"]')
    expect(p.locator("[name=address]")).to_have_value("Test Road")
    p.click("#close")
    p.click("#account")
    p.click('[data-action="logout"]')
    p.wait_for_selector("#account svg")
    p.wait_for_selector(".empty")
    p.click("#account")
    p.fill("[name=email]", mail)
    p.fill("[name=password]", password)
    p.click("#login button.primary")
    expect(p.locator("#account")).to_have_text("T")
    assert not errors, errors
    print(
        "Navigation, signup, account preferences, logout and login passed", flush=True
    )
    browser.close()
