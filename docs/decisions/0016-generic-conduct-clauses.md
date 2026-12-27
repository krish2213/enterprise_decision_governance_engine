# 0016: Generic conduct clauses do not block the outcome (rubric 5)

Date: 2026-12-27. Owner's decision.

## Choice
Only a mandatory supplier requirement that names something specific and checkable can
block the outcome. Examples are a certification, licence, regulation or standard, or a
measurable or factual condition such as insurance cover, capacity, location or delivery
time.

A generic conduct clause ("do business lawfully", "act ethically", "follow our code of
conduct") is still listed, as "Confirm in the contract". It no longer holds a run at
Qualify Further.

- If it is unclear whether a clause is specific, it blocks.
- A clause with both generic and specific parts blocks.
- If the seller is known not to meet a clause, the rule is unchanged: it can still be a
  deal-breaker (rule 1) or keep the run open (rule 4).
- A preferred clause never blocked and still does not.
- Old runs keep their stored outcome and rubric version. Nothing is recalculated.

New outcomes record `rubric_version` "5".

## Why
Live run e749db64 (Jollibee) stopped at Qualify Further on rule 4 because of R1,
"Suppliers must do business lawfully". The rule needs the seller's own text to say it
meets exactly that, and no seller document says so. R1 therefore stayed unknown, and it
would have blocked Pursue for every seller.

## How code decides
Code decides from the verified quote of the client's text, never from the model's own
paraphrase. There is no model call and no list of certifications (`edge/needs.py`,
`clause_kind`).

1. The quote is split into words, and the client's own name is removed.
2. The clause is generic only if every remaining word is in one of two fixed lists, and
   at least one is a conduct word:
   - conduct words: lawful, legal, ethical, integrity, honest, fair, conduct, bribery,
     corruption…
   - filler words: suppliers, must, all, applicable, comply, business, code, regulations…
3. Any other word makes it specific: a figure, a named standard, a place, a licence, an
   approval, or a word not listed.
4. A quote with no conduct word and nothing else is unclear.

Specific and unclear clauses both block. The result is stored on each requirement as
`clause` ({kind, words}). `words` lists the words that keep the clause blocking, so a
reader can audit the call.

Every error falls on the safe side. An unlisted word can only make a clause block, as
before rubric 5. A clause stops blocking only when it says nothing but conduct and filler
words. The lists hold everyday vocabulary, not standard names, so they work for any
industry.

## Alternatives rejected
- **Asking a model whether the clause is specific.** It costs an extra call, and code must
  make the final decision.
- **A list of known certifications.** It would fail for any industry or country not on the
  list.
- **Treating every requirement without a named standard as generic.** Insurance cover,
  capacity, location and delivery time name no standard but are checkable, and must block.

## Where it shows
- In `outcome.requirements`, a generic clause the seller is not known to fail has
  `gating` "none" and `contract` true.
- Its gap reads "Confirm in the contract: a general conduct clause …" and carries
  `contract` true.
- It is not a blocker in `reasons.hold_back`, and it is not a first-call question.
- A requirement stored without a `clause` kind blocks as before.
