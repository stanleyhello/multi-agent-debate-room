"""Short-lived credentials for paid actions on the deployed site."""

from collections import deque
import hmac
import os
import re
from threading import Lock
import time

from fastapi import HTTPException

SESSION_SECONDS = 8 * 60 * 60
LOGIN_WINDOW_SECONDS = 5 * 60
LOGIN_FAILURE_LIMIT = 12
_token_format = re.compile(r'([0-9]{1,12})\.([0-9a-f]{64})')
_failures = deque()
_login_lock = Lock()


def paid_site_requested():
    return os.environ.get('FORECASTING_SITE_PAID') == '1'


def signing_key():
    value = os.environ.get('FORECASTING_SESSION_SECRET', '').encode()
    return value if len(value) >= 32 else None


def paid_site_ready():
    return paid_site_requested() and bool(os.environ.get('SITE_PIN')) and signing_key() is not None


def verify_pin(pin):
    expected = os.environ.get('SITE_PIN', '').encode()
    if paid_site_requested():
        with _login_lock:
            now = time.monotonic()
            while _failures and _failures[0] <= now - LOGIN_WINDOW_SECONDS:
                _failures.popleft()
            if len(_failures) >= LOGIN_FAILURE_LIMIT:
                raise HTTPException(429, 'Too many incorrect PIN attempts. Try again in a few minutes.')
            if expected and hmac.compare_digest(pin.encode(), expected):
                return
            _failures.append(now)
    elif expected and hmac.compare_digest(pin.encode(), expected):
        return
    raise HTTPException(401, 'Incorrect PIN.')


def signature(key, expiry):
    return hmac.digest(key, f'paid-forecasting:v1:{expiry}'.encode(), 'sha256').hex()


def issue():
    key = signing_key()
    if not paid_site_requested() or not key:
        return None
    expiry = int(time.time()) + SESSION_SECONDS
    return {'forecasting_token': f'{expiry}.{signature(key, expiry)}', 'forecasting_expires_at': expiry}


def require(authorization):
    scheme, _, token = authorization.partition(' ')
    match = _token_format.fullmatch(token)
    if scheme.lower() == 'bearer' and match:
        expiry, supplied = match.groups()
        key = signing_key()
        if key and int(time.time()) < int(expiry) and hmac.compare_digest(supplied, signature(key, expiry)):
            return
    raise HTTPException(401, 'Sign in with the site PIN to launch paid forecasts.')
