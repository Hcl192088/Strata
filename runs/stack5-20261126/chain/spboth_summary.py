"""Summarize successful STACK5 blocks and round-paired differences."""
import argparse
import json
from pathlib import Path
from statistics import mean, stdev

ARMS = ("BOTH", "STK", "STKX4")
T95 = (12.706205, 4.302653, 3.182446, 2.776445, 2.570582, 2.446912, 2.364624, 2.306004, 2.262157, 2.228139, 2.200985)


def interval(values):
    if len(values) < 2:
        return None
    center = mean(values)
    margin = T95[len(values) - 2] * stdev(values) / len(values)**0.5
    return [center - margin, center + margin]


def summarize(blocks):
    baseline = {}
    result = {}
    for arm in ARMS:
        selected = [block for block in blocks if block["status"] == "OK" and block["arm"] == arm]
        rates = {block["round"]: block["rate"] for block in selected}
        assert len(rates) == len(selected) <= 12
        if arm == "BOTH":
            baseline = rates
        paired = sorted(rates.keys() & baseline.keys())
        delta = [rates[rnd] - baseline[rnd] for rnd in paired]
        rows = [row for block in selected for row in block["rows"]]
        lengths = sum(row["finish_reason"] == "length" for row in rows)
        tokens = mean(row["completion_tokens"] for row in rows) if rows else None
        base = result.get("BOTH")
        result[arm] = {
            "blocks": len(selected),
            "requests": len(rows),
            "mean_decode_tok_s": mean(rates.values()) if rates else None,
            "paired_rounds": paired,
            "paired_delta_tok_s_vs_both": mean(delta) if delta else None,
            "paired_delta_95_ci_tok_s_vs_both": interval(delta),
            "mean_completion_tokens": tokens,
            "mean_completion_tokens_delta_vs_both": (
                tokens - base["mean_completion_tokens"]
                if base and tokens is not None and base["mean_completion_tokens"] is not None
                else 0 if arm == "BOTH" and rows else None
            ),
            "finish_reason_length": lengths,
            "finish_reason_length_delta_vs_both": lengths - base["finish_reason_length"] if base else 0,
        }
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("speed", type=Path)
    args = parser.parse_args()
    blocks = json.loads((args.speed / "blocks.json").read_text(encoding="utf-8"))
    result = summarize(blocks)
    (args.speed / "speed_summary.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
