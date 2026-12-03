"""Shared utilities for the Meta account-structure-audit engine.

Loads credentials, paginates Meta API responses, extracts named actions/conversions.
No business logic here.
"""
import os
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


def paginate(url: str, params: dict, max_pages: int = 50, timeout: int = 60) -> list[dict]:
    """Paginate a Meta API endpoint with retry/backoff. Returns flat list of results."""
    out: list[dict] = []
    pages = 0
    backoff = 1
    failures = 0  # consecutive failed attempts on the current page
    while url and pages < max_pages:
        try:
            r = requests.get(url, params=params, timeout=timeout)
            if r.status_code == 429 or (500 <= r.status_code < 600):
                failures += 1
                if failures > MAX_RETRIES:
                    raise RuntimeError(f"Meta API kept returning {r.status_code}; gave up after {MAX_RETRIES} retries")
                logger.warning("Meta API %s, retrying in %ds", r.status_code, backoff)
                time.sleep(backoff)
                backoff = min(backoff * 2, 16)
                continue
            if r.status_code == 400:
                # A 400 is a request Meta will never accept (bad field, no permission):
                # surface Meta's own message instead of retrying.
                try:
                    msg = r.json().get("error", {}).get("message", "")
                except ValueError:
                    msg = ""
                raise RuntimeError(f"Meta API rejected the request (400). {msg}")
            r.raise_for_status()
        except requests.exceptions.RequestException as e:
            failures += 1
            if failures > MAX_RETRIES:
                raise
            logger.warning(
                "Request error (%s), retrying in %ds",
                e.__class__.__name__,
                backoff,
            )
            time.sleep(backoff)
            backoff = min(backoff * 2, 16)
            continue
        failures = 0
        data = r.json()
        if "error" in data:
            raise RuntimeError(f"Meta API error: {data['error']}")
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
