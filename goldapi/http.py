"""Shared HTTP sessions (one per thread, so connections are reused safely)."""

import threading

import requests
from curl_cffi import requests as curl_requests

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/147.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-IN,en;q=0.9,hi;q=0.8",
}

_local = threading.local()


def session() -> requests.Session:
    if not hasattr(_local, "requests"):
        s = requests.Session()
        s.headers.update(HEADERS)
        _local.requests = s
    return _local.requests


def browser_session() -> "curl_requests.Session":
    """Session that impersonates Chrome's TLS fingerprint, for sites that block plain requests."""
    if not hasattr(_local, "curl"):
        s = curl_requests.Session(impersonate="chrome110")
        s.headers.update(HEADERS)
        _local.curl = s
    return _local.curl
