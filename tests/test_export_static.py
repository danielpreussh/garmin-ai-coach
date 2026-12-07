import base64
import gzip
import json

import pytest
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from garmin_mcp import export_static as ex

FAST = ex.MIN_ITERATIONS  # Keep tests quick but within the allowed range.


def test_roundtrip_and_format():
    doc = ex.encrypt_json({"hrv": 108, "navn": "Løb ø"}, "test1234", iterations=FAST, generatedAt="2026-10-10T09:30:00+02:00")
    assert doc["alg"] == "AES-256-GCM" and doc["kdf"] == "PBKDF2-SHA256" and doc["iterations"] >= 310_000
    assert len(base64.b64decode(doc["salt"])) == 16 and len(base64.b64decode(doc["iv"])) == 12
    assert doc["generatedAt"] == "2026-10-10T09:30:00+02:00"
    assert ex.decrypt_json(doc, "test1234") == {"hrv": 108, "navn": "Løb ø"}
    assert "hrv" not in json.dumps(doc) and "Løb" not in json.dumps(doc)


def test_wrong_password_and_tamper_fail():
    doc = ex.encrypt_json({"a": 1}, "test1234", iterations=FAST)
    with pytest.raises(InvalidTag):
        ex.decrypt_json(doc, "wrong")
    raw = bytearray(base64.b64decode(doc["ciphertext"]))
    raw[0] ^= 1
    with pytest.raises(InvalidTag):
        ex.decrypt_json({**doc, "ciphertext": base64.b64encode(bytes(raw)).decode()}, "test1234")
    with pytest.raises(InvalidTag):
        ex.decrypt_json({**doc, "aad": "dp-dashboard:photos:v1"}, "test1234")


def test_webcrypto_compatible_decrypt_from_spec():
    """Decrypt only with the documented parameters, exactly like the browser code does:
    PBKDF2(SHA-256, salt, iterations) -> AES-GCM(iv, additionalData=aad, tag appended) -> gunzip -> UTF-8 JSON."""
    doc = ex.encrypt_json({"ok": True, "list": [1, 2, 3]}, "test1234", iterations=FAST)
    key = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=base64.b64decode(doc["salt"]),
                     iterations=doc["iterations"]).derive(b"test1234")
    blob = base64.b64decode(doc["ciphertext"])
    assert len(blob) > 16  # ciphertext || 16-byte tag, the layout crypto.subtle.decrypt expects
    plain = AESGCM(key).decrypt(base64.b64decode(doc["iv"]), blob, doc["aad"].encode())
    assert json.loads(gzip.decompress(plain)) == {"ok": True, "list": [1, 2, 3]}


def test_known_vector_pbkdf2():
    # RFC 7914 / common PBKDF2-HMAC-SHA256 test vector ("passwd", "salt", 1 iteration, 64 bytes) prefix check
    key = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=b"salt", iterations=1).derive(b"passwd")
    assert key.hex().startswith("55ac046e56e3089fec1691c22544b605")


def test_iterations_floor():
    with pytest.raises(ValueError):
        ex.derive_key("x", b"0" * 16, 1000)


def test_static_page_moves_script_out_and_sets_static_mode():
    html = '<html lang="da">\n<head>\n  <style>x</style></head><body><script>const a = 1;</script></body></html>'
    page, script = ex.static_page(html, "abc")
    assert 'data-mode="static"' in page and '<script src="/app.js?v=abc"></script>' in page
    assert "const a = 1" in script and "const a = 1" not in page
    assert 'rel="manifest"' in page and "black-translucent" in page and "noindex" in page




def test_service_worker_is_network_first_for_app_shell():
    from garmin_mcp.export_static import service_worker
    sw = service_worker("abc123", ["/", "/app.js?v=abc123"])
    assert 'const VERSION = "dp-abc123"' in sw
    assert "skipWaiting" in sw and "clients.claim" in sw
    assert 'fetch(request, { cache: "no-store" })' in sw
    assert "return hit || network" not in sw
