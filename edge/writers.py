"""The writers (owner, 2027-01-02, decision 0021): one small AI call per part of the Result
page, which words facts that code already decided. Code picks the outcome, states, counts,
reasons and steps (edge/result_view.py); a writer only says them in plain business words.

Each part: the writer model on Groq, asked twice at most, then Gemini, then nothing, which
leaves that part's plain lines made by code. All parts share one time limit. A failure never
fails the analysis; a stop passes through."""

from __future__ import annotations

import contextvars
import hashlib
import json
import logging
import queue
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from edge import stop
from edge.calls import Problem
from edge.groq import WRITER_LANE, GroqAsk, GroqUnavailable
from edge.our_words import NAMES_RULE
from edge.outcome import DO_NOT_PURSUE, MEANINGS
from edge.untrusted import UNTRUSTED_NOTICE, wrap

logger = logging.getLogger("edge")
STAGE = "writers"
CHARS_PER_TOKEN = 3  # a cautious estimate, as for the cross-check
LINE_CHARS = 220


# ── what a writer gets ──
class Fact(BaseModel):
    """One thing to word: its id, what it is, and what code knows about it."""

    id: str
    about: str
    facts: list[str]


class Answer(Fact):
    state: Literal["good", "open", "bad"]
    has_quote: bool


class Question(Fact):
    outcome: str | None


class Note(BaseModel):
    agent: str
    note: str


class WriterInput(BaseModel):
    part: str
    prospect: str
    seller: str
    outcome: str
    outcome_meaning: str
    headline: str | None = None
    agent_notes: list[Note] = Field(default_factory=list)


class HeadlineInput(WriterInput):
    facts: list[Fact]


class AnswersInput(WriterInput):
    facts: list[Answer]


class QuestionsInput(WriterInput):
    facts: list[Question]


class StoryInput(WriterInput):
    steps: list[Question]
    agents: list[Fact]


class ReasonsInput(WriterInput):
    reasons_for: list[Fact]
    reasons_against: list[Fact]


# ── what a writer returns: strict, every field required ──
class Lines(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @field_validator("*", mode="before")
    @classmethod
    def _one_line(cls, v):
        return " ".join(v.split()) if isinstance(v, str) else v

    @field_validator("*", mode="after")
    @classmethod
    def _written(cls, v, info):
        if isinstance(v, str) and not v:
            raise ValueError("is empty")
        if isinstance(v, str) and len(v) > LINE_CHARS:
            raise ValueError("is longer than one line")
        return v


class Headline(Lines):
    outcome: str
    headline: str = Field(max_length=90)
    why: str


class AnswerLine(Lines):
    key: str
    answer: str = Field(max_length=70)
    note: str | None


class Answers(Lines):
    answers: list[AnswerLine]


class QuestionLine(Lines):
    about: str
    question: str
    meaning: str
    outcome: str | None


class Questions(Lines):
    questions: list[QuestionLine]


class StepLine(Lines):
    key: str
    title: str = Field(max_length=60)
    line: str = Field(max_length=120)
    second_line: str = Field(max_length=120)
    outcome: str | None


class AgentLine(Lines):
    key: str
    line: str = Field(max_length=120)


class Story(Lines):
    steps: list[StepLine]
    agents: list[AgentLine]


class ReasonLine(Lines):
    id: str
    title: str = Field(max_length=60)
    line: str
    crm_line: str = Field(max_length=80)


class Reasons(Lines):
    reasons: list[ReasonLine]


# ── the parts ──
_COMMON = (
    "You write short lines for a business page that a sales lead reads before deciding on a "
    "prospect. The input is one JSON object. `outcome` was decided before you; never change, "
    "question or contradict it.\n"
    "Use only what the facts state. `agent_notes` and `headline` are background: where they "
    "differ from the facts, the facts are right. Never add a number, name, date or claim that "
    "the facts do not give.\n"
    "Write natural, confident business English. Each text is one line, and no two are worded "
    "alike. Address the seller's team as 'you'. Never mention ids, field names, rules, labels, "
    "models or how the page was made.\n"
    + NAMES_RULE
    + "Return only the JSON object. Keep every id exactly as given and use each one once.\n\n"
)


@dataclass(frozen=True)
class Part:
    prompt: str
    input_model: type[WriterInput]
    output_model: type[Lines]
    reply_tokens: int


PARTS: dict[str, Part] = {
    "headline": Part(
        "headline: the one thing the reader must know about this prospect, crisp, at most 12 "
        "words.\nwhy: one sentence that gives the reason for the outcome.\n"
        "outcome: copy the input's outcome.",
        HeadlineInput,
        Headline,
        300,
    ),
    "answers": Part(
        "One entry per fact; `key` is its id.\nanswer: a direct reply to the question in "
        "`about`, at most 8 words, in line with `state`: good means settled in the seller's "
        "favour, open means not settled, bad means settled against.\n"
        "note: when has_quote is false, one or two short sentences with the reason for the "
        "answer. When has_quote is true, null, or one short sentence only if the facts hold "
        "something the reader still has to settle.",
        AnswersInput,
        Answers,
        800,
    ),
    "questions": Part(
        "One entry per fact; `about` is its id.\nquestion: one open question to ask the "
        "prospect on a first call that would settle that fact. Speak to the prospect as 'you' "
        "and ask about its own situation.\n"
        "meaning: one sentence, for the seller's team, on what the answer will tell them.\n"
        "outcome: copy that fact's outcome, or null when it has none.",
        QuestionsInput,
        Questions,
        900,
    ),
    "story": Part(
        "This is how the answer was reached, in order.\nsteps: one entry per step; `key` is its "
        "id. title: at most 6 words on what happened. line and second_line: one short sentence "
        "each, at most 14 words. outcome: copy that step's outcome, or null when it has none.\n"
        "agents: one entry per agent; `key` is its id. line: one short sentence, starting with "
        "a past-tense verb, on what it delivered.",
        StoryInput,
        Story,
        1400,
    ),
    "reasons": Part(
        "One entry per reason, for and against, in one list.\ntitle: at most 5 words.\n"
        "line: one sentence on why it speaks for or against going ahead.\n"
        "crm_line: the same in at most 10 words and 80 characters, for a CRM record.",
        ReasonsInput,
        Reasons,
        1200,
    ),
}


# ── checks ──
class BadLines(ValueError):
    """A reply that broke a check. Its message names the check, never the reply's text."""


_NUMBER = re.compile(r"(?<![A-Za-z\d])\d[\d,]*(?:\.\d+)?")
_CODE_NAME = re.compile(r"\b(?:timing:\d+|[NRSKF]\d{1,2}(?::\w+)?)\b")


def _numbers(text: str) -> set[str]:
    return {m.group(0).rstrip(",").replace(",", "") for m in _NUMBER.finditer(text)}


def _strings(x) -> list[str]:
    """Every text in a model or a list, without ids and outcomes."""
    if isinstance(x, BaseModel):
        return [s for k, v in x if k not in ("id", "key", "about", "outcome") for s in _strings(v)]
    if isinstance(x, list):
        return [s for v in x for s in _strings(v)]
    return [x] if isinstance(x, str) else []


def _given(data: WriterInput) -> list[Fact]:
    rows = []
    for name in ("facts", "steps", "agents", "reasons_for", "reasons_against"):
        rows += getattr(data, name, None) or []
    return rows


def _ids(reply: Lines) -> list[str]:
    if isinstance(reply, Answers):
        return [x.key for x in reply.answers]
    if isinstance(reply, Questions):
        return [x.about for x in reply.questions]
    if isinstance(reply, Story):
        return [x.key for x in [*reply.steps, *reply.agents]]
    return [x.id for x in reply.reasons]


def check(data: WriterInput, reply: Lines) -> None:
    """Raises BadLines unless every id is a given one, used once; every outcome field is the
    one the rules saved; and every number is in the facts (the notes do not count)."""
    given = _given(data)
    if isinstance(reply, Headline):
        if reply.outcome != data.outcome:
            raise BadLines("the outcome is not the saved one")
    else:
        if sorted(_ids(reply)) != sorted(f.id for f in given):
            raise BadLines("the ids are not exactly the given ones, each used once")
        saved = {f.id: f.outcome for f in given if isinstance(f, Question)}
        rows = getattr(reply, "questions", None) or getattr(reply, "steps", None) or []
        if any(saved[getattr(x, "about", None) or x.key] != x.outcome for x in rows):
            raise BadLines("an outcome is not the saved one")
    if isinstance(reply, Answers):
        quoted = {f.id: f.has_quote for f in given}
        if any(not quoted[x.key] and not x.note for x in reply.answers):
            raise BadLines("an answer without a quote has no note")
    facts = [t for f in given for t in (f.about, *f.facts)] + [data.prospect, data.seller]
    texts = _strings(reply)
    allowed = set().union(*(_numbers(t) for t in facts))
    if set().union(*(_numbers(t) for t in texts)) - allowed:
        raise BadLines("a number is not in the facts")
    known = {m for t in facts for m in _CODE_NAME.findall(t)}
    if any(m not in known for t in texts for m in _CODE_NAME.findall(t)):
        raise BadLines("a text shows a code name")


def read(text: str, output_model: type[Lines], data: WriterInput) -> Lines:
    """The checked reply. Text around the JSON object is ignored (Gemini has no strict mode)."""
    start, end = str(text).find("{"), str(text).rfind("}")
    try:
        reply = output_model.model_validate_json(str(text)[start : end + 1] if start >= 0 else "")
    except ValidationError as e:
        first = e.errors(include_input=False, include_url=False)[0]
        where = ".".join(str(p) for p in first["loc"])
        raise BadLines(f"unreadable: {where or 'the reply'}: {first['type']}") from None
    check(data, reply)
    return reply


def strict_schema(model: type[BaseModel]) -> dict:
    """The model's JSON schema for strict mode: references put in place, every field
    required, nothing extra, and only the keywords every strict mode takes."""
    full = model.model_json_schema()
    defs = full.get("$defs") or {}

    def clean(s: dict) -> dict:
        if "$ref" in s:
            return clean(defs[s["$ref"].rsplit("/", 1)[1]])
        if "anyOf" in s:
            return {"anyOf": [clean(x) for x in s["anyOf"]]}
        out = {"type": s["type"]}
        if s["type"] == "object":
            out["properties"] = {k: clean(v) for k, v in s["properties"].items()}
            out["required"], out["additionalProperties"] = list(s["properties"]), False
        elif s["type"] == "array":
            out["items"] = clean(s["items"])
        return out

    return clean(full)


# ── the calls ──
class Writers:
    """The writer calls of one run. `gemini(seconds left)` gives the fallback, an ask
    (node, system, user) -> text, or None when the day's calls are kept for later steps."""

    def __init__(
        self,
        settings,
        repo,
        run_id: str,
        gemini: Callable[[float], Callable | None] | None = None,
        seconds: float = 90,
        http=None,
        sleep=None,
        monotonic: Callable[[], float] = time.monotonic,
    ):
        self.s, self.repo, self.run_id, self._gemini = settings, repo, run_id, gemini
        self._monotonic, self.deadline = monotonic, monotonic() + seconds
        self.groq = GroqAsk(settings, repo, run_id, http=http, sleep=sleep, monotonic=monotonic,
                            deadline=self.deadline, lane=WRITER_LANE)  # fmt: skip

    def _left(self) -> float:
        return self.deadline - self._monotonic()

    def write(self, part: str, writer_input: WriterInput, output_model: type[Lines]):
        """The part's lines, checked, or None when no service wrote usable ones."""
        stop.check(self.repo, self.run_id)
        node = f"writer_{part}"
        system = f"{_COMMON}{PARTS[part].prompt}\n\n{UNTRUSTED_NOTICE}"
        user = wrap(writer_input.model_dump_json(), "writer_facts")
        problem = Problem(self.repo, self.run_id, STAGE, node)
        reply = self._from_groq(part, node, system, user, writer_input, output_model, problem)
        if reply is None:
            reply = self._from_gemini(node, system, user, writer_input, output_model, problem)
        if reply is not None:
            problem.recovered()
            self.groq.recovered()
        return reply

    def _from_groq(self, part, node, system, user, data, output_model, problem):
        schema = strict_schema(output_model)
        key = hashlib.sha256(
            json.dumps(["groq_writer", self.s.model, system, user]).encode("utf-8")
        ).hexdigest()
        hit = self.repo.cache_get(key)
        if hit is not None:
            try:
                reply = read(hit, output_model, data)
                self.repo.record_usage(self.run_id, WRITER_LANE.provider, node, "llm", 0, True,
                                       model=self.s.model, status="cached")  # fmt: skip
                return reply
            except BadLines:  # written before a check was added: ask again
                pass
        self.groq.node = node
        self.groq.s = replace(self.s, max_output_tokens=PARTS[part].reply_tokens)
        again = ""
        for _ in range(2):
            ask = user + again
            size = (len(system) + len(ask)) // CHARS_PER_TOKEN + 1
            try:
                text = self.groq(system, ask, size, schema)
                reply = read(text, output_model, data)
            except GroqUnavailable as e:  # its own error row is written by the client
                if e.out_of_room or e.status == 404:  # a limit, no time, or no such model
                    return None
            except BadLines as e:
                problem.failed(e)
                again = f"\n\nYour last reply was not used: {e}. Write all of it again."
            else:
                self.repo.cache_put(key, WRITER_LANE.provider, {"node": node}, text)
                return reply
        return None

    def _from_gemini(self, node, system, user, data, output_model, problem):
        left = self._left()
        ask = self._gemini(left) if self._gemini and left > 1 else None
        if ask is None:
            return None
        system += "\n\nReply with JSON that fits this schema: " + json.dumps(
            strict_schema(output_model)
        )
        try:
            text = _within(left, lambda: ask(node, system, user), self.repo, self.run_id)
            return read(text, output_model, data)
        except Exception as e:  # recorded; the part keeps its plain lines
            problem.failed(e)
            return None


def _within(seconds: float, fn: Callable[[], str], repo, run_id: str) -> str:
    """fn() in a thread of its own, given up after `seconds`; a stop ends the wait at once."""
    box: queue.Queue = queue.Queue()
    ctx = contextvars.copy_context()

    def work() -> None:
        try:
            box.put((ctx.run(fn), None))
        except BaseException as e:  # handed to the waiting thread, which raises it
            box.put((None, e))

    threading.Thread(target=work, daemon=True, name="writer-gemini").start()
    end = time.monotonic() + seconds
    while True:
        try:
            value, error = box.get(timeout=min(1.0, max(0.01, end - time.monotonic())))
        except queue.Empty:
            stop.check(repo, run_id)
            if time.monotonic() >= end:
                raise TimeoutError("The writers' time limit was reached.") from None
            continue
        if error is not None:
            raise error
        return value


# ── one run's lines ──
def _facts(rows: list[dict], key: str, about: str) -> list[dict]:
    return [{"id": r[key], "about": r[about] or "", "facts": r["facts"]} for r in rows]


def write_all(writers: Writers, view: dict, org: str, seller: str, notes: dict[str, str]) -> dict:
    """The artifact edge/result_view.py reads: {outcome, parts}, each part as its output
    model, and the parts no service could write. `view` is edge.result_view.build's."""
    outcome = view["outcome"]
    base = {
        "prospect": org,
        "seller": seller or "the seller",
        "outcome": outcome,
        "outcome_meaning": MEANINGS[outcome],
        "agent_notes": [{"agent": a, "note": n} for a, n in notes.items()],
    }
    answers = [
        x | {"state": r["state"], "has_quote": bool(r["quote"])}
        for x, r in zip(_facts(view["answers"], "key", "question"), view["answers"], strict=True)
    ]
    questions = [
        x | {"outcome": r["outcome"]}
        for x, r in zip(
            _facts(view["questions"], "about", "question"), view["questions"], strict=True
        )
    ]
    for q in questions:
        q["about"] = "an open point"  # the plain question is not a hint: no sample wording
    steps = [
        {"id": s["key"], "about": "" if s["outcome"] else s["title"], "facts": s["facts"],
         "outcome": s["outcome"]}
        for s in view["steps"]
    ]  # fmt: skip
    agents = [
        {"id": a["key"], "about": a["name"], "facts": [a["line"]]}
        for a in view["agents"]["rows"]
        if a["key"] not in ("ready", "outreach_strategist") and a["line"]
    ]
    sides = {f"reasons_{k}": _facts(v, "id", "title") for k, v in view["reasons"].items()}
    summary = [{"id": "why", "about": "why this outcome", "facts": [view["why"] or ""]}]
    summary += [{k: a[k] for k in ("id", "about", "facts")} for a in answers]
    wanted = [
        ("headline", {"facts": summary}),
        ("answers", {"facts": answers}),
        ("questions", {"facts": questions} if questions and outcome != DO_NOT_PURSUE else None),
        ("story", {"steps": steps, "agents": agents}),
        ("reasons", sides if any(sides.values()) else None),
    ]
    parts, plain = {}, []
    for name, facts in wanted:
        if facts is None:
            continue
        try:
            part = PARTS[name]
            reply = writers.write(
                name, part.input_model(part=name, **base, **facts), part.output_model
            )
        except Exception as e:  # never fails the analysis; recorded, and plain lines are used
            Problem(writers.repo, writers.run_id, STAGE, f"writer_{name}").failed(e)
            reply = None
        if reply is None:
            plain.append(name)
            continue
        parts[name] = reply.model_dump(mode="json")
        if name == "headline":
            base["headline"] = reply.headline
    return {"outcome": outcome, "parts": parts, "plain": plain}
