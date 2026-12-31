"""The serverless routes used on GitHub Pages must match the server's."""
import json

from fastapi.testclient import TestClient

from dashboard import app, browser


def test_browser_routes_match_the_server():
    client = TestClient(app.app)
    reset = dict(action="reset", n=3, seed=1)
    client.post("/api/control", json=reset)
    browser.control(json.dumps(reset))
    for _ in range(5):
        client.post("/api/control", json={"action": "step"})
        browser.control('{"action": "step"}')
    for url in ("/api/history", "/api/prefix/1", "/api/device/2"):
        assert json.loads(browser.get(url)) == client.get(url).json()
    assert json.loads(browser.get("/api/snapshot"))["state"] == client.get("/api/snapshot").json()["state"]
    assert browser.control('{"action": "reset", "budget": 5}') is None
