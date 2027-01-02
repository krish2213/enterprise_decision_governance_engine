"""CRM: Zoho CRM through one OAuth sign-in per sync.

EDGE_CRM_MODE selects the behaviour after a human approves a run:
- `off` (default): the decision is recorded; nothing is sent.
- `zoho`: the approver signs in to Zoho (online access, no refresh token); edge/sync.py
  creates or updates one lead with that access token, attaches the final report and revokes
  the token. The token lives in memory only: never in the database, the workflow checkpoint,
  the logs or a response.

What is known from Zoho's docs but not yet seen in a real sync is marked VERIFY
(docs/BLOCKERS.md B6).
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import quote, urlencode, urlparse

from edge.errors import safe_message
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

# The Zoho regions edge works with, in one place: the sign-in, the API and the CRM pages of
# each. The page lists their names; a sign-in from any other region is refused.
ZOHO_REGIONS = {
    "in": {
        "name": "India",
        "accounts": "accounts.zoho.in",
        "api": "www.zohoapis.in",
        "crm": "https://crm.zoho.in",
    },
}
HOME = "in"  # where the sign-in starts
# A lead's own page, without an organisation number.
ZOHO_LEAD_URL = "{crm}/crm/EntityInfo.do?module=Leads&id={lead_id}"
# VERIFY: exactly what a sync needs, nothing wider.
SCOPES = ",".join(
    (
        "ZohoCRM.modules.leads.CREATE",
        "ZohoCRM.modules.leads.UPDATE",
        "ZohoCRM.modules.leads.READ",
        "ZohoCRM.modules.attachments.CREATE",
        "ZohoSearch.securesearch.READ",
        "ZohoCRM.users.READ",
    )
)


class CrmConfigError(RuntimeError):
    pass


class CrmLoginRefused(RuntimeError):
    """The Zoho account belongs to a region edge does not work with."""


class ZohoProblem(RuntimeError):
    """Zoho refused a request or did not answer: its own message and code and the HTTP
    status, already cleaned. `no_answer`: nobody knows whether Zoho did it."""

    def __init__(self, message: str, code=None, http_status=None, no_answer: bool = False):
        super().__init__(message)
        self.message, self.code, self.http_status = message, code, http_status
        self.no_answer = no_answer


def crm_mode() -> str:
    mode = (os.getenv("EDGE_CRM_MODE") or "off").strip().lower()
    if mode not in CRM_MODES:
        raise CrmConfigError(f"Unknown EDGE_CRM_MODE '{mode}' (use off or zoho)")
    return mode


def lead_url(lead_id: str, region: str | None = None) -> str:
    crm = ZOHO_REGIONS.get(region or HOME, ZOHO_REGIONS[HOME])["crm"]
    return ZOHO_LEAD_URL.format(crm=crm, lead_id=quote(str(lead_id), safe=""))


def saved_lead(zoho: dict | None) -> str | None:
    """The real Zoho lead id of a saved sync, or None. Nothing is made up."""
    z = zoho or {}
    real = z.get("adapter") == "zoho" and z.get("status") == "success"
    return str(z["zoho_lead_id"]) if real and z.get("zoho_lead_id") else None


def crm_lead(zoho: dict | None) -> dict:
    """The synced lead for the page: its status, its Zoho id and the link to it."""
    lead_id = saved_lead(zoho)
    return {
        "status": (zoho or {}).get("status"),
        "lead_id": lead_id,
        "link": lead_url(lead_id, zoho.get("region")) if lead_id else None,
    }


def crm_status() -> dict:
    """What approving a run can lead to, for the Decide page: the mode, whether a lead can be
    sent, the regions, and a plain message. No setting value beyond the mode's name. A mode
    the server does not know is shown as invalid, never as off."""
    try:
        mode = crm_mode()
    except CrmConfigError:
        mode, message = "invalid", "The CRM setting (EDGE_CRM_MODE) is not valid."
    else:
        message = (
            "After an approval, the approver can sign in to Zoho CRM and sync this lead."
            if mode == "zoho"
            else "Zoho sync is off: a decision is recorded and nothing is sent."
        )
    return {
        "mode": mode,
        "sends": mode == "zoho",
        "regions": [r["name"] for r in ZOHO_REGIONS.values()],
        "message": message,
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
    """What is saved about the lead that was sent."""
    return {"fields": fields, "parts": lead.parts}


DUPLICATE_CHECK = ["Company"]  # an existing lead with the same company is updated


# An existing lead keeps its own: the sales team may have changed them.
KEPT = ("Last_Name", "Lead_Status", "Lead_Source")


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
    """What a sync would send now: the module, how duplicates are handled and the fields,
    from the same code as the sync. Nothing is sent."""
    custom = custom_fields_enabled()
    return {
        "module": "Leads",
        "operation": "upsert",
        "duplicate_check_fields": list(DUPLICATE_CHECK),
        "custom_fields": custom,
        "fields": lead_record(lead, custom),
    }


def _http_default():
    import requests

    return requests.Session()


NO_ANSWER = "Zoho did not answer in time."


def _call(http, method: str, url: str, secrets: tuple = (), **kw) -> tuple[dict, int]:
    """One request to Zoho: (its JSON, the HTTP status). Every refusal and every missing
    answer becomes a ZohoProblem whose text holds none of `secrets`."""
    import requests

    kw.setdefault("timeout", 15)
    try:
        resp = getattr(http, method)(url, **kw)
    except requests.RequestException:  # its text can hold the address; not kept
        raise ZohoProblem(NO_ANSWER, no_answer=True) from None
    status = resp.status_code
    if status == 204:  # a search without a result
        return {}, status
    try:
        body = resp.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise ZohoProblem("Zoho's answer could not be read.", None, status)
    rows = body.get("data")
    item = rows[0] if isinstance(rows, list) and rows and isinstance(rows[0], dict) else body
    if status >= 400 or item.get("status") == "error" or body.get("error"):

        def clean(x):
            for s in secrets:
                x = str(x or "").replace(s, "[REDACTED]")
            return safe_message(x)[:300] if x else None

        said = item.get("message") or body.get("error_description") or body.get("error")
        code = item.get("code") or body.get("error")
        raise ZohoProblem(clean(said) or "Zoho gave no message.", clean(code), status)
    return body, status


def _key(name) -> str:
    """A whole company name, for comparing: case and spaces do not count."""
    return "".join(str(name or "").split()).casefold()


def _when(text) -> float:
    try:
        return datetime.fromisoformat(str(text)).timestamp()
    except ValueError:
        return 0.0


SEARCH_PAGES = 5  # of 200 leads each


class ZohoCrm:
    """Zoho CRM v2 with one access token. VERIFY: every address and field name."""

    def __init__(self, token: str, api_domain: str, http=None, region: str = HOME):
        self._secrets = (token,)
        self._headers = {"Authorization": f"Zoho-oauthtoken {token}"}
        self._base = api_domain.rstrip("/") + "/crm/v2"
        self._http = http or _http_default()
        self.region = region

    def _ask(self, method: str, path: str, **kw) -> dict:
        url = self._base + path
        return _call(self._http, method, url, self._secrets, headers=self._headers, **kw)[0]

    def user(self) -> dict:
        """{'email', 'name'} of the Zoho user who signed in."""
        users = self._ask("get", "/users", params={"type": "CurrentUser"}).get("users") or [{}]
        return {"email": users[0].get("email"), "name": users[0].get("full_name")}

    def find(self, company: str) -> dict | None:
        """The last changed lead of this very company. Zoho's "equals" also returns names
        that only contain the words, so the whole name is compared here."""
        safe = "".join(f"\\{c}" if c in "\\(),:" else c for c in company)
        found = []
        for page in range(1, SEARCH_PAGES + 1):
            params = {"criteria": f"(Company:equals:{safe})", "page": page, "per_page": 200}
            body = self._ask("get", "/Leads/search", params=params)
            rows = body.get("data") or []
            found += [r for r in rows if r.get("id") and _key(r.get("Company")) == _key(company)]
            if not (body.get("info") or {}).get("more_records"):
                break
        return max(found, key=lambda r: _when(r.get("Modified_Time")), default=None)

    def sync(self, lead: Lead) -> dict:
        """Update the company's lead, or create one; the result to save, without a token."""
        record = lead_record(lead, custom_fields_enabled())
        status = record["Lead_Status"]
        if there := self.find(lead.org_name):
            record = {k: v for k, v in record.items() if k not in KEPT}
            status = there.get("Lead_Status")
            body = self._ask("put", f"/Leads/{there['id']}", json={"data": [record]})
            updated = True
        else:
            body = self._ask(
                "post",
                "/Leads/upsert",
                json={"data": [record], "duplicate_check_fields": DUPLICATE_CHECK},
            )
            updated = (body.get("data") or [{}])[0].get("action") == "update"
        details = (body.get("data") or [{}])[0].get("details") or {}
        lead_id = details.get("id") or (there or {}).get("id")
        if not lead_id:
            raise ZohoProblem("Zoho returned no lead ID.", no_answer=True)
        by = details.get("Modified_By" if updated else "Created_By") or {}
        return {
            "status": "success",
            "adapter": "zoho",
            "region": self.region,
            "zoho_lead_id": str(lead_id),
            "action": "updated" if updated else "created",
            "org_name": lead.org_name,
            "outcome": lead.outcome,
            "lead_status": status,
            "sent_at": details.get("Modified_Time" if updated else "Created_Time"),
            "approver": {"name": by.get("name"), "email": None},
        } | sent_record(lead, record)

    def attach(self, lead_id: str, name: str, pdf: bytes) -> None:
        files = {"file": (name, pdf, "application/pdf")}
        self._ask("post", f"/Leads/{lead_id}/Attachments", files=files, timeout=30)


class ZohoOAuth:
    """Zoho accounts: the sign-in address, the code exchange and the revocation."""

    def __init__(self, env=None, http=None, region: str = HOME):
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
        self.region = region
        self._hosts = ZOHO_REGIONS[region]
        self._oauth = f"https://{self._hosts['accounts']}/oauth/v2"
        self.http = http or _http_default()

    def authorize_url(self, state: str) -> str:
        asked = {
            "scope": SCOPES,
            "client_id": self._client_id,
            "response_type": "code",
            "access_type": "online",  # no refresh token is issued
            "redirect_uri": self.redirect_uri,
            "state": state,
            "prompt": "consent",
        }
        return f"{self._oauth}/auth?{urlencode(asked)}"

    def check_region(self, location: str | None, accounts_server: str | None) -> None:
        """Refuse a sign-in from any region but this one."""
        host = urlparse(accounts_server or "").hostname or ""
        if (location or "").strip().lower() != self.region or host != self._hosts["accounts"]:
            raise CrmLoginRefused("This Zoho account is from another region.")

    def exchange(self, code: str) -> tuple[str, str]:
        """Authorization code -> (access token, API address). Never logs either."""
        body, status = _call(
            self.http,
            "post",
            f"{self._oauth}/token",
            (code, self._client_secret),
            data={
                "grant_type": "authorization_code",
                "client_id": self._client_id,
                "client_secret": self._client_secret,
                "redirect_uri": self.redirect_uri,
                "code": code,
            },
            timeout=10,
        )
        token = body.get("access_token")
        if not token:
            raise ZohoProblem("Zoho gave no access.", None, status)
        api_domain = body.get("api_domain") or f"https://{self._hosts['api']}"
        if urlparse(api_domain).hostname != self._hosts["api"]:
            self.revoke(token)  # it must only ever be sent to this region's API
            raise CrmLoginRefused("This Zoho account is from another region.")
        return token, api_domain

    def revoke(self, token: str) -> bool:
        """End the token's life, with one more try. VERIFY for access tokens."""
        for _ in range(2):
            try:
                resp = self.http.post(
                    f"{self._oauth}/token/revoke", params={"token": token}, timeout=10
                )
                if 200 <= resp.status_code < 300:
                    return True
                reason = f"HTTP {resp.status_code}"
            except Exception as e:  # its text holds the token: only the type is logged
                reason = type(e).__name__
            logger.warning("revoking the Zoho token did not work: %s", reason)
        return False
