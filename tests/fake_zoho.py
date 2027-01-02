"""Zoho CRM as a small fake: leads, attachments, sign-ins and tokens, in memory. It answers in
the shapes of Zoho's docs, and like the real search "equals" also finds longer names."""

import json
import threading
from urllib.parse import urlparse

import requests

from edge import crm

ENV = {
    "ZOHO_CLIENT_ID": "id",
    "ZOHO_CLIENT_SECRET": "client-secret-value",
    "ZOHO_REDIRECT_URI": "https://edge.example/api/crm/zoho/callback",
}
TOKEN = "SECRET-ACCESS-TOKEN"
CODE = "SECRET-SIGN-IN-CODE"
CREATED, CHANGED = "2026-12-31T10:15:00+05:30", "2026-12-31T11:45:00+05:30"
NO_ANSWER = "no answer"


class Answer:
    def __init__(self, body, status=200):
        self.body, self.status_code = body, status

    def json(self):
        if self.body is None:
            raise ValueError("no JSON")
        return json.loads(json.dumps(self.body))


def refused(message="invalid data", code="INVALID_DATA", status=400):
    return Answer({"data": [{"status": "error", "code": code, "message": message}]}, status)


class FakeZoho:
    """`fails`: {step: an Answer, NO_ANSWER or an exception}. Steps: token, user, search,
    update, create, attach, revoke. `hold`: {step: Event} waits there until it is set."""

    def __init__(self, leads=(), fails=None):
        self.leads = [dict(x) for x in leads]
        self.fails, self.hold, self.reached = dict(fails or {}), {}, {}
        self.calls, self.attachments, self.revoked = [], [], []
        self.api_domain = "https://www.zohoapis.in"
        self.issued = 0

    def steps(self):
        return [step for step, *_ in self.calls]

    def sent(self, step):
        return [kw for s, _, kw in self.calls if s == step]

    def _step(self, method, url):
        path = urlparse(url).path
        if path.startswith("/oauth"):
            return "revoke" if path.endswith("/revoke") else "token"
        if path.endswith("/users"):
            return "user"
        if path.endswith("/search"):
            return "search"
        if path.endswith("/Attachments"):
            return "attach"
        return "update" if method == "put" else "create"

    def _call(self, method, url, **kw):
        step = self._step(method, url)
        self.calls.append((step, url, kw))
        if step in self.reached:
            self.reached[step].set()
        if step in self.hold:
            assert self.hold[step].wait(20)
        fail = self.fails.get(step)
        if fail == NO_ANSWER:
            raise requests.ConnectionError(f"no answer from {url} {kw}")
        if isinstance(fail, Exception):
            raise fail
        if fail is not None:
            return fail
        if step not in ("token", "revoke"):
            assert kw["headers"] == {"Authorization": f"Zoho-oauthtoken {TOKEN}"}
        return getattr(self, f"_{step}")(url, kw)

    def get(self, url, **kw):
        return self._call("get", url, **kw)

    def post(self, url, **kw):
        return self._call("post", url, **kw)

    def put(self, url, **kw):
        return self._call("put", url, **kw)

    def stop_at(self, step):
        """The step waits; returns (reached, go on)."""
        self.reached[step], self.hold[step] = threading.Event(), threading.Event()
        return self.reached[step], self.hold[step]

    def _token(self, _url, _kw):
        self.issued += 1
        return Answer({"access_token": TOKEN, "api_domain": self.api_domain, "expires_in": 3600})

    def _revoke(self, _url, kw):
        self.revoked.append(kw["params"]["token"])
        return Answer({"status": "success"})

    def _user(self, _url, _kw):
        return Answer({"users": [{"email": "owner@example.com", "full_name": "Owner Name"}]})

    def _search(self, _url, kw):
        words = kw["params"]["criteria"][len("(Company:equals:") : -1].replace("\\", "")
        page, size = kw["params"]["page"], 2  # small pages, so more than one is read
        hits = [x for x in self.leads if words.casefold() in x["Company"].casefold()]
        rows = hits[(page - 1) * size : page * size]
        if not rows:
            return Answer(None, 204)
        return Answer({"data": rows, "info": {"more_records": len(hits) > page * size}})

    def _update(self, url, kw):
        lead = next(x for x in self.leads if x["id"] == url.rsplit("/", 1)[1])
        lead |= kw["json"]["data"][0]
        return self._done("update", lead["id"])

    def _create(self, _url, kw):
        assert kw["json"]["duplicate_check_fields"] == ["Company"]
        lead = {"id": str(5725767000000123 + len(self.leads))} | kw["json"]["data"][0]
        self.leads.append(lead)
        return self._done("insert", lead["id"])

    def _done(self, action, lead_id):
        by = {"name": "Owner Name", "id": "1"}
        details = {"id": lead_id, "Created_Time": CREATED, "Modified_Time": CHANGED,
                   "Created_By": by, "Modified_By": by}  # fmt: skip
        return Answer({"data": [{"status": "success", "code": "SUCCESS", "action": action,
                                 "details": details}]})  # fmt: skip

    def _attach(self, url, kw):
        name, pdf, kind = kw["files"]["file"]
        assert kind == "application/pdf" and pdf.startswith(b"%PDF")
        self.attachments.append((url.split("/")[-2], name))
        return Answer({"data": [{"status": "success", "code": "SUCCESS", "details": {"id": "9"}}]})


def oauth(zoho=None):
    return crm.ZohoOAuth(env=ENV, http=zoho or FakeZoho())
