"""Shared utilities for the Meta account-structure-audit engine.

Loads credentials, paginates Meta API responses, extracts named actions/conversions.
No business logic here.
"""
import os
import re
import time
import logging
from datetime import date, datetime, timedelta
from pathlib import Path

import requests
from dotenv import load_dotenv

logger = logging.getLogger(__name__)

META_API_VERSION = "v21.0"
META_BASE = f"https://graph.facebook.com/{META_API_VERSION}"
MAX_RETRIES = 6

# Repo root (the directory containing this file). Override with AUDIT_ROOT if needed.
ROOT = Path(os.environ.get("AUDIT_ROOT") or Path(__file__).resolve().parent)


def load_credentials(client_id: str | None = None) -> tuple[str, str]:
    """Resolve (access_token, ad_account_id) from a local .env or the environment.

    Set FB_ACCESS_TOKEN and FACEBOOK_AD_ACCOUNT_ID in a .env file at the repo root
    (see .env.example) or as environment variables. client_id is only a label used
    in output filenames; it does not need to match anything.
    """
    load_dotenv(ROOT / ".env")
    token = os.environ.get("FB_ACCESS_TOKEN")
    ad_account_id = os.environ.get("FACEBOOK_AD_ACCOUNT_ID")
    if not token:
        raise RuntimeError("FB_ACCESS_TOKEN missing. Set it in .env or the environment.")
    if not ad_account_id:
        raise RuntimeError("FACEBOOK_AD_ACCOUNT_ID missing. Set it in .env or the environment.")
    if not ad_account_id.startswith("act_"):
        ad_account_id = f"act_{ad_account_id}"
    return token, ad_account_id


# Meta signals throttling with HTTP 400 and one of these error codes: wait and retry.
TRANSIENT_CODES = {1, 2, 4, 17, 32, 341, 613, 80000, 80001, 80002, 80003, 80004, 80005, 80006, 80008, 80009, 80014}


def scrub(text) -> str:
    """Remove any access token from text before it is logged, stored or raised."""
    return re.sub(r"access_token=[^&\s'\"]+", "access_token=***", str(text))


def paginate(url: str, params: dict, max_pages: int = 50, timeout: int = 60) -> list[dict]:
    """Paginate a Meta API endpoint with bounded retry/backoff. Returns flat list of results.

    Errors raised from here never contain the request URL, because the URL carries
    the access token.
    """
    out: list[dict] = []
    pages = 0
    backoff = 1
    failures = 0  # consecutive failed attempts on the current page
    while url and pages < max_pages:
        try:
            r = requests.get(url, params=params, timeout=timeout)
        except requests.exceptions.RequestException as e:
            failures += 1
            if failures > MAX_RETRIES:
                raise RuntimeError(
                    f"Could not reach Meta after {MAX_RETRIES} retries ({e.__class__.__name__})"
                ) from None
            logger.warning("Request error (%s), retrying in %ds", e.__class__.__name__, backoff)
            time.sleep(backoff)
            backoff = min(backoff * 2, 16)
            continue
        if r.status_code != 200:
            try:
                err = r.json().get("error", {}) or {}
            except ValueError:
                err = {}
            transient = (
                r.status_code == 429 or r.status_code >= 500
                or err.get("is_transient") or err.get("code") in TRANSIENT_CODES
            )
            if not transient:
                raise RuntimeError(
                    f"Meta API rejected the request ({r.status_code}, code {err.get('code')}): "
                    f"{scrub(err.get('message') or 'no message')}"
                )
            failures += 1
            if failures > MAX_RETRIES:
                raise RuntimeError(
                    f"Meta API kept failing ({r.status_code}, code {err.get('code')}); "
                    f"gave up after {MAX_RETRIES} retries"
                )
            # Throttling (400 with a rate-limit code) needs a longer wait than a 5xx blip.
            wait = backoff * 4 if r.status_code == 400 else backoff
            logger.warning("Meta API %s (code %s), retrying in %ds", r.status_code, err.get("code"), wait)
            time.sleep(wait)
            backoff = min(backoff * 2, 16)
            continue
        failures = 0
        data = r.json()
        if "error" in data:
            raise RuntimeError(f"Meta API error: {scrub(data['error'])}")
        out.extend(data.get("data", []))
        url = data.get("paging", {}).get("next")
        params = None  # Meta returns next URL with params already embedded
        pages += 1
        backoff = 1
    if pages >= max_pages:
        logger.warning("paginate hit max_pages=%d, may be truncated", max_pages)
    return out


def get_action(actions: list, name: str) -> float:
    """Extract a named action value (e.g. 'mobile_app_install') from the actions array."""
    for a in actions or []:
        if a.get("action_type") == name:
            try:
                return float(a.get("value", 0))
            except (TypeError, ValueError):
                return 0.0
    return 0.0


def get_conversion(conversions: list, name: str) -> float:
    """Extract a named conversion value (e.g. 'start_trial_total') from the conversions array."""
    return get_action(conversions, name)


def get_event_value(row: dict, event_name: str) -> float:
    """Look up an event by name in BOTH actions and conversions arrays.

    Meta returns the same event in different arrays depending on account type
    (e.g. omni_purchase is in actions for app accounts, conversions for web).
    Returns the first non-zero value found.
    """
    v = get_conversion(row.get("conversions") or [], event_name)
    if v:
        return v
    return get_action(row.get("actions") or [], event_name)


# Purchase action types, most complete first. omni_purchase already combines web,
# app and offline purchases, so the first type present is used alone, never summed.
PURCHASE_TYPES = [
    "omni_purchase", "purchase", "offsite_conversion.fb_pixel_purchase",
    "app_custom_event.fb_mobile_purchase", "onsite_web_purchase", "onsite_web_app_purchase",
]


def purchase_type(rows: list) -> str | None:
    """The purchase action type that carries value in these rows (first match in PURCHASE_TYPES)."""
    present = {a.get("action_type") for r in rows or [] for a in (r.get("action_values") or [])
               if float(a.get("value") or 0) > 0}
    return next((t for t in PURCHASE_TYPES if t in present), None)


def get_purchase_value(row: dict, ptype: str | None) -> float:
    """Purchase conversion value (revenue Meta attributes) for one row."""
    return get_action(row.get("action_values"), ptype) if ptype else 0.0


def get_purchases(row: dict, ptype: str | None) -> float:
    """Purchase count for the action type the value comes from.

    If Meta reports the value under one type and the count under another, fall
    back to the first purchase type that has a count (still one type, never a sum).
    """
    if not ptype:
        return 0.0
    for t in [ptype] + [x for x in PURCHASE_TYPES if x != ptype]:
        v = get_action(row.get("actions"), t)
        if v:
            return v
    return 0.0


# Currency metadata
# (symbol, decimal_places). Decimal places drive the API minor-unit OFFSET
# (10**decimals), NOT display precision (money always renders whole-number).
# Meta returns budget fields in the currency minor unit; zero-decimal currencies
# (JPY, KRW, ...) have offset 1, so dividing by 100 unconditionally is a 100x bug.
CURRENCY_META: dict[str, tuple[str, int]] = {
    "USD": ("$", 2), "EUR": ("€", 2), "GBP": ("£", 2), "CAD": ("$", 2),
    "AUD": ("$", 2), "NZD": ("$", 2), "SGD": ("$", 2), "HKD": ("$", 2),
    "INR": ("₹", 2), "BRL": ("R$", 2), "MXN": ("$", 2), "ZAR": ("R", 2),
    "CHF": ("CHF ", 2), "SEK": ("kr ", 2), "NOK": ("kr ", 2), "DKK": ("kr ", 2),
    "PLN": ("zł ", 2), "AED": ("AED ", 2), "SAR": ("SAR ", 2), "TRY": ("₺", 2),
    "THB": ("฿", 2), "IDR": ("Rp ", 2), "PHP": ("₱", 2), "MYR": ("RM ", 2),
    # Zero-decimal currencies (offset 1):
    "JPY": ("¥", 0), "KRW": ("₩", 0), "VND": ("₫", 0), "CLP": ("$", 0),
    "ISK": ("kr ", 0), "HUF": ("Ft ", 0), "TWD": ("NT$", 0), "COP": ("$", 0),
    "BIF": ("", 0), "DJF": ("", 0), "GNF": ("", 0), "KMF": ("", 0),
    "MGA": ("", 0), "PYG": ("₲", 0), "RWF": ("", 0), "UGX": ("", 0),
    "VUV": ("", 0), "XAF": ("", 0), "XOF": ("", 0), "XPF": ("", 0),
}


def currency_symbol(currency: str | None) -> str:
    """Display symbol for a currency code, or '' (caller appends the ISO code)."""
    return CURRENCY_META.get((currency or "").upper(), ("", 2))[0]


def currency_offset(currency: str | None) -> int:
    """Minor-unit offset (10**decimals): 100 for normal, 1 for zero-decimal currencies."""
    return 10 ** CURRENCY_META.get((currency or "").upper(), ("", 2))[1]


def month_start(d: date) -> date:
    """Return YYYY-MM-01 for a date."""
    return d.replace(day=1)


def months_back_from(today: date, n: int) -> date:
    """Return the date n months before today's month start."""
    y = today.year
    m = today.month - n
    while m <= 0:
        m += 12
        y -= 1
    return date(y, m, 1)


def complete_month_range(today: date, months: int) -> tuple[date, date]:
    """(first day, last day) spanning the last `months` COMPLETE calendar months."""
    return months_back_from(today, months), month_start(today) - timedelta(days=1)


def fmt_date(d: date) -> str:
    return d.isoformat()


def days_back_from(today: date, days: int) -> date:
    return today - timedelta(days=days)


def isoday(s: str) -> date:
    """Parse 'YYYY-MM-DD' to a date."""
    return datetime.strptime(s, "%Y-%m-%d").date()
