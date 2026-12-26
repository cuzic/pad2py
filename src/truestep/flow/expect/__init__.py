"""truestep-expect: derive and review UI expectations files (spec/ui.md sections 7, 12, 13).

`derive` reads two or more reference runs of the original flow (event logs plus a start mark) and writes an
expectations file in which every position is `proposed`. `review` is the human step: it lists the positions, shows the
chosen Expect with its evidence, records `approved` / `rejected` with the reviewer and time, and re-pins the binding.

Neutral event shape (one JSON object per line, UTF-8). A reader for another recorder maps its export to this:

    t            ISO 8601 time with offset (a time without an offset is read as UTC)
    seq          integer, the order the events were written
    verb         snake_case; unknown verbs are ignored
    actor        "user" | "app" | "system" (optional)
    subject      {name?, automationId?, className?, controlType?, processId?, ref?}
    causedBy     seq of the input event that probably caused this one (optional)
    causeConfidence  "sameElement" | "sameProcess" | "timeWindowOnly" (optional, with causedBy)
    before, after    {"kind": "Text", "text": ...} | {"kind": "Empty"} | {"kind": "Masked"} | {"kind": "NotRead"} (optional)
    label        text of a `mark` event (optional)
    app          {pid, exe?, title?}: the process the event was observed on (optional)

Verbs used: focus, key, click, invoke (anchors); name_change, title_change, dialog_open, window_show, value_change
(effects); mark (start mark by label).
"""

TOOL = "truestep-expect 0.1"
