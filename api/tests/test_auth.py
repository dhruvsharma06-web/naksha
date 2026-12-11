"""Sign-in (api/auth.py): Cognito ID tokens and local dev tokens.

Tokens are signed with an RSA key generated here; no AWS call is made.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import threading
import time
import urllib.error
from http.server import BaseHTTPRequestHandler, HTTPServer

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import WebSocketDisconnect
from fastapi.testclient import TestClient

from api import auth, main
from api import ws as ws_module
from api.errors import ApiError
from api.jobs import JobHub
from api.store import Store
from api.ws import Connections

REGION, POOL, CLIENT = "ap-south-1", "ap-south-1_TestPool", "test-client-id"
ISSUER = f"https://cognito-idp.{REGION}.amazonaws.com/{POOL}"
SUB = "4f1c2b3a-0000-4000-8000-123456789abc"

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class LocalKeys:
    """Stands in for PyJWKClient: knows one key id."""

    def __init__(self, public_key, kid="k1"):
        self.public_key, self.kid = public_key, kid

    def get_signing_key_from_jwt(self, token):
        if jwt.get_unverified_header(token).get("kid") != self.kid:
            raise jwt.PyJWKClientError("unknown kid")
        return jwt.PyJWK.from_dict(
            {**json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.public_key)), "alg": "RS256"}
        )


def claims(**over):
    now = int(time.time())
    base = {
        "sub": SUB,
        "iss": ISSUER,
        "aud": CLIENT,
        "token_use": "id",
        "iat": now,
        "exp": now + 3600,
        "phone_number": "+919800000000",
        "phone_number_verified": True,
    }
    base.update(over)
    return {k: v for k, v in base.items() if v is not None}


def token(key=KEY, kid="k1", alg="RS256", **over):
    return jwt.encode(claims(**over), key, algorithm=alg, headers={"kid": kid})


@pytest.fixture
def verifier():
    return auth.CognitoVerifier(REGION, POOL, CLIENT, LocalKeys(KEY.public_key()))


@pytest.fixture
def cognito(monkeypatch, verifier):
    """API with Cognito configured and dev auth off."""
    monkeypatch.delenv("NAKSHA_DEV_AUTH", raising=False)
    monkeypatch.setattr(auth, "verifier_provider", lambda: verifier)
    main.app.state.store = Store()
    main.app.state.hub = JobHub()
    main.app.state.ws_connections = Connections()
    with TestClient(main.app) as c:
        yield c


# Verifier -----------------------------------------------------------------------------------


def test_valid_id_token_gives_the_sub(verifier):
    assert verifier.verify(token()) == SUB


@pytest.mark.parametrize(
    "bad",
    [
        {"aud": "another-client"},
        {"iss": "https://cognito-idp.ap-south-1.amazonaws.com/ap-south-1_Other"},
        {"exp": int(time.time()) - 120},
        {"iat": None},
        {"exp": None},
        {"sub": None},
        {"sub": ""},
        {"token_use": "access"},
        {"token_use": None},
        {"phone_number_verified": False},
        {"phone_number_verified": "true"},
        {"phone_number_verified": None},
    ],
)
def test_bad_claims_are_rejected(verifier, bad):
    with pytest.raises(jwt.PyJWTError):
        verifier.verify(token(**bad))


def test_small_clock_skew_is_tolerated(verifier):
    assert verifier.verify(token(exp=int(time.time()) - 10)) == SUB


def test_wrong_signature_is_rejected(verifier):
    with pytest.raises(jwt.PyJWTError):
        verifier.verify(token(key=OTHER_KEY))


def test_unknown_key_id_is_rejected(verifier):
    with pytest.raises(jwt.PyJWTError):
        verifier.verify(token(kid="k2"))


def test_hs256_signed_with_the_public_key_is_rejected(verifier):
    """Algorithm confusion: an attacker signs with HMAC using the public key as the secret."""
    pem = KEY.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )

    # PyJWT refuses to HMAC-sign with a PEM key, so the token is built by hand.
    def b64(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

    header = b64(json.dumps({"alg": "HS256", "typ": "JWT", "kid": "k1"}).encode())
    payload = b64(json.dumps(claims()).encode())
    signature = b64(hmac.new(pem, f"{header}.{payload}".encode(), hashlib.sha256).digest())
    forged = f"{header}.{payload}.{signature}"
    with pytest.raises(jwt.PyJWTError):
        verifier.verify(forged)


def test_unsigned_token_is_rejected(verifier):
    unsigned = jwt.encode(claims(), None, algorithm="none", headers={"kid": "k1"})
    with pytest.raises(jwt.PyJWTError):
        verifier.verify(unsigned)


@pytest.mark.parametrize("garbage", ["x", "a.b.c", "....", "dev-alice"])
def test_garbage_is_rejected(verifier, garbage):
    with pytest.raises(jwt.PyJWTError):
        verifier.verify(garbage)


def jwks(*keys_and_kids):
    out = []
    for key, kid in keys_and_kids:
        jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
        out.append({**jwk, "kid": kid, "alg": "RS256", "use": "sig"})
    return {"keys": out}


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class Fetcher:
    def __init__(self, doc):
        self.doc, self.calls, self.fail = doc, 0, False

    def __call__(self, url):
        self.calls += 1
        if self.fail:
            raise OSError("cognito down")
        return self.doc


def keys_with(doc):
    fetch, clock = Fetcher(doc), Clock()
    return auth.CognitoKeys("https://example.test/jwks.json", fetch, clock), fetch, clock


def test_keys_are_fetched_once_and_cached():
    keys, fetch, _ = keys_with(jwks((KEY, "k1")))
    verifier = auth.CognitoVerifier(REGION, POOL, CLIENT, keys)
    for _ in range(20):
        assert verifier.verify(token()) == SUB
    assert fetch.calls == 1


def test_random_key_ids_cannot_force_fetches():
    keys, fetch, clock = keys_with(jwks((KEY, "k1")))
    verifier = auth.CognitoVerifier(REGION, POOL, CLIENT, keys)
    for i in range(100):
        with pytest.raises(jwt.PyJWTError):
            verifier.verify(token(kid=f"random-{i}"))
    assert fetch.calls == 1
    clock.now += auth.JWKS_MIN_REFRESH_S
    with pytest.raises(jwt.PyJWTError):
        verifier.verify(token(kid="random-x"))
    assert fetch.calls == 2  # one more try after the refresh interval


def test_rotated_key_is_picked_up_after_the_refresh_interval():
    keys, fetch, clock = keys_with(jwks((KEY, "k1")))
    verifier = auth.CognitoVerifier(REGION, POOL, CLIENT, keys)
    assert verifier.verify(token()) == SUB
    fetch.doc = jwks((KEY, "k1"), (OTHER_KEY, "k2"))
    clock.now += auth.JWKS_MIN_REFRESH_S
    assert verifier.verify(token(key=OTHER_KEY, kid="k2")) == SUB
    assert fetch.calls == 2


def test_keys_are_refreshed_after_the_ttl():
    keys, fetch, clock = keys_with(jwks((KEY, "k1")))
    verifier = auth.CognitoVerifier(REGION, POOL, CLIENT, keys)
    verifier.verify(token())
    clock.now += auth.JWKS_TTL_S + 1
    verifier.verify(token())
    assert fetch.calls == 2


def test_last_good_keys_survive_a_failed_refresh():
    keys, fetch, clock = keys_with(jwks((KEY, "k1")))
    verifier = auth.CognitoVerifier(REGION, POOL, CLIENT, keys)
    verifier.verify(token())
    fetch.fail = True
    clock.now += auth.JWKS_TTL_S + 1
    assert verifier.verify(token()) == SUB
    assert fetch.calls == 2


def test_first_fetch_failing_means_no_keys():
    keys, fetch, _ = keys_with(jwks((KEY, "k1")))
    fetch.fail = True
    with pytest.raises(jwt.PyJWTError):
        auth.CognitoVerifier(REGION, POOL, CLIENT, keys).verify(token())


@pytest.mark.parametrize(
    "header",
    [
        {"alg": "HS256", "kid": "k1"},
        {"alg": "none", "kid": "k1"},
        {"alg": "RS256"},
        {"alg": "RS256", "kid": ""},
    ],
)
def test_bad_headers_are_rejected_without_a_fetch(header):
    keys, fetch, _ = keys_with(jwks((KEY, "k1")))

    def b64(data):
        return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()

    forged = f"{b64({**header, 'typ': 'JWT'})}.{b64(claims())}.c2ln"
    with pytest.raises(jwt.PyJWTError):
        keys.get_signing_key_from_jwt(forged)
    assert fetch.calls == 0


def test_non_rsa_and_encryption_keys_are_ignored():
    doc = jwks((KEY, "k1"))
    doc["keys"][0]["use"] = "enc"
    doc["keys"].append({"kty": "oct", "kid": "k2", "k": "c2VjcmV0"})
    keys, _, _ = keys_with(doc)
    with pytest.raises(jwt.PyJWTError):
        keys.get_signing_key_from_jwt(token())
    with pytest.raises(jwt.PyJWTError):
        keys.get_signing_key_from_jwt(token(kid="k2"))


def test_fetch_json_refuses_http_and_oversized_documents(monkeypatch):
    with pytest.raises(jwt.PyJWKClientError):
        auth._fetch_json("http://example.test/jwks.json")

    monkeypatch.setattr(auth, "_opener", Opener(lambda n: b"x" * n))
    with pytest.raises(jwt.PyJWKClientError, match="too large"):
        auth._fetch_json("https://example.test/jwks.json")


class Opener:
    """Stands in for the https opener; ``read`` decides what each read returns."""

    def __init__(self, read):
        self.read = read

    def open(self, req, timeout):
        assert timeout == auth.JWKS_TIMEOUT_S
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_fetch_json_reads_a_document_in_pieces(monkeypatch):
    body = iter([b'{"keys"', b": []}", b""])
    monkeypatch.setattr(auth, "_opener", Opener(lambda n: next(body)))
    assert auth._fetch_json("https://example.test/jwks.json") == {"keys": []}


def test_fetch_json_gives_up_on_a_slow_drip(monkeypatch):
    clock = Clock()

    def drip(n):
        clock.now += 1  # each byte takes a second
        return b" "

    monkeypatch.setattr(auth, "_opener", Opener(drip))
    with pytest.raises(jwt.PyJWKClientError, match="too slow"):
        auth._fetch_json("https://example.test/jwks.json", clock=clock)
    assert clock.now <= 1000 + auth.JWKS_TIMEOUT_S + 1


def test_the_key_opener_does_not_follow_redirects():
    class Redirect(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - http.server API
            self.send_response(302)
            self.send_header("Location", "http://169.254.169.254/latest/meta-data/")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", 0), Redirect)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with pytest.raises(urllib.error.HTTPError) as exc:
            auth._opener.open(f"http://127.0.0.1:{server.server_port}/jwks.json", timeout=5)
        assert exc.value.code == 302
    finally:
        server.shutdown()
        server.server_close()


def test_a_slow_refresh_does_not_block_other_sign_ins():
    started, release = threading.Event(), threading.Event()
    keys, fetch, clock = keys_with(jwks((KEY, "k1")))
    verifier = auth.CognitoVerifier(REGION, POOL, CLIENT, keys)
    assert verifier.verify(token()) == SUB  # first load

    def slow(url):
        started.set()
        release.wait(10)
        return jwks((KEY, "k1"))

    keys._fetch = slow
    clock.now += auth.JWKS_TTL_S + 1  # keys are stale: the next call refreshes
    refresher = threading.Thread(target=verifier.verify, args=(token(),))
    refresher.start()
    assert started.wait(5)
    t0 = time.monotonic()
    assert verifier.verify(token()) == SUB  # served from the loaded keys meanwhile
    assert time.monotonic() - t0 < 1
    release.set()
    refresher.join(5)
    assert not refresher.is_alive()


def test_for_pool_points_at_the_pool_jwks_url():
    v = auth.CognitoVerifier.for_pool(REGION, POOL, CLIENT)
    assert v.issuer == ISSUER
    assert isinstance(v.keys, auth.CognitoKeys)
    assert v.keys.url == f"{ISSUER}/.well-known/jwks.json"


def test_verifier_comes_from_the_environment(monkeypatch):
    monkeypatch.delenv("COGNITO_USER_POOL_ID", raising=False)
    monkeypatch.delenv("COGNITO_CLIENT_ID", raising=False)
    assert auth.cognito_verifier() is None
    monkeypatch.setenv("COGNITO_USER_POOL_ID", POOL)
    assert auth.cognito_verifier() is None  # both are needed
    monkeypatch.setenv("COGNITO_CLIENT_ID", CLIENT)
    monkeypatch.setenv("AWS_REGION", REGION)
    v = auth.cognito_verifier()
    assert v is not None and v.issuer == ISSUER and v.client_id == CLIENT
    assert auth.cognito_verifier() is v  # keys are cached across requests


# Through the API ------------------------------------------------------------------------------


def test_api_accepts_a_cognito_id_token(cognito):
    resp = cognito.post("/projects", headers={"Authorization": f"Bearer {token()}"})
    assert resp.status_code == 200
    pid = resp.json()["project_id"]
    assert main.app.state.store.projects[pid].owner == SUB


@pytest.mark.parametrize(
    "header",
    [
        None,
        "Bearer dev-alice",  # dev tokens are off here
        "Bearer not-a-jwt",
        f"Bearer {token(token_use='access')}",  # noqa: S106 - a claim, not a secret
        f"Bearer {token(key=OTHER_KEY)}",
        f"Basic {token()}",
    ],
)
def test_api_rejects_bad_tokens_with_one_message(cognito, header):
    headers = {"Authorization": header} if header else {}
    resp = cognito.post("/projects", headers=headers)
    assert resp.status_code == 401
    assert resp.json()["error"] == {
        "code": "unauthorized",
        "message": "missing or invalid bearer token",
        "retryable": False,
    }


def test_key_fetch_failure_is_a_401(cognito, monkeypatch, verifier):
    class Down:
        def get_signing_key_from_jwt(self, _token):
            raise jwt.PyJWKClientConnectionError("network down")

    monkeypatch.setattr(verifier, "keys", Down())
    resp = cognito.post("/projects", headers={"Authorization": f"Bearer {token()}"})
    assert resp.status_code == 401


def test_websocket_accepts_a_cognito_id_token(cognito):
    with cognito.websocket_connect("/ws") as ws:
        ws.send_json({"action": "auth", "token": token()})
        assert ws.receive_json() == {"ack": "auth"}


def test_session_carries_the_token_expiry(verifier, monkeypatch):
    monkeypatch.setattr(auth, "verifier_provider", lambda: verifier)
    exp = int(time.time()) + 600
    assert auth.session_from_token(token(exp=exp)) == auth.Session(SUB, float(exp))


def test_socket_lifetime_is_the_token_expiry_capped_at_an_hour():
    now = time.time()
    assert ws_module._session_seconds(auth.Session("u", None)) == ws_module.MAX_SESSION_S
    assert ws_module._session_seconds(auth.Session("u", now + 99999)) == ws_module.MAX_SESSION_S
    assert 590 < ws_module._session_seconds(auth.Session("u", now + 600)) <= 600
    assert ws_module._session_seconds(auth.Session("u", now - 10)) < 0


def test_websocket_closes_4401_when_the_session_ends(cognito, monkeypatch):
    monkeypatch.setattr(ws_module, "MAX_SESSION_S", 0.3)
    with cognito.websocket_connect("/ws") as ws:
        ws.send_json({"action": "auth", "token": token()})
        assert ws.receive_json() == {"ack": "auth"}
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_json()
        assert exc.value.code == 4401


def test_websocket_with_an_already_expired_session_closes_4401(cognito, monkeypatch):
    monkeypatch.setattr(ws_module, "_session_seconds", lambda session: -5.0)
    with cognito.websocket_connect("/ws") as ws:
        ws.send_json({"action": "auth", "token": token()})
        assert ws.receive_json() == {"ack": "auth"}
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_json()
        assert exc.value.code == 4401


def test_dev_and_cognito_tokens_both_work_locally(monkeypatch, verifier):
    monkeypatch.setenv("NAKSHA_DEV_AUTH", "1")
    monkeypatch.setenv("NAKSHA_ENV", "test")
    monkeypatch.setattr(auth, "verifier_provider", lambda: verifier)
    assert auth.user_from_token("dev-alice") == "alice"
    assert auth.user_from_token(token()) == SUB


def test_deployed_without_cognito_is_closed(monkeypatch, caplog):
    monkeypatch.setenv("NAKSHA_DEV_AUTH", "1")
    monkeypatch.setenv("NAKSHA_ENV", "prod")
    monkeypatch.setattr(auth, "verifier_provider", lambda: None)
    with pytest.raises(ApiError) as exc:
        auth.user_from_token("dev-alice")
    assert exc.value.status == 401
    assert "no sign-in configured" in caplog.text
