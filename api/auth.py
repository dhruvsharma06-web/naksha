"""Who is calling.

Two ways to sign in, checked in this order:

1. Local development: with ``NAKSHA_DEV_AUTH=1`` the bearer token ``dev-<user>`` signs in as
   ``<user>`` (lowercase letters, digits, ``_`` and ``-``, up to 40 characters), so the web app
   and tests can act as different owners. It is ignored (fails closed) on anything that looks
   deployed: unless ``NAKSHA_ENV`` is explicitly ``local`` or ``test`` and no ECS/Lambda
   runtime is detected.
2. Amazon Cognito (S1.3): with ``COGNITO_USER_POOL_ID`` and ``COGNITO_CLIENT_ID`` set, the
   bearer token must be a Cognito **ID token** for that app client: RS256 signature from the
   pool's published keys, matching issuer and audience, ``token_use`` = ``id``, not expired,
   and a verified phone number. The user id is the token's ``sub``.

With neither configured every request is 401. Every failure gives the same message; the
reason is only logged.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated, Any, Protocol

import jwt
from fastapi import Header

from api.errors import ApiError

log = logging.getLogger("naksha.auth")

_DEV_TOKEN = re.compile(r"dev-([a-z0-9][a-z0-9_-]{0,39})")
_DEPLOY_MARKERS = (
    "ECS_CONTAINER_METADATA_URI",
    "ECS_CONTAINER_METADATA_URI_V4",
    "AWS_EXECUTION_ENV",
)
_LOCAL_ENVS = ("local", "test")


def running_deployed() -> bool:
    """True unless NAKSHA_ENV is explicitly local/test and no cloud runtime is detected."""
    if any(os.environ.get(name) for name in _DEPLOY_MARKERS):
        return True
    return os.environ.get("NAKSHA_ENV", "").strip().lower() not in _LOCAL_ENVS


def dev_auth_enabled() -> bool:
    if os.environ.get("NAKSHA_DEV_AUTH") != "1":
        return False
    if running_deployed():
        log.error("NAKSHA_DEV_AUTH=1 ignored: this looks like a deployed environment")
        return False
    return True


CLOCK_SKEW_S = 30
JWKS_TIMEOUT_S = 5  # whole fetch, not per read
JWKS_MAX_BYTES = 64 * 1024
JWKS_TTL_S = 3600
JWKS_MIN_REFRESH_S = 300


class SigningKeySource(Protocol):
    def get_signing_key_from_jwt(self, token: str) -> Any: ...


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None  # a redirect is an error, never followed


_opener = urllib.request.build_opener(_NoRedirect)


def _fetch_json(url: str, clock: Callable[[], float] = time.monotonic) -> Any:
    """GET a small JSON document over https within JWKS_TIMEOUT_S in total."""
    if not url.startswith("https://"):
        raise jwt.PyJWKClientError("JWKS URL must be https")
    deadline = clock() + JWKS_TIMEOUT_S
    req = urllib.request.Request(url, headers={"Accept": "application/json"})  # noqa: S310
    chunks: list[bytes] = []
    size = 0
    with _opener.open(req, timeout=JWKS_TIMEOUT_S) as resp:  # https only, no redirects
        while True:
            if clock() > deadline:
                raise jwt.PyJWKClientError("JWKS fetch too slow")
            chunk = resp.read(8192)
            if not chunk:
                break
            size += len(chunk)
            if size > JWKS_MAX_BYTES:
                raise jwt.PyJWKClientError("JWKS document too large")
            chunks.append(chunk)
    return json.loads(b"".join(chunks))


class CognitoKeys:
    """The pool's signing keys, fetched rarely.

    Unlike PyJWKClient, an unknown key id does not trigger a fetch every time: the key set is
    refreshed when it is older than JWKS_TTL_S, or for an unknown kid at most once every
    JWKS_MIN_REFRESH_S (shared by all callers). If a refresh fails, the last good keys stay
    in use. Only RS256 tokens are looked up at all.

    The fetch runs outside the lock: one caller refreshes while the others carry on with the
    keys already loaded, so a slow Cognito never queues every sign-in behind it.
    """

    def __init__(
        self,
        url: str,
        fetch: Callable[[str], Any] = _fetch_json,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.url = url
        self._fetch = fetch
        self._clock = clock
        self._keys: dict[str, jwt.PyJWK] = {}
        self._loaded_at: float | None = None
        self._tried_at: float | None = None
        self._refreshing = False
        self._lock = threading.Lock()

    def get_signing_key_from_jwt(self, token: str) -> jwt.PyJWK:
        header = jwt.get_unverified_header(token)
        if header.get("alg") != "RS256":
            raise jwt.InvalidAlgorithmError("only RS256 is accepted")
        kid = header.get("kid")
        if not isinstance(kid, str) or not kid or len(kid) > 128:
            raise jwt.InvalidTokenError("missing key id")
        now = self._clock()
        loaded_at = self._loaded_at
        fresh = loaded_at is not None and now - loaded_at <= JWKS_TTL_S
        if not fresh or kid not in self._keys:
            self._maybe_refresh(now)
        key = self._keys.get(kid)
        if key is None:
            raise jwt.PyJWKClientError("unknown key id")
        return key

    def _maybe_refresh(self, now: float) -> None:
        with self._lock:
            if self._refreshing:
                return  # someone else is fetching; use the keys we have
            if self._tried_at is not None and now - self._tried_at < JWKS_MIN_REFRESH_S:
                return
            self._tried_at = now
            self._refreshing = True
        try:
            keys = self._load()
        finally:
            with self._lock:
                self._refreshing = False
        if keys:
            with self._lock:
                self._keys = keys
                self._loaded_at = now

    def _load(self) -> dict[str, jwt.PyJWK]:
        keys: dict[str, jwt.PyJWK] = {}
        try:
            for item in self._fetch(self.url).get("keys", []):
                if item.get("kty") == "RSA" and item.get("use", "sig") == "sig" and item.get("kid"):
                    keys[item["kid"]] = jwt.PyJWK.from_dict({**item, "alg": "RS256"})
        except Exception as exc:  # keep serving the last good keys
            log.warning("JWKS refresh failed: %s", type(exc).__name__)
            return {}
        return keys


class CognitoVerifier:
    """Verifies Cognito ID tokens for one user pool and app client."""

    def __init__(self, region: str, pool_id: str, client_id: str, keys: SigningKeySource) -> None:
        self.issuer = f"https://cognito-idp.{region}.amazonaws.com/{pool_id}"
        self.client_id = client_id
        self.keys = keys

    @classmethod
    def for_pool(cls, region: str, pool_id: str, client_id: str) -> CognitoVerifier:
        issuer = f"https://cognito-idp.{region}.amazonaws.com/{pool_id}"
        return cls(region, pool_id, client_id, CognitoKeys(f"{issuer}/.well-known/jwks.json"))

    def verify(self, token: str) -> str:
        """The user id (``sub``) of a valid ID token; raises jwt.PyJWTError otherwise."""
        return self.verify_claims(token)["sub"]

    def verify_claims(self, token: str) -> dict[str, Any]:
        """The claims of a valid ID token; raises jwt.PyJWTError otherwise."""
        key = self.keys.get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            key.key,
            algorithms=["RS256"],
            audience=self.client_id,
            issuer=self.issuer,
            leeway=CLOCK_SKEW_S,
            options={"require": ["exp", "iat", "iss", "aud", "sub", "token_use"]},
        )
        if claims["token_use"] != "id":  # noqa: S105 - a claim value, not a secret
            raise jwt.InvalidTokenError("not an ID token")
        if claims.get("phone_number_verified") is not True:
            raise jwt.InvalidTokenError("phone number not verified")
        sub = claims["sub"]
        if not isinstance(sub, str) or not sub:
            raise jwt.InvalidTokenError("bad sub")
        return claims


@lru_cache(maxsize=4)
def _verifier_for(region: str, pool_id: str, client_id: str) -> CognitoVerifier:
    return CognitoVerifier.for_pool(region, pool_id, client_id)


def cognito_verifier() -> CognitoVerifier | None:
    """The verifier for the configured pool, or None if Cognito is not configured."""
    pool_id = os.environ.get("COGNITO_USER_POOL_ID", "").strip()
    client_id = os.environ.get("COGNITO_CLIENT_ID", "").strip()
    if not pool_id or not client_id:
        return None
    region = os.environ.get("AWS_REGION", "ap-south-1").strip()
    return _verifier_for(region, pool_id, client_id)


# Tests replace this to verify tokens signed with a local key.
verifier_provider = cognito_verifier

_INVALID = "missing or invalid bearer token"


@dataclass(frozen=True)
class Session:
    user: str
    expires_at: float | None  # Unix time the token expires; None for dev tokens


def user_from_token(token: str | None) -> str:
    """The user id for a bearer token, or ApiError(401)."""
    return session_from_token(token).user


def session_from_token(token: str | None) -> Session:
    """The user and token expiry for a bearer token, or ApiError(401)."""
    dev = dev_auth_enabled()
    verifier = verifier_provider()
    if not dev and verifier is None:
        log.error("no sign-in configured: set COGNITO_USER_POOL_ID and COGNITO_CLIENT_ID")
        raise ApiError(401, "unauthorized", _INVALID)
    if not token:
        raise ApiError(401, "unauthorized", _INVALID)
    if dev:
        match = _DEV_TOKEN.fullmatch(token)
        if match is not None:
            return Session(match.group(1), None)
    if verifier is None:
        raise ApiError(401, "unauthorized", _INVALID)
    try:
        claims = verifier.verify_claims(token)
    except jwt.PyJWTError as exc:  # includes key fetch failures (PyJWKClientError)
        log.info("rejected token: %s", type(exc).__name__)
        raise ApiError(401, "unauthorized", _INVALID) from exc
    return Session(claims["sub"], float(claims["exp"]))


def bearer_token(authorization: str | None) -> str | None:
    if not authorization:
        return None
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer":
        return None
    return token.strip() or None


def current_user(authorization: Annotated[str | None, Header()] = None) -> str:
    """FastAPI dependency: the signed-in user's id."""
    return user_from_token(bearer_token(authorization))
