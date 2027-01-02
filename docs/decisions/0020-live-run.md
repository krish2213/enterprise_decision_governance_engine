# 0020: The live page, its activity lines, and how an analysis ends on screen

Date: 2027-01-02. Owner's decision (part 4 of 9 of the new pages: the live run, Stop, failed
analyses, lost connection).

## Choice
- **One page, one state.** `/runs/<id>` shows the live page while an analysis runs and after
  it failed or was stopped. Only a finished analysis opens the Result. The state comes from
  the saved status alone; after an ending, no timer or late answer changes the page.
- **No partial result.** A failed analysis no longer offers "See what was found", and the
  partial report is no longer built. What was saved stays in the audit log.
- **One clock.** The time shown, the activity times and "Stopped after" all count from when
  the analysis was created.
- **Activity lines are written by code** (`edge/activity.py`) from named fields each step
  saves in `data_json`. Nothing is read back from a step's text, and no page or document text
  is passed on. A number that was not saved is left out of its line. Runs made before this
  change have no such fields and keep their older lines.
- **Quality Assurance** is the name people read for the second model's check, on every page.
  Stored ids and values, the printed report and the Zoho text keep their words.
- **Who stopped it** (`stopped_by`) is sent to signed-in people only.
- **A failure without a saved reason** reads as the "unknown" sentence; its technical text is
  in the error log only.
- **Connection.** Offline, the clock and the halves hold at the last known moment. A server
  that answers with an error is never shown as an analysis still running. The page checks at
  once when the browser is online again or the tab is shown.
- **After an ending, the activity list has no orange.** The ticks on the agent map and the
  lines between the agents in Agents started stay orange, as in frames 04, 04c and 04d.
- **Red #D11F2F** marks the failed agent and refused lines on this page, as in the design, as
  an outline or an icon, never a fill.

## Rejected
- Reading details out of the step text: it breaks when a sentence changes and can leak text.
- Showing what a failed analysis had found: unchecked findings would read as a result.
- Going to the error page by itself after a failure: the person loses their place.
