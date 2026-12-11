"""Who is calling.

Cognito sign-in arrives in S1.3. Until then the API fails closed: every contract endpoint
answers 401 unless local development auth is switched on with ``NAKSHA_DEV_AUTH=1``.

With dev auth on, the bearer token ``dev-<user>`` signs in as ``<user>`` (lowercase letters,
digits, ``_`` and ``-``, up to 40 characters). It exists so the web app and tests can act as
different owners. It is ignored (fails closed) on anything that looks deployed: ECS/Fargate,
Lambda, or ``NAKSHA_ENV`` other than ``local``/``test``/unset.
"""

from __future__ import annotations

import logging
import os
import re
from typing import Annotated

from fastapi import Header

from api.errors import ApiError

log = logging.getLogger("naksha.auth")

_DEV_TOKEN = re.compile(r"dev-([a-z0-9][a-z0-9_-]{0,39})")
_DEPLOY_MARKERS = (
    "ECS_CONTAINER_METADATA_URI",
    "ECS_CONTAINER_METADATA_URI_V4",
    "AWS_EXECUTION_ENV",
)
_LOCAL_ENVS = ("", "local", "test")


def running_deployed() -> bool:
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


def user_from_token(token: str | None) -> str:
    """The user id for a bearer token, or ApiError(401)."""
    if not dev_auth_enabled():
        raise ApiError(401, "unauthorized", "sign-in is not configured on this server")
    match = _DEV_TOKEN.fullmatch(token or "")
    if match is None:
        raise ApiError(401, "unauthorized", "missing or invalid bearer token")
    return match.group(1)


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
