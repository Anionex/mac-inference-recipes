"""Recompute headline numbers using only Python's standard library."""
import csv
import json
import math
from collections import Counter
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
DATA = HERE / "results/m5-pro-48gb"

def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))

def percentile(values, p):
    items = sorted(values)
    pos = (len(items) - 1) * p / 100
    low = int(pos)
    return items[low] + (items[math.ceil(pos)] - items[low]) * (pos - low)

def check(x, y):
    if not math.isclose(float(x), float(y), abs_tol=0.00011):
        raise ValueError(f"Mismatch: measured {x} vs published {y}")

def main():
    samples = json.loads((DATA / "measurements.json").read_text())["sessions"]
    hashes = json.loads((HERE / "inputs/request-hashes.json").read_text())
    sessions = {x["key"]: x for x in read_csv(DATA / "summary.csv")}
    groups = {x["group"]: x for x in read_csv(DATA / "aggregates.csv")}
    assert len(samples) == 22 and samples.keys() == sessions.keys()
    assert len(hashes) == 17
    for key, digest in hashes.items():
        assert samples[key]["case"]["input_sha256"] == digest
        assert sessions[key]["ok"] == sessions[key]["timing_valid"] == "True"
    pairs = read_csv(DATA / "paired.csv")
    assert len(pairs) == 8
    for row in pairs:
        assert hashes[row["case"]+"-fc"] == hashes[row["case"]+"-plain"] == row["input_sha256"]
    units = read_csv(DATA / "units.csv")
    assert len(units) == 315
    seen = set()
    for row in units:
        key = row["case"] + "-" + row["tool_mode"]
        i = int(row["unit_index"])
        assert (key, i) not in seen
        seen.add((key, i))
        check(samples[key]["frames"][i]["commit_ms"], row["commit_ms"])
    for group in ("all_duplex", "fc", "paired_plain", "paired_fc"):
        keys = [k for k in hashes if group == "all_duplex" or
                (k.endswith("-" + group.split("_")[-1]) and
                 (not group.startswith("paired") or k != "live-fc"))]
        frames = [f for k in keys for f in samples[k]["frames"]]
        audio = [t for k in keys for t in samples[k]["audio_turns"]]
        rows = [sessions[k] for k in keys]
        stats = groups[group]
        check(len(rows), stats["sessions"])
        check(len(frames), stats["frames"])
        check(max(float(r["peak_rss_bytes"]) for r in rows) / 2**30, stats["peak_rss_gib"])
        check(sum(t["tts_elapsed_ms"] for t in audio) / (1000 * sum(t["pcm_s"] for t in audio)), stats["tts_rtf"])
        for col in ("decode_tps", "prefill_tps"):
            check(median(float(r[col]) for r in rows), stats["median_" + col])
        for col in ("missing", "fc_expected", "fc_matched", "fc_calls"):
            check(sum(int(r[col] or 0) for r in rows), stats[col.removeprefix("fc_") if col != "fc_calls" else col])
        for col, values in {
            "commit": [f["commit_ms"] for f in frames],
            "decision": [f["decision_ms"] for f in frames],
            "first_audio": [t["first_ms"] for t in audio],
            "utterance_to_pcm": [float(r["first_pcm_after_utterance_ms"]) for r in rows if r["first_pcm_after_utterance_ms"]],
        }.items():
            for p in (50, 95, 99):
                check(percentile(values, p), stats[f"{col}_p{p}_ms"])
        print(f"{group}: {len(frames)} units, commit p95 {float(stats['commit_p95_ms']):.1f} ms")
    for col, expected in [("prefill_tps", 194.40), ("decode_tps", 74.44), ("ttft_ms", 342.83)]:
        check(round(float(sessions["long"][col]), 2), expected)
    types = Counter(row["official"] for row in read_csv(HERE.parent / "quantization/precision.csv"))
    assert types == {"Q4_K": 371, "Q6_K": 61, "F32": 301}
    print("Verified 22 sessions, 8 pairs and 733 backbone tensor types.")

if __name__ == "__main__":
    main()
