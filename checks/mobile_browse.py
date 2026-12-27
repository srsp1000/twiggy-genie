import os
import shutil

from playwright.sync_api import expect, sync_playwright

with sync_playwright() as pw:
    browser = pw.chromium.launch(
        executable_path=os.getenv("CHROME_PATH") or shutil.which("chromium")
    )
    page = browser.new_page(viewport={"width": 390, "height": 844})
    page.set_default_timeout(15000)
    page.goto(os.environ["BASE_URL"])
    page.wait_for_selector(".empty", state="attached")
    page.click("#location")
    page.select_option("[name=city]", "Hyderabad")
    page.fill("[name=budget]", "6000")
    page.click("#profile button.primary")
    page.wait_for_selector("dialog", state="hidden")

    def send(t):
        page.fill("textarea", t)
        page.press("textarea", "Enter")
        page.wait_for_selector("#send:enabled")

    send("spicy")
    first = page.locator(".picker").last
    expect(first.locator(".choice")).to_have_count(5)
    ids = set()
    for n in range(5):
        batch = first.locator(".choice").evaluate_all(
            "rows=>rows.map(row=>row.dataset.dish)"
        )
        assert not ids.intersection(batch)
        ids.update(batch)
        if n != 4:
            page.click('[data-prompt="Show more options"]')
            page.wait_for_selector("#send:enabled")
    assert len(ids) == 23
    print("Hyderabad 23/23 across five pages", flush=True)
    send("other than biryanin")
    expect(first).not_to_contain_text("Biryani")
    expect(page.locator("#mobilecart b")).to_have_text("0")
    page.locator(".choice button").first.click()
    page.wait_for_selector("#send:enabled")
    expect(page.locator("#mobilecart b")).to_have_text("1")
    page.click('[data-prompt="No"]')
    page.wait_for_selector("#send:enabled")
    page.click("#mobilecart")
    page.click("[data-action=clear]")
    expect(page.locator("#mobilecart b")).to_have_text("0")
    print("Live mobile selection, decline and clear passed", flush=True)
