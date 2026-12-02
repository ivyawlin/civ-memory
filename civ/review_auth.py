"""GitHub OAuth for document reviewers. Missing configuration fails closed."""
import hmac
import logging
import os
import secrets
import time
from urllib.parse import urlencode, urlparse

import jwt
import requests
from fastapi import HTTPException, Request
from fastapi.responses import RedirectResponse

COOKIE = "civ_review_session"
STATE_COOKIE = "civ_review_state"
logger = logging.getLogger(__name__)


def settings():
    names = ("REVIEW_GITHUB_CLIENT_ID", "REVIEW_GITHUB_CLIENT_SECRET", "REVIEW_SESSION_SECRET", "REVIEW_CALLBACK_URL", "REVIEW_GITHUB_USER_IDS")
    values = {name: os.environ.get(name, "").strip() for name in names}
    callback = urlparse(values["REVIEW_CALLBACK_URL"])
    if (not all(values.values()) or len(values["REVIEW_SESSION_SECRET"]) < 32
            or callback.scheme != "https" or not callback.netloc
            or callback.path != "/auth/github/callback" or callback.query or callback.fragment):
        raise HTTPException(503, "Reviewer sign-in is not configured.")
    return values


def begin():
    cfg = settings()
    state = secrets.token_urlsafe(32)
    query = urlencode({"client_id": cfg["REVIEW_GITHUB_CLIENT_ID"], "redirect_uri": cfg["REVIEW_CALLBACK_URL"], "state": state})
    response = RedirectResponse("https://github.com/login/oauth/authorize?" + query, status_code=302)
    response.set_cookie(STATE_COOKIE, state, max_age=600, httponly=True, secure=True, samesite="lax", path="/auth/github/callback")
    return response


def callback(request: Request, code: str, state: str):
    cfg = settings()
    expected = request.cookies.get(STATE_COOKIE, "")
    if not expected or not hmac.compare_digest(expected, state):
        raise HTTPException(400, "Invalid sign-in request.")
    try:
        token_response = requests.post("https://github.com/login/oauth/access_token", data={
            "client_id": cfg["REVIEW_GITHUB_CLIENT_ID"], "client_secret": cfg["REVIEW_GITHUB_CLIENT_SECRET"],
            "code": code, "redirect_uri": cfg["REVIEW_CALLBACK_URL"]}, headers={"Accept": "application/json"}, timeout=10)
        token_response.raise_for_status()
        token_data = token_response.json()
        token = token_data.get("access_token")
        if not token:
            error = token_data.get("error", "unknown")
            logger.warning("GitHub OAuth token exchange returned error: %s", error if error in {"bad_verification_code", "incorrect_client_credentials", "redirect_uri_mismatch", "unverified_user_email", "access_denied"} else "other")
            raise ValueError("No access token")
        logger.info("GitHub OAuth token exchange succeeded")
        user_response = requests.get("https://api.github.com/user", headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}, timeout=10)
        user_response.raise_for_status()
        user = user_response.json()
        user_id = str(user["id"])
        login = str(user["login"])
    except (requests.RequestException, ValueError, KeyError) as exc:
        logger.warning("GitHub reviewer sign-in failed (%s)", type(exc).__name__)
        raise HTTPException(502, "GitHub sign-in failed. Please try again.") from exc
    allowed = {x.strip() for x in cfg["REVIEW_GITHUB_USER_IDS"].split(",") if x.strip().isdigit()}
    if user_id not in allowed:
        raise HTTPException(403, "This GitHub account is not an authorized reviewer.")
    now = int(time.time())
    session = jwt.encode({"sub": user_id, "login": login, "iat": now, "exp": now + 3600, "aud": "civ-review"}, cfg["REVIEW_SESSION_SECRET"], algorithm="HS256")
    response = RedirectResponse("/documents", status_code=303)
    response.delete_cookie(STATE_COOKIE, path="/auth/github/callback", secure=True, httponly=True, samesite="lax")
    response.set_cookie(COOKIE, session, max_age=3600, httponly=True, secure=True, samesite="strict", path="/")
    return response


def reviewer(request: Request):
    cfg = settings()
    try:
        claims = jwt.decode(request.cookies.get(COOKIE, ""), cfg["REVIEW_SESSION_SECRET"], algorithms=["HS256"], audience="civ-review", options={"require": ["sub", "exp", "iat"]})
    except jwt.InvalidTokenError as exc:
        raise HTTPException(401, "Please sign in as a reviewer.") from exc
    allowed = {x.strip() for x in cfg["REVIEW_GITHUB_USER_IDS"].split(",") if x.strip().isdigit()}
    if claims["sub"] not in allowed:
        raise HTTPException(403, "This account is not an authorized reviewer.")
    return claims


def check_origin(request: Request):
    cfg = settings()
    expected = urlparse(cfg["REVIEW_CALLBACK_URL"])
    if request.headers.get("origin") != f"{expected.scheme}://{expected.netloc}":
        raise HTTPException(403, "Invalid request origin.")
