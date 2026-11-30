"""Check the plain text and stored fields of a protected Gauntlet modal journal."""

import argparse
import base64
import gzip
import hashlib
import json
from pathlib import Path
import re

SENTINELS = ("山田", "確認", "保存しますか")
HMAC = re.compile(r"hmac-sha256:[0-9a-f]{64}:\d+")


def journal_rows(data):
    for line in data.splitlines():
        row = json.loads(line)
        entry = row.get("entry", {})
        if entry.get("kind") == "GzipOperation":
            yield from journal_rows(gzip.decompress(base64.b64decode(entry["bytes"], validate=True)))
        else:
            yield row


def strings(value):
    if isinstance(value, str):
        yield value
        if value.startswith("{"):
            try:
                parsed = json.loads(value)
            except ValueError:
                return
            yield from strings(parsed)
    elif isinstance(value, dict):
        yield from value
        for item in value.values():
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


def sensitive_fields(rows):
    fields = {key: [] for key in ("input", "readback", "dialog_title", "dialog_text")}
    for row in rows:
        entry = row.get("entry", {})
        if entry.get("kind") != "BackendCall":
            continue
        call = entry["item"]
        args = call["args"]
        response = call["result"]
        if isinstance(args, dict) and args.get("kind") == "Dispatch":
            operation = args["item1"]
            if operation.get("kind") == "SetValue":
                fields["input"].append(operation["value"]["value"])
        if isinstance(response, dict) and response.get("kind") == "Condition" and response.get("item2"):
            fields["readback"].append(response["item2"])
        if isinstance(response, dict) and response.get("kind") == "Dialogs":
            for dialog in response["item"].get("resultValue", []):
                fields["dialog_title"].append(dialog["title"])
                fields["dialog_text"].append(dialog["text"])
    return fields


def inspect(path, protected):
    data = path.read_bytes()
    rows = list(journal_rows(data))
    header = rows[0]
    if bool(header.get("keyId")) != protected:
        raise ValueError(f"Unexpected protection mode in {path}")
    fields = sensitive_fields(rows)
    expected = dict(zip(fields, ("山田", "山田", "確認", "保存しますか")))
    for field, values in fields.items():
        valid = values and (
            all(HMAC.fullmatch(value) for value in values) if protected else expected[field] in values
        )
        if not valid:
            raise ValueError(f"Unexpected or missing {field} in {path}")
    exposed = {token for value in strings(rows) for token in SENTINELS if token in value}
    if protected and exposed:
        raise ValueError(f"Found {len(exposed)} fixture values in protected journal {path}")
    return {
        "journal_sha256": hashlib.sha256(data).hexdigest(),
        "protected": protected,
        "field_counts": {name: len(values) for name, values in fields.items()},
        "fixture_values_in_plaintext": len(exposed),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("protected", type=Path)
    parser.add_argument("control_with_values", type=Path)
    args = parser.parse_args()
    print(json.dumps({
        "protected": inspect(args.protected, protected=True),
        "control_with_values": inspect(args.control_with_values, protected=False),
    }, indent=2))


if __name__ == "__main__":
    main()
