import io
import json
import socket

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend import db
from backend.barcodes import EVEN, LEFT, PARITY, RIGHT, read_codes
from backend.extract import extract
from backend.inputs import detect, photo, valid_gtin
from backend.main import app, recent
from backend.match import match
from backend.net import Denied, Page, Transport, normalize, resolve, rules_allow


@pytest.mark.parametrize("code", ["96385074", "036000291452", "8901058900194", "08901058900194"])
def test_gtin(code):
    assert valid_gtin(code)
    assert detect(code).kind == "barcode"
    assert not valid_gtin(code[:-1] + str((int(code[-1]) + 1) % 10))


@pytest.mark.parametrize("value", ["00000000", "8901058900195", "1234567", "", "ftp://example.com/a"])
def test_invalid_input(value):
    with pytest.raises(ValueError):
        detect(value)


def test_detection():
    assert detect("example.in/p/37").url == "https://example.in/p/37"
    assert detect("Ninja Blast portable blender").kind == "name"
    assert detect("890 1058 900194").gtin == "8901058900194"
    item = detect("Peanut spread\nIngredients: peanuts, date powder")
    assert item.kind == "description" and item.query == "Peanut spread"
    assert detect("EAN 8901058900194").gtin == "8901058900194"


def test_invalid_image():
    with pytest.raises(ValueError):
        photo(b"not a photograph")


@pytest.mark.parametrize("code", ["96385074", "8901058900194", "0036000291452"])
def test_scanlines(code):
    # Encode GS1 symbols for deterministic decoder tests only. These are not live photographs.
    parity = PARITY[int(code[0])] if len(code) == 13 else "LLLL"
    parts = code[1:] if len(code) == 13 else code
    left = "".join((LEFT if p == "L" else EVEN)[int(c)] for p, c in zip(parity, parts))
    right = "".join(RIGHT[int(c)] for c in parts[len(parity):])
    bits = "0"*10 + "101" + left + "01010" + right + "101" + "0"*10
    image = Image.frombytes("L", (len(bits), 1), bytes(0 if x == "1" else 255 for x in bits))
    image = image.resize((len(bits)*3, 100), Image.Resampling.NEAREST)
    assert code in set(read_codes(image.rotate(90, expand=True)))
    assert code in set(read_codes(image.rotate(180)))
    buf = io.BytesIO()
    image.save(buf, "PNG")
    assert photo(buf.getvalue()).gtin == code


@pytest.mark.parametrize("url", [
    "http://localhost", "http://localhost.local", "https://0.0.0.0", "http://127.0.0.1/a",
    "http://169.254.169.254/latest", "http://168.63.129.16", "http://[::ffff:127.0.0.1]",
    "http://[::1]", "http://[fd00::1]", "http://[fe80::1%25eth0]", "https://10.0.0.1",
    "http://192.168.0.1", "http://100.64.0.1", "http://224.0.0.1", "https://[64:ff9b::7f00:1]",
    "https://a:b@example.com", "http://example.org:8000", "file:///tmp/x",
    "https://example.com\\@localhost", "https://example.com\n/x", "http://2130706433",
])
def test_blocked_destinations(url):
    with pytest.raises(ValueError):
        normalize(url)


def test_entire_dns_answer_must_be_public(monkeypatch):
    answers = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443))
               for ip in ("8.8.8.8", "127.0.0.1")]
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **kw: answers)
    with pytest.raises(Denied):
        resolve("example.org", 443)


def test_robots():
    policy = b"User-agent: *\nDisallow: /*?*\nAllow: /p?allowed$\nCrawl-delay: 2"
    assert rules_allow(policy, "/p?allowed") == (True, 2)
    assert rules_allow(policy, "/p?disallowed") == (False, 2)
    assert rules_allow(policy, "/p") == (True, 2)


def test_redirect_guard(monkeypatch):
    # Exercise only the transport control flow. No test impersonates a search provider.
    import http.client
    monkeypatch.setattr("backend.net.resolve", lambda *args: None)
    monkeypatch.setattr(http.client.HTTPSConnection, "request", lambda *args, **kwargs: None)

    class Redirect:
        status = 302
        dest = "http://example.org/downgrade"

        def getheader(self, name, default=None):
            return self.dest if name == "Location" else default

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    monkeypatch.setattr(http.client.HTTPSConnection, "getresponse", lambda *args: Redirect())
    client = Transport()
    assert "downgrade" in client.get("https://example.org/", mode="api").detail
    Redirect.dest = "https://127.0.0.1/"
    assert client.get("https://example.com/", mode="api").status == "blocked"
    Redirect.dest = "https://example.net/"
    assert "loop" in client.get("https://example.net/", mode="api").detail


def test_rate_limit():
    t = Transport()
    with pytest.raises(Denied):
        t.throttle("example.org", 15)
    t.cooldown("example.org", "600")
    with pytest.raises(Denied):
        t.throttle("example.org", 0)


def test_operator_search_does_not_allow_local_product_urls(monkeypatch):
    monkeypatch.setenv("SEARXNG_URL", "http://127.0.0.1:8080")
    client = Transport()
    assert client.get("http://127.0.0.1:8080/search?q=x").status == "blocked"
    assert client.get("http://127.0.0.1:8080/other", mode="searx").status == "blocked"


def test_no_upload_persisted(monkeypatch, tmp_path):
    from backend.inputs import Input
    from backend.research import research
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "photo.sqlite"))
    result = research(Input("photo", "local OCR", thumbnail=b"local pixels"), discover=False)
    assert "thumbnail" not in result["input"]
    assert db.load(result["id"]) == result


def test_evidence_precedence():
    assert match({"gtin": "08901058900194"}, {"gtin": "8901058900194"})["level"] == "exact"
    assert match({"gtin": "8901058900194"}, {"gtin": "8901030913006"})["level"] == "conflict"
    assert match({"query": "spread 925g"}, {"name": "spread", "variant": "325g"})["level"] == "conflict"
    assert match({"query": "Airdopes 181 Pro"}, {"model": "Airdopes 181"})["level"] == "conflict"
    assert match({"query": "Airdopes 181 Pro"}, {"model": "Airdopes 281 Pro"})["level"] == "conflict"
    assert match({"query": "Ninja Blast BC151INNV"}, {"model": "BC151INNV"})["level"] == "model"
    assert match({"query": "Ninja Blast"}, {"name": "Ninja Blast"})["level"] == "likely"
    assert match({"query": "128GB phone"}, {"name": "128GB and 256GB phone"})["level"] == "unverified"
    assert match({"query": "2 pack"}, {"variant": "pack of 3"})["level"] == "conflict"
    assert match({"query": "2 x 100g"}, {"variant": "box of 100g"})["level"] == "unverified"


def test_real_offer_excerpt():
    # Reduced JSON-LD values from the Indian brand store's peanut spread listing.
    url = "https://thewholetruthfoods.com/products/crunchy-peanut-butter-with-dates-925-single"
    obj = {"@type": "Product", "name": "CRUNCHY - Peanut Spread With Dates",
           "offers": [{"name": "Box of 925g", "sku": "F1910009", "price": 596, "priceCurrency": "INR"},
                      {"name": "Box of 325g", "sku": "F1910010", "price": 219, "priceCurrency": "INR"}]}
    body = ('<script type="application/ld+json">' + json.dumps(obj) + '</script>').encode()
    rows = extract(Page(url, url, status="ok", body=body, content_type="text/html"))
    assert [(r["fields"]["sku"], r["fields"]["price"]) for r in rows] == [("F1910009", "596"), ("F1910010", "219")]
    assert all(set(r["fields"]) == set(r["evidence"]) for r in rows)


def test_local_api(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "test.sqlite"))
    recent.clear()
    with TestClient(app) as c:
        assert c.get("/health").status_code == 200
        assert c.post("/research", json={"text": "8901058900195"}).status_code == 422
        assert c.post("/research/photo", files={"file": ("bad.jpg", b"invalid")}).status_code == 422
        assert c.get("/health", headers={"Origin": "https://example.com"}).status_code == 403
        assert c.get("/research/unknown").status_code == 404
        result = c.post("/research", json={"text": "http://127.0.0.1/"}).json()
        assert result["status"] == "blocked" and not result["observations"]
        assert c.get("/research/" + result["id"]).json() == result
        with db.database() as conn:
            assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        for _ in range(9):
            assert c.post("/research", json={"text": ""}).status_code == 422
        assert c.post("/research", json={"text": ""}).status_code == 429
    recent.clear()
