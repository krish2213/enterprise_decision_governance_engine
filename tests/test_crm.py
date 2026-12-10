"""CRM adapters with fake HTTP only."""

import pytest

from edge import crm

LEAD = crm.Lead(
    org_name="Acme",
    run_id="r" * 32,
    score=0.55,
    classification="do_not_proceed",
    description="d",
)


class FakeResponse:
    def __init__(self, payload, status=200):
        self.payload, self.status_code = payload, status

    def json(self):
        return self.payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeHttp:
    def __init__(self, upsert_action="insert", token_status=200):
        self.calls = []
        self.upsert_action = upsert_action
        self.token_status = token_status

    def post(self, url, **kw):
        self.calls.append((url, kw))
        if "/oauth/v2/token" in url:
            return FakeResponse({"access_token": "tok", "expires_in": 3600}, self.token_status)
        return FakeResponse(
            {
                "data": [
                    {
                        "status": "success",
                        "code": "SUCCESS",
                        "action": self.upsert_action,
                        "details": {"id": "123"},
                    }
                ]
            }
        )


ENV = {
    "ZOHO_CLIENT_ID": "id",
    "ZOHO_CLIENT_SECRET": "secret",
    "ZOHO_REFRESH_TOKEN": "refresh",
    "ZOHO_REGION": "eu",
}


def make(http):
    return crm.ZohoCrmAdapter(env=ENV, http=http, clock=lambda: 1000.0)


def test_region_from_env_sets_both_domains():
    a = make(FakeHttp())
    assert a.accounts_url == "https://accounts.zoho.eu/oauth/v2/token"
    assert a.api_base == "https://www.zohoapis.eu/crm/v2"


def test_unknown_region_rejected():
    with pytest.raises(crm.CrmConfigError):
        crm.ZohoCrmAdapter(env=dict(ENV, ZOHO_REGION="mars"), http=FakeHttp())


def test_missing_credentials_rejected_without_values_in_message():
    with pytest.raises(crm.CrmConfigError) as e:
        crm.ZohoCrmAdapter(env={"ZOHO_REGION": "com"}, http=FakeHttp())
    assert "ZOHO_CLIENT_ID" in str(e.value)


def test_token_cached_until_expiry():
    http, now = FakeHttp(), [1000.0]
    a = crm.ZohoCrmAdapter(env=ENV, http=http, clock=lambda: now[0])
    a.push_lead(LEAD)
    a.push_lead(LEAD)
    assert sum("/oauth/v2/token" in u for u, _ in http.calls) == 1
    now[0] += 3600
    a.push_lead(LEAD)
    assert sum("/oauth/v2/token" in u for u, _ in http.calls) == 2


def test_upsert_with_duplicate_check_and_custom_fields():
    http = FakeHttp(upsert_action="update")
    out = make(http).push_lead(LEAD)
    url, kw = [c for c in http.calls if "/Leads" in c[0]][0]
    assert url.endswith("/Leads/upsert")
    body = kw["json"]
    assert body["duplicate_check_fields"] == ["Company"]
    rec = body["data"][0]
    assert "Rating" not in rec
    assert rec[crm.FIELD_SCORE] == 0.55
    assert rec[crm.FIELD_VERDICT] == "do_not_proceed"
    assert rec[crm.FIELD_RUN_ID] == LEAD.run_id
    assert rec["Lead_Status"] == "Not Qualified"
    assert out == {
        "status": "success",
        "zoho_lead_id": "123",
        "action": "updated",
        "org_name": "Acme",
        "lead_status": "Not Qualified",
        "score": 0.55,
        "adapter": "zoho",
    }


def test_null_score_is_omitted():
    http = FakeHttp()
    make(http).push_lead(crm.Lead("Acme", "r" * 32, None, "insufficient_evidence", "d"))
    rec = [c for c in http.calls if "/Leads" in c[0]][0][1]["json"]["data"][0]
    assert crm.FIELD_SCORE not in rec


def test_http_failure_is_a_failed_result():
    out = make(FakeHttp(token_status=401)).push_lead(LEAD)
    assert out["status"] == "failed" and "401" in out["error"]


def test_mock_adapter_dedupes_by_company():
    m = crm.MockCrmAdapter()
    first = m.push_lead(LEAD)
    second = m.push_lead(LEAD)
    assert first["action"] == "created" and second["action"] == "updated"
    assert first["zoho_lead_id"] == second["zoho_lead_id"]
    assert first["adapter"] == "mock"


def test_default_adapter_is_mock(monkeypatch):
    monkeypatch.delenv("EDGE_CRM_MODE", raising=False)
    assert isinstance(crm.get_crm_adapter(), crm.MockCrmAdapter)


def test_zoho_only_with_explicit_flag(monkeypatch):
    monkeypatch.setenv("EDGE_CRM_MODE", "zoho")
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    assert isinstance(crm.get_crm_adapter(), crm.ZohoCrmAdapter)
    monkeypatch.setenv("EDGE_CRM_MODE", "bogus")
    with pytest.raises(crm.CrmConfigError):
        crm.get_crm_adapter()


def test_push_lead_to_zoho_wrapper_uses_adapter(monkeypatch):
    import zoho_crm

    class Report:
        suitability_statement = "s"
        positioning_note = "p"
        reviewed_dimensions = []

    monkeypatch.delenv("EDGE_CRM_MODE", raising=False)
    out = zoho_crm.push_lead_to_zoho("Acme", Report(), 0.7, "proceed", run_id="r" * 32)
    assert out["status"] == "success" and out["adapter"] == "mock"
    assert out["lead_status"] == "Pre-Qualified"
