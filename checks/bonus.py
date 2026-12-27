"""Exercise real MP3 playback, simulated recognition and two separate browsers."""

import os
import shutil

from playwright.sync_api import expect, sync_playwright

BASE = os.getenv("BASE_URL", "http://127.0.0.1:3000")

with sync_playwright() as engine:
    browser = engine.chromium.launch(
        executable_path=os.getenv("CHROME_PATH") or shutil.which("chromium")
    )
    host = browser.new_page(viewport={"width": 1300, "height": 820})
    host.set_default_timeout(20000)
    errors = []
    host.on("pageerror", lambda e: errors.append(str(e)))
    # No microphone in CI. Supply the browser's transcript event only.
    host.add_init_script("""
        window.SpeechRecognition = class {
          start(){ this.onresult({results:[[{transcript:"get me dosa"}]]}); this.onend(); }
        };
        function recordPlayback(url){
          document.documentElement.dataset.played = url;
        }
        window.addEventListener("playing", e=>recordPlayback(e.target.src), true);
        const NativeAudio=window.Audio;
        window.Audio=function(url){
          const audio=new NativeAudio(url);
          audio.onplaying=()=>recordPlayback(audio.src);
          return audio;
        };
    """)
    host.goto(BASE)
    host.wait_for_selector(".empty")
    host.click("#location")
    host.fill('[name="budget"]', "6000")
    host.click("#profile button.primary")
    host.wait_for_selector("dialog", state="hidden")
    host.click("#voice")
    expect(host.locator("textarea")).to_have_value("get me dosa")
    expect(host.locator("#count")).to_have_text("0")
    host.click("#send")
    host.wait_for_selector("#send:enabled")
    host.wait_for_selector('html[data-played$="preview.mp3"]', state="attached")
    expect(host.locator("#count")).to_have_text("1")
    host.click("[data-action=invite]")
    link = host.input_value("#groupLink")
    assert "#group=" in link
    guest = browser.new_page(viewport={"width": 390, "height": 844})
    guest.set_default_timeout(20000)
    guest.on("pageerror", lambda e: errors.append(str(e)))
    guest.goto(link)
    guest.locator("[data-action=join]").first.click()
    expect(guest.locator("dialog")).to_contain_text("Added to the host", timeout=12000)
    expect(host.locator("#count")).to_have_text("2", timeout=12000)
    expect(host.locator('[data-prompt="Yes"]')).to_have_count(0)
    expect(guest.locator("#mobilecart b")).to_have_text("0")
    host.click("[data-action=revoke]")
    host.wait_for_selector("dialog", state="hidden")
    guest.click("[data-action=refresh]")
    expect(guest.locator("dialog")).to_contain_text("expired or closed")
    host.fill("textarea", "mumbai")
    host.press("textarea", "Enter")
    host.click("[data-city=Mumbai]")
    expect(host.locator("[name=city]")).to_have_value("Mumbai")
    expect(host.locator("[name=address]")).to_have_value("")
    assert not errors, errors
    print(
        "Voice prompt, host and guest, cart push, stale approval removal, revocation and city selector passed"
    )
    browser.close()
