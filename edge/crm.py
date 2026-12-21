"""CRM adapters. Default is the mock adapter; Zoho is used only when
EDGE_CRM_MODE=zoho is set explicitly (local use; never in public deployments)."""

from __future__ import annotations

import hashlib
import logging
import os
import threading
import time
from dataclasses import dataclass
from typing import Protocol

logger = logging.getLogger("edge")

# Custom fields the owner must create in Zoho CRM (Leads module) with these API names.
# They replace v1's misuse of the standard Rating picklist.
FIELD_SCORE = "EDGE_Score"  # decimal, 0..1
FIELD_VERDICT = "EDGE_Verdict"  # single line: proceed | do_not_proceed | insufficient_evidence
FIELD_RUN_ID = "EDGE_Run_ID"  # single line

# Zoho data-centre domain suffixes. VERIFY against Zoho's current multi-DC docs.
ZOHO_REGIONS = {"com", "eu", "in", "com.au", "jp", "ca", "com.cn", "sa"}


class CrmConfigError(RuntimeError):
    pass


@dataclass
class Lead:
    org_name: str
    run_id: str
    score: float | None
    classification: str
    description: str


def lead_status(classification: str) -> str:
    return "Pre-Qualified" if classification == "proceed" else "Not Qualified"


class CrmAdapter(Protocol):
    def push_lead(self, lead: Lead) -> dict: ...


class MockCrmAdapter:
    """In-memory CRM with an upsert keyed by company name. Used by default."""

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


class ZohoCrmAdapter:
    """Zoho CRM v2 Leads upsert with a cached access token."""

    def __init__(self, env=None, http=None, clock=time.time):
        env = os.environ if env is None else env
        missing = [
            k
            for k in ("ZOHO_CLIENT_ID", "ZOHO_CLIENT_SECRET", "ZOHO_REFRESH_TOKEN")
            if not env.get(k)
        ]
        if missing:
            raise CrmConfigError(f"Missing Zoho settings: {missing}")
        region = (env.get("ZOHO_REGION") or "com").strip().lower()
        if region not in ZOHO_REGIONS:
            raise CrmConfigError(
                f"Unknown ZOHO_REGION '{region}'. Use one of {sorted(ZOHO_REGIONS)}."
            )
        self._creds = {
            k: env[k] for k in ("ZOHO_CLIENT_ID", "ZOHO_CLIENT_SECRET", "ZOHO_REFRESH_TOKEN")
        }
        self.accounts_url = f"https://accounts.zoho.{region}/oauth/v2/token"
        self.api_base = f"https://www.zohoapis.{region}/crm/v2"
        if http is None:
            import requests

            http = requests.Session()
        self._http = http
        self._clock = clock
        self._token: str | None = None
        self._expires_at = 0.0
        self._lock = threading.Lock()

    def _access_token(self) -> str:
        with self._lock:
            if self._token and self._clock() < self._expires_at - 60:
                return self._token
            resp = self._http.post(
                self.accounts_url,
                params={
                    "grant_type": "refresh_token",
                    "client_id": self._creds["ZOHO_CLIENT_ID"],
                    "client_secret": self._creds["ZOHO_CLIENT_SECRET"],
                    "refresh_token": self._creds["ZOHO_REFRESH_TOKEN"],
                },
                timeout=10,
            )
            resp.raise_for_status()
            body = resp.json()
            token = body.get("access_token")
            if not token:
                raise RuntimeError("Zoho token response had no access_token")
            self._token = token
            self._expires_at = self._clock() + float(body.get("expires_in", 3600))
            return token

    def _record(self, lead: Lead) -> dict:
        rec = {
            "Last_Name": lead.org_name,
            "Company": lead.org_name,
            "Lead_Source": "Web Site",
            "Lead_Status": lead_status(lead.classification),
            "Description": lead.description,
            FIELD_VERDICT: lead.classification,
            FIELD_RUN_ID: lead.run_id,
        }
        if lead.score is not None:
            rec[FIELD_SCORE] = lead.score
        return rec

    def push_lead(self, lead: Lead) -> dict:
        try:
            token = self._access_token()
            # VERIFY endpoint: Zoho CRM v2 upsert with duplicate_check_fields.
            resp = self._http.post(
                f"{self.api_base}/Leads/upsert",
                headers={"Authorization": f"Zoho-oauthtoken {token}"},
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
        except Exception as e:
            from error_handler import log_error

            log_error(
                "crm",
                "ZohoCrmAdapter.push_lead",
                e,
                {"org_name": lead.org_name, "run_id": lead.run_id},
            )
            return {
                "status": "failed",
                "org_name": lead.org_name,
                "error": f"{type(e).__name__}: {e}",
                "adapter": "zoho",
            }


_mock_singleton = MockCrmAdapter()


def get_crm_adapter() -> CrmAdapter:
    mode = (os.getenv("EDGE_CRM_MODE") or "mock").strip().lower()
    if mode == "mock":
        return _mock_singleton
    if mode == "zoho":
        return ZohoCrmAdapter()
    raise CrmConfigError(f"Unknown EDGE_CRM_MODE '{mode}' (use mock or zoho)")
