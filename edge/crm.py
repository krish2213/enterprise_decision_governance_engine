"""CRM: Zoho CRM (India data centre) through a per-push OAuth login.

EDGE_CRM_MODE selects the behaviour after a human approves a run:
- `off` (default): the decision is recorded; nothing is pushed.
- `zoho`: the approver logs in to Zoho (online access, no refresh token), the lead is
  upserted with that one access token, and the token is revoked. No token is stored
  anywhere: not in the database, the workflow checkpoint, the logs or the response.

The mock adapter is a test fake only. Endpoints, scopes and response fields marked
VERIFY are checked on the first real push (docs/BLOCKERS.md B6).
"""

from __future__ import annotations

import hashlib
import logging
import os
import threading
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urlencode, urlparse

logger = logging.getLogger("edge")

CRM_MODES = ("off", "zoho")

# Optional custom Lead fields (API names). Written only with ZOHO_CUSTOM_FIELDS=on,
# after the owner has created them in Zoho CRM; score, verdict and run id are always
# in the Description as well.
FIELD_SCORE = "EDGE_Score"  # decimal, 0..1
FIELD_VERDICT = "EDGE_Verdict"  # single line
FIELD_RUN_ID = "EDGE_Run_ID"  # single line

# India data centre only in this release. One place to change for another region.
ZOHO_DC = "in"
ACCOUNTS_HOST = f"accounts.zoho.{ZOHO_DC}"
API_HOST = f"www.zohoapis.{ZOHO_DC}"
AUTH_URL = f"https://{ACCOUNTS_HOST}/oauth/v2/auth"
TOKEN_URL = f"https://{ACCOUNTS_HOST}/oauth/v2/token"
REVOKE_URL = f"https://{ACCOUNTS_HOST}/oauth/v2/token/revoke"  # VERIFY for access tokens
# VERIFY: minimal scopes for Leads upsert (create + update) and reading the current user.
SCOPES = "ZohoCRM.modules.leads.CREATE,ZohoCRM.modules.leads.UPDATE,ZohoCRM.users.READ"


class CrmConfigError(RuntimeError):
    pass


class CrmLoginRefused(RuntimeError):
    """The Zoho login cannot be used (wrong data centre, denied, bad response)."""


def crm_mode() -> str:
    mode = (os.getenv("EDGE_CRM_MODE") or "off").strip().lower()
    if mode not in CRM_MODES:
        raise CrmConfigError(f"Unknown EDGE_CRM_MODE '{mode}' (use off or zoho)")
    return mode


def custom_fields_enabled() -> bool:
    return (os.getenv("ZOHO_CUSTOM_FIELDS") or "off").strip().lower() == "on"


@dataclass
class Lead:
    org_name: str
    run_id: str
    score: float | None
    classification: str
    description: str


def lead_status(classification: str) -> str:
    return "Pre-Qualified" if classification == "proceed" else "Not Qualified"


def build_description(
    org_name: str, score, classification: str, dimensions=None, suitability="", positioning=""
) -> str:
    dims = ", ".join(dimensions or []) or "none"
    score_txt = f"{score:.2f}" if score is not None else "insufficient evidence"
    return (
        f"EDGE compatibility score: {score_txt}\n"
        f"Verdict: {classification}\n"
        f"Reviewed dimensions: {dims}\n\n"
        f"Suitability: {suitability or 'not available'}\n\n"
        f"Positioning: {positioning or 'not available'}"
    )


class CrmAdapter(Protocol):
    def push_lead(self, lead: Lead) -> dict: ...


class MockCrmAdapter:
    """In-memory CRM with an upsert keyed by company name. Test fake only."""

    def __init__(self):
        self._leads: dict[str, dict] = {}
        self._lock = threading.Lock()

    def push_lead(self, lead: Lead) -> dict:
        key = lead.org_name.strip().casefold()
        with self._lock:
            action = "updated" if key in self._leads else "created"
            lead_id = "mock-" + hashlib.sha256(key.encode()).hexdigest()[:12]
            self._leads[key] = {"id": lead_id, "lead": lead}
        return {
            "status": "success",
            "zoho_lead_id": lead_id,
            "action": action,
            "org_name": lead.org_name,
            "lead_status": lead_status(lead.classification),
            "score": lead.score,
            "adapter": "mock",
        }


def _http_default():
    import requests

    return requests.Session()


class ZohoCrmAdapter:
    """Zoho CRM v2 Leads upsert with one caller-supplied access token."""

    def __init__(self, access_token: str, api_domain: str, http=None, custom_fields=False):
        self._token = access_token
        self.api_base = api_domain.rstrip("/") + "/crm/v2"
        self._http = http or _http_default()
        self._custom = custom_fields

    def _record(self, lead: Lead) -> dict:
        rec = {
            "Last_Name": lead.org_name,
            "Company": lead.org_name,
            "Lead_Source": "Web Site",
            "Lead_Status": lead_status(lead.classification),
            "Description": lead.description,
        }
        if self._custom:
            rec[FIELD_VERDICT] = lead.classification
            rec[FIELD_RUN_ID] = lead.run_id
            if lead.score is not None:
                rec[FIELD_SCORE] = lead.score
        return rec

    def push_lead(self, lead: Lead) -> dict:
        # VERIFY: Zoho CRM v2 upsert with duplicate_check_fields.
        resp = self._http.post(
            f"{self.api_base}/Leads/upsert",
            headers={"Authorization": f"Zoho-oauthtoken {self._token}"},
            json={"data": [self._record(lead)], "duplicate_check_fields": ["Company"]},
            timeout=15,
        )
        resp.raise_for_status()
        item = (resp.json().get("data") or [{}])[0]
        if item.get("status") != "success":
            raise RuntimeError(f"Zoho upsert not successful: code={item.get('code')}")
        return {
            "status": "success",
            "zoho_lead_id": (item.get("details") or {}).get("id"),
            "action": "updated" if item.get("action") == "update" else "created",
            "org_name": lead.org_name,
            "lead_status": lead_status(lead.classification),
            "score": lead.score,
            "adapter": "zoho",
        }


class ZohoOAuth:
    """Zoho accounts (India): authorize URL, code exchange, current user, revoke."""

    def __init__(self, env=None, http=None):
        env = os.environ if env is None else env
        missing = [
            k
            for k in ("ZOHO_CLIENT_ID", "ZOHO_CLIENT_SECRET", "ZOHO_REDIRECT_URI")
            if not (env.get(k) or "").strip()
        ]
        if missing:
            raise CrmConfigError(f"Missing Zoho settings: {missing}")
        self._client_id = env["ZOHO_CLIENT_ID"].strip()
        self._client_secret = env["ZOHO_CLIENT_SECRET"].strip()
        self.redirect_uri = env["ZOHO_REDIRECT_URI"].strip()
        self._http = http or _http_default()

    def authorize_url(self, state: str) -> str:
        return (
            AUTH_URL
            + "?"
            + urlencode(
                {
                    "scope": SCOPES,
                    "client_id": self._client_id,
                    "response_type": "code",
                    "access_type": "online",  # no refresh token is issued
                    "redirect_uri": self.redirect_uri,
                    "state": state,
                    "prompt": "consent",
                }
            )
        )

    @staticmethod
    def check_data_centre(location: str | None, accounts_server: str | None) -> None:
        """Refuse a login from any data centre other than India."""
        host = urlparse(accounts_server or "").hostname or ""
        if (location or "").strip().lower() != ZOHO_DC or host != ACCOUNTS_HOST:
            raise CrmLoginRefused(
                "India accounts only: log in with a Zoho account in the India data centre "
                "(accounts.zoho.in)."
            )

    def exchange(self, code: str) -> tuple[str, str]:
        """Authorization code -> (access_token, api_domain). Never logs the token."""
        resp = self._http.post(
            TOKEN_URL,
            data={
                "grant_type": "authorization_code",
                "client_id": self._client_id,
                "client_secret": self._client_secret,
                "redirect_uri": self.redirect_uri,
                "code": code,
            },
            timeout=10,
        )
        resp.raise_for_status()
        body = resp.json()
        token = body.get("access_token")
        if not token:
            raise CrmLoginRefused(f"Zoho token exchange failed: {body.get('error', 'no token')}")
        api_domain = body.get("api_domain") or f"https://{API_HOST}"
        if urlparse(api_domain).hostname != API_HOST:
            # The token must only ever be sent to the India API host.
            self.revoke(token)
            raise CrmLoginRefused("India accounts only: Zoho returned a non-India API domain.")
        return token, api_domain

    def current_user(self, token: str, api_domain: str) -> dict:
        """{'email', 'name'} of the Zoho user who logged in (the approver)."""
        resp = self._http.get(
            api_domain.rstrip("/") + "/crm/v2/users",
            params={"type": "CurrentUser"},
            headers={"Authorization": f"Zoho-oauthtoken {token}"},
            timeout=10,
        )
        resp.raise_for_status()
        users = resp.json().get("users") or [{}]
        return {"email": users[0].get("email"), "name": users[0].get("full_name")}

    def revoke(self, token: str) -> bool:
        try:
            resp = self._http.post(REVOKE_URL, params={"token": token}, timeout=10)
            return 200 <= resp.status_code < 300
        except Exception:
            logger.warning("Zoho token revoke failed", exc_info=True)
            return False


def push_with_code(oauth: ZohoOAuth, code: str, lead: Lead, http=None) -> dict:
    """Exchange the code, read the approver, upsert the lead, revoke the token.
    Never raises; the result holds no token."""
    token = None
    approver: dict = {}
    try:
        token, api_domain = oauth.exchange(code)
        try:
            approver = oauth.current_user(token, api_domain)
        except Exception:
            logger.warning("Zoho current user lookup failed", exc_info=True)
        adapter = ZohoCrmAdapter(
            token, api_domain, http=http or oauth._http, custom_fields=custom_fields_enabled()
        )
        result = adapter.push_lead(lead)
    except Exception as e:
        from error_handler import log_error

        log_error("crm", "zoho_push", e, {"org_name": lead.org_name, "run_id": lead.run_id})
        result = {
            "status": "failed",
            "org_name": lead.org_name,
            "error": f"{type(e).__name__}: {e}",
            "adapter": "zoho",
        }
    finally:
        revoked = oauth.revoke(token) if token else False
    result["approver"] = approver
    result["token_revoked"] = revoked
    return result
