"""Anonymous browser ownership: a random cookie, with only its hash stored."""
import hashlib
import re
import secrets

COOKIE = "civ_browser_owner"


def existing(request):
    token = request.cookies.get(COOKIE, "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        return None
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def page(request, response):
    # Explicitly mark UI HTML as UTF-8 so typographic punctuation and non-ASCII
    # data labels are not decoded as replacement characters in deployed browsers.
    response.headers["Content-Type"] = "text/html; charset=utf-8"
    if existing(request) is None:
        response.set_cookie(COOKIE, secrets.token_urlsafe(32), max_age=31536000,
                            httponly=True, secure=True, samesite="strict", path="/")
    return response
