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
from datetime import datetime, timezone
from typing import Protocol
from urllib.parse import urlencode, urlparse

from edge.lead_text import description_text

logger = logging.getLogger("edge")

CRM_MODES = ("off", "zoho")

# Optional custom Lead fields (API names). Written only with ZOHO_CUSTOM_FIELDS=on,
# after the owner has created them in Zoho CRM. The Description never holds the run id or
# the cross-check status (decision 0022).
FIELD_SCORE = "EDGE_Score"  # decimal 0..1; rubric-v1 runs only, empty for outcome runs
FIELD_VERDICT = "EDGE_Verdict"  # single line: the outcome
FIELD_CHECK_STATUS = "EDGE_Check_Status"  # Cross-checked | Partly cross-checked | Not cross-checked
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


# The link to a lead in Zoho CRM (India), with {lead_id}. None until a real push confirms
# the format (docs/BLOCKERS.md B6); until then only the lead id is returned, never a link.
ZOHO_LEAD_URL: str | None = None


def crm_lead(zoho: dict | None) -> dict:
    """The pushed lead for the UI: its status, the real Zoho lead id, and a link only when
    the link format is confirmed. A test fake's lead (adapter "mock"), a failed push or a
    push without an id gives no id: nothing is made up."""
    z = zoho or {}
    real = z.get("adapter") == "zoho" and z.get("status") == "success" and z.get("zoho_lead_id")
    lead_id = str(z["zoho_lead_id"]) if real else None
    link = ZOHO_LEAD_URL.format(lead_id=lead_id) if lead_id and ZOHO_LEAD_URL else None
    if link:
        reason = None
    elif lead_id:
        reason = "The Zoho lead link format is not confirmed yet."
    else:
        reason = "No lead has been pushed to Zoho CRM."
    return {"status": z.get("status"), "lead_id": lead_id, "link": link, "link_reason": reason}


def crm_status() -> dict:
    """What approving a run will do, for the Approval screen (owner, 2026-12-26): the
    mode, whether a lead is really sent, and a plain message. No setting values beyond
    the mode name. A mode the server does not know is shown as invalid, never as off."""
    try:
        mode = crm_mode()
    except CrmConfigError:
        return {
            "mode": "invalid",
            "sends": False,
            "message": "The CRM setting (EDGE_CRM_MODE) is not valid; approving will fail "
            "until it is fixed.",
        }
    if mode == "zoho":
        return {
            "mode": "zoho",
            "sends": True,
            "message": "Approving asks the approver to log in to Zoho CRM (India), then "
            "sends this lead to Zoho.",
        }
    return {
        "mode": "off",
        "sends": False,
        "message": "CRM push is off: approving records the decision and sends nothing.",
    }


def custom_fields_enabled() -> bool:
    return (os.getenv("ZOHO_CUSTOM_FIELDS") or "off").strip().lower() == "on"


@dataclass
class Lead:
    org_name: str
    run_id: str
    outcome: str  # the decision 0012 outcome, or a rubric-v1 classification
    check_status: str
    parts: dict  # the Description as data (edge/lead_text.lead_parts)
    score: float | None = None  # rubric-v1 runs only
    email: str | None = None
    website: str | None = None  # the contact page
    employees: int | None = None

    @property
    def description(self) -> str:
        return description_text(self.parts)


# Zoho's standard Lead_Status values for each outcome. A rubric-v1 run keeps its old mapping.
LEAD_STATUS = {
    "Pursue": "Pre-Qualified",
    "Qualify Further": "Not Contacted",
    "Monitor": "Contact in Future",
    "Do Not Pursue": "Not Qualified",
    "Insufficient Evidence": "Not Contacted",
    "proceed": "Pre-Qualified",
}


def lead_status(outcome: str) -> str:
    return LEAD_STATUS.get(outcome, "Not Qualified")


def sent_record(lead: Lead, fields: dict) -> dict:
    """What is saved with the result of a lead that was sent."""
    return {
        "fields": fields,
        "parts": lead.parts,
        "sent_at": datetime.now(timezone.utc).isoformat(),
    }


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
            "lead_status": lead_status(lead.outcome),
            "outcome": lead.outcome,
            "adapter": "mock",
        } | sent_record(lead, lead_record(lead, False))


def _http_default():
    import requests

    return requests.Session()


DUPLICATE_CHECK = ["Company"]  # an existing lead with the same company is updated


def lead_record(lead: Lead, custom_fields: bool) -> dict:
    """The exact Lead record sent to Zoho. The send and the preview both use it."""
    rec = {
        "Last_Name": lead.org_name,
        "Company": lead.org_name,
        "Lead_Source": "Web Research",
        "Lead_Status": lead_status(lead.outcome),
        "Email": lead.email,
        "Website": lead.website,
        "No_of_Employees": lead.employees,
        "Description": lead.description,
    }
    rec = {k: v for k, v in rec.items() if v not in (None, "")}  # a missing value is not sent
    if custom_fields:
        rec[FIELD_VERDICT] = lead.outcome
        rec[FIELD_CHECK_STATUS] = lead.check_status
        rec[FIELD_RUN_ID] = lead.run_id
        if lead.score is not None:  # rubric-v1 runs only
            rec[FIELD_SCORE] = lead.score
    return rec


def lead_preview(lead: Lead) -> dict:
    """What a push would send now: the module, how duplicates are handled and the fields,
    from the same code as the push. Nothing is sent."""
    custom = custom_fields_enabled()
    return {
        "module": "Leads",
        "operation": "upsert",
        "duplicate_check_fields": list(DUPLICATE_CHECK),
        "custom_fields": custom,
        "fields": lead_record(lead, custom),
    }


class ZohoCrmAdapter:
    """Zoho CRM v2 Leads upsert with one caller-supplied access token."""

    def __init__(self, access_token: str, api_domain: str, http=None, custom_fields=False):
        self._token = access_token
        self.api_base = api_domain.rstrip("/") + "/crm/v2"
        self._http = http or _http_default()
        self._custom = custom_fields

    def _record(self, lead: Lead) -> dict:
        return lead_record(lead, self._custom)

    def push_lead(self, lead: Lead) -> dict:
        # VERIFY: Zoho CRM v2 upsert with duplicate_check_fields.
        record = self._record(lead)
        resp = self._http.post(
            f"{self.api_base}/Leads/upsert",
            headers={"Authorization": f"Zoho-oauthtoken {self._token}"},
            json={"data": [record], "duplicate_check_fields": DUPLICATE_CHECK},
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
            "lead_status": lead_status(lead.outcome),
            "outcome": lead.outcome,
            "adapter": "zoho",
        } | sent_record(lead, record)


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
