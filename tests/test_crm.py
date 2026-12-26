"""Zoho CRM (India) per-push OAuth and the lead upsert, with fake HTTP only."""

from urllib.parse import parse_qs, urlparse

import pytest

from edge import crm

LEAD = crm.Lead(
    org_name="Acme",
    run_id="r" * 32,
    outcome="Do Not Pursue",
    check_status="Not cross-checked",
    description="d",
)
ENV = {
    "ZOHO_CLIENT_ID": "id",
    "ZOHO_CLIENT_SECRET": "secret",
    "ZOHO_REDIRECT_URI": "https://edge.example/api/crm/zoho/callback",
}
TOKEN = "SECRET-ACCESS-TOKEN"


class FakeResponse:
    def __init__(self, payload, status=200):
        self.payload, self.status_code = payload, status

    def json(self):
        return self.payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeHttp:
    def __init__(
        self,
        upsert_action="insert",
        token_status=200,
        api_domain="https://www.zohoapis.in",
        upsert_status=200,
    ):
        self.calls = []
        self.upsert_action, self.token_status = upsert_action, token_status
        self.api_domain, self.upsert_status = api_domain, upsert_status

    def post(self, url, **kw):
        self.calls.append(("POST", url, kw))
        if url.endswith("/oauth/v2/token"):
            return FakeResponse(
                {"access_token": TOKEN, "api_domain": self.api_domain, "expires_in": 3600},
                self.token_status,
            )
        if url.endswith("/oauth/v2/token/revoke"):
            return FakeResponse({"status": "success"})
        item = {
            "status": "success",
            "code": "SUCCESS",
            "action": self.upsert_action,
            "details": {"id": "123"},
        }
        return FakeResponse({"data": [item]}, self.upsert_status)

    def get(self, url, **kw):
        self.calls.append(("GET", url, kw))
        return FakeResponse({"users": [{"email": "owner@example.com", "full_name": "Owner"}]})

    def urls(self, part):
        return [u for _, u, _ in self.calls if part in u]


def oauth(http=None):
    return crm.ZohoOAuth(env=ENV, http=http or FakeHttp())


# ── mode and settings ─────────────────────────────────────────────────────────
def test_crm_mode_defaults_to_off_and_rejects_unknown(monkeypatch):
    monkeypatch.delenv("EDGE_CRM_MODE", raising=False)
    assert crm.crm_mode() == "off"
    monkeypatch.setenv("EDGE_CRM_MODE", " ZOHO ")
    assert crm.crm_mode() == "zoho"
    for bad in ("mock", "bogus"):
        monkeypatch.setenv("EDGE_CRM_MODE", bad)
        with pytest.raises(crm.CrmConfigError):
            crm.crm_mode()


def test_missing_oauth_settings_named_without_values():
    with pytest.raises(crm.CrmConfigError) as e:
        crm.ZohoOAuth(env={"ZOHO_CLIENT_SECRET": "secret"}, http=FakeHttp())
    assert "ZOHO_CLIENT_ID" in str(e.value) and "ZOHO_REDIRECT_URI" in str(e.value)
    assert "secret'" not in str(e.value).replace("ZOHO_CLIENT_SECRET", "")


# ── OAuth ─────────────────────────────────────────────────────────────────────
def test_authorize_url_is_india_online_access_with_state():
    url = oauth().authorize_url("STATE123")
    parsed = urlparse(url)
    q = {k: v[0] for k, v in parse_qs(parsed.query).items()}
    assert parsed.netloc == "accounts.zoho.in" and parsed.path == "/oauth/v2/auth"
    assert q["access_type"] == "online"  # no refresh token
    assert q["state"] == "STATE123" and q["client_id"] == "id"
    assert q["redirect_uri"] == ENV["ZOHO_REDIRECT_URI"] and q["response_type"] == "code"
    assert "ZohoCRM.modules.leads.CREATE" in q["scope"]
    assert "secret" not in url


@pytest.mark.parametrize(
    "location,server",
    [
        ("us", "https://accounts.zoho.com"),
        ("in", "https://accounts.zoho.com"),
        ("eu", "https://accounts.zoho.in"),
        (None, None),
        ("in", "https://accounts.zoho.in.evil.example"),
    ],
)
def test_non_india_logins_are_refused(location, server):
    with pytest.raises(crm.CrmLoginRefused, match="India accounts only"):
        crm.ZohoOAuth.check_data_centre(location, server)


def test_india_login_is_accepted():
    crm.ZohoOAuth.check_data_centre("in", "https://accounts.zoho.in")


def test_exchange_posts_the_code_to_india_accounts():
    http = FakeHttp()
    token, api_domain = oauth(http).exchange("CODE")
    assert (token, api_domain) == (TOKEN, "https://www.zohoapis.in")
    _, url, kw = http.calls[0]
    assert url == "https://accounts.zoho.in/oauth/v2/token"
    assert kw["data"]["grant_type"] == "authorization_code" and kw["data"]["code"] == "CODE"


def test_non_india_api_domain_is_refused_and_the_token_revoked():
    http = FakeHttp(api_domain="https://www.zohoapis.com")
    with pytest.raises(crm.CrmLoginRefused):
        oauth(http).exchange("CODE")
    assert http.urls("/token/revoke")


# ── push with one token ───────────────────────────────────────────────────────
def test_push_with_code_upserts_reads_approver_and_revokes(monkeypatch):
    monkeypatch.delenv("ZOHO_CUSTOM_FIELDS", raising=False)
    http = FakeHttp(upsert_action="update")
    out = crm.push_with_code(oauth(http), "CODE", LEAD)
    assert out["status"] == "success" and out["zoho_lead_id"] == "123"
    assert out["action"] == "updated" and out["lead_status"] == "Not Qualified"
    assert out["approver"] == {"email": "owner@example.com", "name": "Owner"}
    assert out["token_revoked"] is True
    assert TOKEN not in repr(out)
    (_, url, kw) = [c for c in http.calls if c[1].endswith("/Leads/upsert")][0]
    assert url == "https://www.zohoapis.in/crm/v2/Leads/upsert"
    assert kw["headers"]["Authorization"] == f"Zoho-oauthtoken {TOKEN}"
    body = kw["json"]
    assert body["duplicate_check_fields"] == ["Company"]
    rec = body["data"][0]
    assert rec["Description"] == "d" and "Rating" not in rec
    assert crm.FIELD_SCORE not in rec and crm.FIELD_VERDICT not in rec  # custom fields off
    # revoke is the last call
    assert http.calls[-1][1].endswith("/oauth/v2/token/revoke")


def _record(lead, monkeypatch):
    monkeypatch.setenv("ZOHO_CUSTOM_FIELDS", "on")
    http = FakeHttp()
    crm.push_with_code(oauth(http), "CODE", lead)
    return [c for c in http.calls if c[1].endswith("/Leads/upsert")][0][2]["json"]["data"][0]


def test_custom_fields_carry_the_outcome_and_leave_the_score_empty(monkeypatch):
    rec = _record(LEAD, monkeypatch)
    assert rec[crm.FIELD_VERDICT] == "Do Not Pursue"
    assert rec[crm.FIELD_CHECK_STATUS] == "Not cross-checked"
    assert rec[crm.FIELD_RUN_ID] == LEAD.run_id
    assert crm.FIELD_SCORE not in rec  # decision 0012: no score for outcome runs
    assert rec["Lead_Status"] == "Not Qualified"


def test_a_rubric_v1_run_still_writes_its_score(monkeypatch):
    v1 = crm.Lead("Acme", "r" * 32, "proceed", "Not cross-checked", "d", score=0.55)
    rec = _record(v1, monkeypatch)
    assert rec[crm.FIELD_SCORE] == 0.55 and rec[crm.FIELD_VERDICT] == "proceed"
    assert rec["Lead_Status"] == "Pre-Qualified"


@pytest.mark.parametrize(
    "outcome, status",
    [
        ("Pursue", "Pre-Qualified"),
        ("Qualify Further", "Not Contacted"),
        ("Monitor", "Contact in Future"),
        ("Do Not Pursue", "Not Qualified"),
        ("Insufficient Evidence", "Not Contacted"),
    ],
)
def test_each_outcome_maps_to_a_standard_lead_status(outcome, status):
    assert crm.lead_status(outcome) == status


def test_failed_upsert_is_a_failed_result_and_the_token_is_still_revoked():
    http = FakeHttp(upsert_status=500)
    out = crm.push_with_code(oauth(http), "CODE", LEAD)
    assert out["status"] == "failed" and "500" in out["error"]
    assert out["token_revoked"] is True and TOKEN not in repr(out)


def test_failed_exchange_needs_no_revoke():
    http = FakeHttp(token_status=400)
    out = crm.push_with_code(oauth(http), "CODE", LEAD)
    assert out["status"] == "failed" and out["token_revoked"] is False
    assert not http.urls("/token/revoke")


def test_description_states_outcome_rule_counts_and_check_status():
    outcome = {
        "outcome": "Qualify Further",
        "rule": 4,
        "rule_text": "No Direct match on a stated priority.",
        "reason": "Deal-breaker check(s) open: size.",
        "counts": {"direct": 2, "partial": 1, "none": 0, "unknown": 1},
        "disputed": ["N3"],
    }
    text = crm.build_description(outcome, "Not cross-checked", "s", "p")
    assert "EDGE outcome: Qualify Further (rule 4" in text
    assert "2 direct, 1 partial, 0 none, 1 unknown" in text
    assert (
        "Disputed (review or cross-check): N3" in text and "Check status: Not cross-checked" in text
    )
    assert "Could change: nothing open" in text
    assert "Supplier requirements: none stated" in text
    outcome["requirements"] = [{"id": "R1", "level": "mandatory", "status": "met"}]
    assert "Supplier requirements: R1 mandatory met (self-declared)" in crm.build_description(
        outcome, "x"
    )
    outcome["could_change"] = [{"text": "If N3 is cleared of its dispute: Pursue (rule 6)."}]
    assert "Could change: If N3 is cleared" in crm.build_description(outcome, "x")
    assert "score" not in text.lower()


def test_v1_description_is_labelled():
    text = crm.build_v1_description(0.7, "proceed", ["target_size_fit"], "s", "p")
    assert "0.70" in text and "rubric v1" in text and "target_size_fit" in text
    assert "insufficient evidence" in crm.build_v1_description(None, "x")


# ── test fake ─────────────────────────────────────────────────────────────────
def test_mock_adapter_dedupes_by_company():
    m = crm.MockCrmAdapter()
    first = m.push_lead(LEAD)
    second = m.push_lead(LEAD)
    assert first["action"] == "created" and second["action"] == "updated"
    assert first["zoho_lead_id"] == second["zoho_lead_id"]
    assert first["adapter"] == "mock"
