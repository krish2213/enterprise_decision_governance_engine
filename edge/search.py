"""Serper web search and news behind one small interface, with a database response
cache and per-run credit logging (Serper's free credits are one-time)."""

from __future__ import annotations

import hashlib
import json
import os
from typing import Protocol

SERPER_ENDPOINTS = {
    "search": "https://google.serper.dev/search",
    # Path confirmed in Serper's playground (2026-12-22); the "news" response key was
    # parsed in a live run (docs/BLOCKERS.md B7).
    "news": "https://google.serper.dev/news",
}
# 1 credit per request for web search and for news (Serper playground, 2026-12-22; B7).
CREDITS_PER_REQUEST = 1


class SearchConfigError(RuntimeError):
    pass


class SearchClient(Protocol):
    def search(
        self, query: str, kind: str = "search", num: int = 5, node: str = "search"
    ) -> dict: ...


FETCHED_AT = "_fetched_at"


def _now_iso() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


def cache_key(provider: str, payload: dict) -> str:
    raw = json.dumps({"provider": provider, **payload}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class SerperClient:
    def __init__(self, api_key: str | None = None, http=None, repo=None, run_id: str | None = None):
        self.api_key = api_key if api_key is not None else os.getenv("SERPER_API_KEY", "")
        if http is None:
            import requests

            http = requests.Session()
        if repo is None:
            from edge.repository import get_repository

            repo = get_repository()
        self.http, self.repo = http, repo
        self.run_id = run_id if run_id is not None else os.getenv("EDGE_RUN_ID")

    def search(self, query: str, kind: str = "search", num: int = 5, node: str = "search") -> dict:
        if kind not in SERPER_ENDPOINTS:
            raise ValueError(f"unknown search kind {kind!r}")
        payload = {"kind": kind, "q": query, "num": num}
        key = cache_key("serper", payload)
        cached = self.repo.cache_get(key)
        if cached is not None:
            self.repo.record_usage(self.run_id, "serper", node, kind, 0, cached=True)
            if FETCHED_AT not in cached:  # stored before fetch times were recorded
                stored = self.repo.cache_created_at(key)
                cached = {**cached, FETCHED_AT: stored.isoformat() if stored else _now_iso()}
            return cached
        if not self.api_key:
            raise SearchConfigError("SERPER_API_KEY is not set.")
        resp = self.http.post(
            SERPER_ENDPOINTS[kind],
            headers={"X-API-KEY": self.api_key, "Content-Type": "application/json"},
            json={"q": query, "num": num},
            timeout=10,
        )
        resp.raise_for_status()
        # When it was fetched, so relative dates ("3 days ago") stay right on cache hits.
        data = {**resp.json(), FETCHED_AT: _now_iso()}
        self.repo.cache_put(key, "serper", payload, data)
        self.repo.record_usage(self.run_id, "serper", node, kind, CREDITS_PER_REQUEST, cached=False)
        return data
