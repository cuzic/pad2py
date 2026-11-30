"""Measure lossless compaction on saved dotrec journals."""
import argparse
import base64
from collections import Counter
import gzip
import json
from pathlib import Path
from statistics import median


def clock_read(line):
    row = json.loads(line)
    if set(row) != {"entry"}:
        return None
    entry = row["entry"]
    if entry.get("kind") != "ClockNow" or set(entry) != {"kind", "item"}:
        return None
    item = entry["item"]
    if set(item) != {"seq", "value"}:
        return None
    return item["seq"], item["value"]


def json_line(row):
    return (json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n").encode()


def clock_block(reads):
    first, last = min(value for _, value in reads), max(value for _, value in reads)
    prefix_length = next((i for i, chars in enumerate(zip(first, last)) if chars[0] != chars[1]), len(first))
    seq = reads[0][0]
    return json_line({"clockBatch": [seq, first[:prefix_length],
                                    [[at - seq, value[prefix_length:]] for at, value in reads]]})


def compact(lines):
    output = []
    pending = []

    def flush():
        if pending:
            packed = clock_block([read for _, read in pending])
            originals = [line for line, _ in pending]
            output.extend([packed] if len(packed) < sum(map(len, originals)) else originals)
            pending.clear()

    for line in lines:
        read = clock_read(line)
        if read is None:
            flush()
            output.append(line)
        else:
            pending.append((line, read))
    flush()
    return output


def expand(lines):
    for line in lines:
        row = json.loads(line)
        if "clockBatch" not in row:
            yield row
            continue
        sequence, prefix, readings = row["clockBatch"]
        for offset, suffix in readings:
            yield {"entry": {"kind": "ClockNow", "item": {"seq": sequence + offset, "value": prefix + suffix}}}


def operation_blocks(lines):
    block = []
    started = False
    for line in lines:
        entry = json.loads(line).get("entry", {})
        starts = entry.get("kind") == "StateEvent" and entry["item"].get("status") is None
        if starts:
            if started:
                yield b"".join(block)
                block.clear()
            started = True
        block.append(line)
    if started:
        yield b"".join(block)


def operation_sizes(lines):
    return [len(block) for block in operation_blocks(lines)]


def measure_gzip(path):
    journal = path.read_bytes()
    operations = list(operation_blocks(journal.splitlines(keepends=True)))
    if not operations:
        raise ValueError(f"{path}: expected at least one state-start record")
    results = []
    for level in (1, 9):
        packed = [
            json_line({"gzipOperation": base64.b64encode(
                gzip.compress(operation, compresslevel=level, mtime=0)
            ).decode("ascii")})
            for operation in operations
        ]
        decoded = b"".join(
            gzip.decompress(base64.b64decode(json.loads(line)["gzipOperation"], validate=True))
            for line in packed
        )
        if decoded != journal:
            raise ValueError(f"{path}: gzipped operations failed to round-trip")
        sizes = list(map(len, packed))
        results.append({"level": level, "bytes": sum(sizes), "operation_bytes": sizes,
                        "median_operation_bytes": median(sizes)})
    return {"journal": str(path), "bytes": len(journal), "operation_bytes": list(map(len, operations)),
            "gzip_base64": results}


def measure(path):
    lines = path.read_bytes().splitlines(keepends=True)
    packed = compact(lines)
    decoded = list(expand(packed))
    original = [json.loads(line) for line in lines]
    if decoded != original:
        raise ValueError(f"{path}: compacted records failed to round-trip")
    per_kind = Counter()
    for row, line in zip(original, lines, strict=True):
        per_kind[row.get("entry", {}).get("kind", "Header")] += len(line)
    total = sum(per_kind.values())
    compacted = sum(map(len, packed))
    operations = operation_sizes(lines)
    packed_operations = operation_sizes(packed)
    if len(operations) != len(packed_operations) or not operations:
        raise ValueError(f"{path}: expected identical state-start records")
    return {"journal": str(path), "bytes": total, "by_kind": dict(per_kind),
            "compacted_bytes": compacted, "clock_batches": sum(line.startswith(b'{"clockBatch":') for line in packed),
            "operations": len(operations), "median_operation_bytes": median(operations),
            "compacted_median_operation_bytes": median(packed_operations),
            "saved_percent": 100 * (total - compacted) / total}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gzip-operations", action="store_true")
    parser.add_argument("journal", nargs="+", type=Path)
    args = parser.parse_args()
    measure_case = measure_gzip if args.gzip_operations else measure
    print(json.dumps([measure_case(path) for path in args.journal], indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
