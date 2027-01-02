"""Zoho CRM: the settings, the sign-in, what is asked of Zoho and what is made of its
answers, with a fake Zoho only."""

from urllib.parse import parse_qs, urlparse

import pytest

from edge import crm
from tests.fake_zoho import (
    CHANGED,
    CODE,
    CREATED,
    ENV,
    NO_ANSWER,
    TOKEN,
    Answer,
    FakeZoho,
    oauth,
    refused,
)

LEAD = crm.Lead(
    org_name="Acme",
    run_id="r" * 32,
    outcome="Pursue",
    check_status="Not cross-checked",
    parts={"outcome": "Pursue"},
)


def _zoho(fake):
    return crm.ZohoCrm(TOKEN, fake.api_domain, http=fake)


def lead_of(company, lead_id="1", changed="2026-01-01T00:00:00+05:30", **own):
    return {"id": lead_id, "Company": company, "Modified_Time": changed} | own


# ── mode and settings ─────────────────────────────────────────────────────────
def test_crm_mode_defaults_to_off_and_rejects_unknown(monkeypatch):
    monkeypatch.delenv("EDGE_CRM_MODE", raising=False)
    assert crm.crm_mode() == "off"
    monkeypatch.setenv("EDGE_CRM_MODE", " ZOHO ")
    assert crm.crm_mode() == "zoho" and crm.crm_status()["regions"] == ["India"]
    for bad in ("mock", "bogus"):
        monkeypatch.setenv("EDGE_CRM_MODE", bad)
        with pytest.raises(crm.CrmConfigError):
            crm.crm_mode()


def test_missing_oauth_settings_named_without_values():
    with pytest.raises(crm.CrmConfigError) as e:
        crm.ZohoOAuth(env={"ZOHO_CLIENT_SECRET": "hidden-value"}, http=FakeZoho())
    assert "ZOHO_CLIENT_ID" in str(e.value) and "ZOHO_REDIRECT_URI" in str(e.value)
    assert "hidden-value" not in str(e.value)


# ── the sign-in ───────────────────────────────────────────────────────────────
def test_the_sign_in_asks_for_exactly_these_rights():
    url = oauth().authorize_url("STATE123")
    parsed = urlparse(url)
    q = {k: v[0] for k, v in parse_qs(parsed.query).items()}
    assert parsed.netloc == "accounts.zoho.in" and parsed.path == "/oauth/v2/auth"
    assert q["access_type"] == "online"  # no refresh token
    assert q["state"] == "STATE123" and q["client_id"] == "id"
    assert q["redirect_uri"] == ENV["ZOHO_REDIRECT_URI"] and q["response_type"] == "code"
    assert q["scope"].split(",") == [
        "ZohoCRM.modules.leads.CREATE",
        "ZohoCRM.modules.leads.UPDATE",
        "ZohoCRM.modules.leads.READ",
        "ZohoCRM.modules.attachments.CREATE",
        "ZohoSearch.securesearch.READ",
        "ZohoCRM.users.READ",
    ]
    assert ENV["ZOHO_CLIENT_SECRET"] not in url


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
def test_sign_ins_from_other_regions_are_refused(location, server):
    with pytest.raises(crm.CrmLoginRefused, match="another region"):
        oauth().check_region(location, server)


def test_a_sign_in_from_india_is_accepted():
    oauth().check_region("in", "https://accounts.zoho.in")


def test_the_code_is_exchanged_at_the_accounts_server():
    fake = FakeZoho()
    assert oauth(fake).exchange(CODE) == (TOKEN, "https://www.zohoapis.in")
    _, url, kw = fake.calls[0]
    assert url == "https://accounts.zoho.in/oauth/v2/token"
    assert kw["data"]["grant_type"] == "authorization_code" and kw["data"]["code"] == CODE


def test_an_api_from_another_region_is_refused_and_the_token_revoked():
    fake = FakeZoho()
    fake.api_domain = "https://www.zohoapis.com"
    with pytest.raises(crm.CrmLoginRefused):
        oauth(fake).exchange(CODE)
    assert fake.revoked == [TOKEN]


def test_a_refused_code_gives_zohos_reason_without_the_code():
    fake = FakeZoho(fails={"token": Answer({"error": "invalid_code", "error_description": CODE})})
    with pytest.raises(crm.ZohoProblem) as e:
        oauth(fake).exchange(CODE)
    assert e.value.code == "invalid_code" and CODE not in e.value.message


def test_revoking_is_tried_twice_and_its_log_holds_no_token(caplog):
    fake = FakeZoho(fails={"revoke": NO_ANSWER})
    assert oauth(fake).revoke(TOKEN) is False
    assert fake.steps() == ["revoke", "revoke"] and TOKEN not in caplog.text


# ── finding, updating and creating the lead ───────────────────────────────────
@pytest.mark.parametrize(
    "leads, found",
    [
        ([], None),
        ([lead_of("Acme")], "1"),
        ([lead_of("  ACME ")], "1"),
        # "equals" also returns longer names: they are another company.
        ([lead_of("Acme Holdings"), lead_of("The Acme Group", "2")], None),
        # Several: the last changed one, also when it is on a later page.
        (
            [
                lead_of("Acme", "1", "2026-03-01T00:00:00+05:30"),
                lead_of("Acme Holdings", "2", "2026-12-01T00:00:00+05:30"),
                lead_of("acme", "3", "2026-06-01T00:00:00+05:30"),
                lead_of("Acme", "4", "2026-02-01T00:00:00+05:30"),
            ],
            "3",
        ),
    ],
)
def test_only_the_very_same_company_is_found(leads, found):
    assert (_zoho(FakeZoho(leads)).find("Acme") or {}).get("id") == found


def test_signs_in_a_name_cannot_change_the_search():
    fake = FakeZoho()
    _zoho(fake).find("A (B), C:D")
    [sent] = fake.sent("search")
    assert sent["params"]["criteria"] == "(Company:equals:A \\(B\\)\\, C\\:D)"


def test_a_new_company_gets_a_new_lead():
    fake = FakeZoho([lead_of("Acme Holdings")])
    out = _zoho(fake).sync(LEAD)
    assert fake.steps() == ["search", "create"] and out["action"] == "created"
    assert out["zoho_lead_id"] == fake.leads[-1]["id"] and out["sent_at"] == CREATED
    assert out["lead_status"] == "Pre-Qualified" and out["approver"]["name"] == "Owner Name"
    assert out["fields"] == crm.lead_preview(LEAD)["fields"] and out["parts"] == LEAD.parts
    assert TOKEN not in repr(out)


def test_an_existing_lead_keeps_what_the_team_entered():
    own = {"Last_Name": "Maria", "Lead_Status": "Contacted", "Lead_Source": "Trade show"}
    fake = FakeZoho([lead_of("ACME", "77", **own)])
    out = _zoho(fake).sync(LEAD)
    assert fake.steps() == ["search", "update"] and len(fake.leads) == 1
    assert out["action"] == "updated" and out["zoho_lead_id"] == "77"
    assert out["sent_at"] == CHANGED and out["lead_status"] == "Contacted"
    assert {k: fake.leads[0][k] for k in own} == own
    assert not set(out["fields"]) & set(crm.KEPT) and fake.leads[0]["Description"]


@pytest.mark.parametrize(
    "fail, message, code, status, no_answer",
    [
        (refused("the lead is not valid"), "the lead is not valid", "INVALID_DATA", 400, False),
        (
            Answer({"code": "OAUTH_SCOPE_MISMATCH", "message": "no right", "status": "error"}, 401),
            "no right",
            "OAUTH_SCOPE_MISMATCH",
            401,
            False,
        ),
        (refused(f"bad token {TOKEN}"), "bad token [REDACTED]", "INVALID_DATA", 400, False),
        (Answer(None, 502), "Zoho's answer could not be read.", None, 502, False),
        (NO_ANSWER, crm.NO_ANSWER, None, None, True),
    ],
)
def test_zohos_own_words_are_kept_and_cleaned(fail, message, code, status, no_answer):
    with pytest.raises(crm.ZohoProblem) as e:
        _zoho(FakeZoho(fails={"create": fail})).sync(LEAD)
    p = e.value
    assert (p.message, p.code, p.http_status, p.no_answer) == (message, code, status, no_answer)


# ── what is sent ──────────────────────────────────────────────────────────────
def test_custom_fields_carry_the_outcome_and_leave_the_score_empty(monkeypatch):
    assert not any(k.startswith("EDGE_") for k in crm.lead_preview(LEAD)["fields"])
    monkeypatch.setenv("ZOHO_CUSTOM_FIELDS", "on")
    rec = crm.lead_preview(LEAD)["fields"]
    assert rec[crm.FIELD_VERDICT] == "Pursue" and rec[crm.FIELD_RUN_ID] == LEAD.run_id
    assert rec[crm.FIELD_CHECK_STATUS] == "Not cross-checked"
    assert crm.FIELD_SCORE not in rec  # decision 0012: no score for outcome runs
    v1 = crm.Lead("Acme", "r" * 32, "proceed", "Not cross-checked", {}, score=0.55)
    assert crm.lead_preview(v1)["fields"][crm.FIELD_SCORE] == 0.55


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


# ── the link to a lead ────────────────────────────────────────────────────────
def test_the_link_opens_the_lead_without_an_organisation_number():
    link = "https://crm.zoho.in/crm/EntityInfo.do?module=Leads&id=5725767000000123"
    assert crm.lead_url("5725767000000123") == link
    saved = {"status": "success", "adapter": "zoho", "zoho_lead_id": "5725767000000123"}
    assert crm.crm_lead(saved | {"region": "in"})["link"] == link
    assert crm.lead_url("1&x=2").endswith("id=1%26x%3D2")
