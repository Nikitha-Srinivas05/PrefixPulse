"""Browser checks. Skipped unless Playwright and its Chromium are installed."""
import socket, threading, time
import pytest
sync = pytest.importorskip("playwright.sync_api")
import uvicorn
from dashboard.app import app


def test_every_section_filters_and_render_time():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)
    try:
        with sync.sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 390, "height": 800})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            base = f"http://127.0.0.1:{port}/"
            page.goto(base + "#transmissions")
            page.click("[data-a=step]")
            page.wait_for_selector("#tx button")
            page.fill("#to", "0")
            page.wait_for_selector("#tx button", state="detached")
            page.fill("#to", "")
            page.click("#tx button >> nth=0")
            page.wait_for_selector("#life table")
            page.click("#menu")
            page.click("#nav button >> text=Devices")
            page.wait_for_selector("#devtl table")
            for tab in "overview network devices transmissions gateway windows prefix security reliability experiments".split():
                page.goto(base + "#" + tab)
                assert page.locator("main>section:visible").count() >= 1
            page.goto(base + "#network")
            page.click("#zin")
            assert page.get_attribute("#net", "viewBox") != "0 0 600 340"
            page.click("#zfit")
            page.click("#gw")
            page.wait_for_selector("#gwd table")
            assert not errors
            browser.close()
    finally:
        server.should_exit = True
        thread.join(5)


def test_controls_filters_errors_layout_and_reconnect():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]

    def start():
        server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="error"))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        while not server.started:
            time.sleep(0.05)
        return server, thread

    server, thread = start()
    try:
        with sync.sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()
            base = f"http://127.0.0.1:{port}/"
            messages = []
            page.on("dialog", lambda d: (messages.append(d.message), d.accept()))
            page.goto(base + "#transmissions")
            page.click("text=Reset with these settings")
            page.wait_for_selector("text=Nothing yet >> visible=true")
            page.click("[data-a=start]")
            page.wait_for_selector("#tx button")
            page.click("[data-a=pause]")
            page.select_option("[aria-label=Device]", "2")
            page.wait_for_timeout(300)
            assert set(page.locator("#tx td[data-l=Sensor]").all_inner_texts()) <= {"2"}
            page.fill("input[type=number] >> nth=0", "1")
            page.click("text=Reset with these settings")
            page.wait_for_timeout(500)
            assert messages
            for width in (390, 800, 1280):
                page.set_viewport_size({"width": width, "height": 800})
                for tab in ("overview", "network", "devices", "experiments"):
                    page.goto(base + "#" + tab)
                    assert page.evaluate("document.documentElement.scrollWidth") <= width, (width, tab)
            server.should_exit = True
            thread.join(10)
            page.wait_for_selector("text=reconnecting")
            server, thread = start()
            page.wait_for_selector("text=connected")
            browser.close()
    finally:
        server.should_exit = True
        thread.join(10)
