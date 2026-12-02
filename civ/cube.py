"""Thin client for Cube's REST API (/cubejs-api/v1)."""
import time
from functools import lru_cache
from typing import Dict

import jwt
import requests

from . import config


def _is_local(url: str) -> bool:
    from urllib.parse import urlparse
    return urlparse(url).hostname in ("localhost", "127.0.0.1", "::1", "cube")


def _headers() -> dict:
    if config.CUBEJS_API_SECRET == config.DEV_CUBE_SECRET and not _is_local(config.CUBE_URL):
        # The default secret is published in this repo: anyone could sign tokens for a remote Cube.
        raise RuntimeError("CUBEJS_API_SECRET must be set to a private value when CUBE_URL is not local.")
    now = int(time.time())
    token = jwt.encode({"iat": now, "exp": now + 600}, config.CUBEJS_API_SECRET, algorithm="HS256")
    return {"Authorization": token, "Content-Type": "application/json"}


@lru_cache(maxsize=1)
def _meta_json() -> dict:
    resp = requests.get(f"{config.CUBE_URL}/cubejs-api/v1/meta", headers=_headers(), timeout=30)
    resp.raise_for_status()
    return resp.json()


def cubes() -> Dict[str, str]:
    """Every cube and view name -> its description (what it covers, its caveats)."""
    return {c["name"]: c.get("description") or c.get("title") or "" for c in _meta_json()["cubes"]}


@lru_cache(maxsize=1)
def meta() -> Dict[str, dict]:
    """Every queryable member ('cube.member') -> {'kind', 'type', 'description'}."""
    members = {}
    for cube in _meta_json()["cubes"]:
        for kind in ("measures", "dimensions"):
            for m in cube[kind]:
                members[m["name"]] = {"kind": kind[:-1], "type": m.get("type"),
                                      "description": m.get("description") or m.get("title")}
    return members


def load(query: dict, timeout_s: int = 60) -> dict:
    """Run a query, polling while Cube answers 'Continue wait'."""
    deadline = time.time() + timeout_s
    while True:
        resp = requests.post(f"{config.CUBE_URL}/cubejs-api/v1/load",
                             json={"query": query}, headers=_headers(), timeout=timeout_s)
        body = resp.json()
        if body.get("error") == "Continue wait" and time.time() < deadline:
            time.sleep(1)
            continue
        if "error" in body:
            raise ValueError(body["error"])
        resp.raise_for_status()
        return body


def sql(query: dict) -> str:
    """The SQL Cube would run for this query (no data is fetched)."""
    import json
    resp = requests.get(f"{config.CUBE_URL}/cubejs-api/v1/sql", params={"query": json.dumps(query)},
                        headers=_headers(), timeout=30)
    body = resp.json()
    if "error" in body:
        raise ValueError(body["error"])
    return body["sql"]["sql"][0]
