import json
import math
import re
import statistics
from pathlib import Path

CLI = re.compile(r"gate skip experts=(\d+) \(not in RAM (\d+)\), route bias moved top-10 tokens=(\d+) \((\d+) RAM marks\)")
SERVE = re.compile(r"gate skip (\d+) experts \((\d+) not held in RAM\), route bias (\d+) tokens with a moved top-10 \((\d+) RAM marks\)")


def counters(text, pattern):
    hits = pattern.findall(text)
    return tuple(map(int, hits[-1])) if hits else (0, 0, 0, 0)


def block(path):
    path = Path(path)
    meta = json.loads((path / "meta.json").read_text(encoding="utf-8-sig"))
    rows = json.loads((path / "results.json").read_text(encoding="utf-8-sig"))
    measured = [r for r in rows if not r["pid"].startswith("warm-")]
    assert meta["status"] == "OK" and measured
    milliseconds = sum(r["m_decode_ms"] for r in measured)
    tokens = sum(r["m_out_tokens"] for r in measured)
    windows = sum(r["windows"] for r in measured)
    def weighted(key, weight):
        values = [(r[key], r[weight]) for r in measured if r.get(key) is not None]
        return sum(v * w for v, w in values) / sum(w for _, w in values) if values else None
    for r in measured:
        match = re.search(r"avg T ([\d.]+)", r.get("timing_line") or "")
        if match:
            r["avg_t"] = float(match[1])
    warm = next((r for r in reversed(rows) if r["pid"].startswith("warm-")), None)
    end = (path / ("tail-" + measured[-1]["pid"] + ".log")).read_text(encoding="utf-8")
    start = (path / ("tail-" + warm["pid"] + ".log")).read_text(encoding="utf-8") if warm else ""
    mechanism = [a-b for a,b in zip(counters(end, SERVE), counters(start, SERVE))]
    return dict(arm=meta["arm"], round=meta["round"], ms_token=milliseconds/tokens,
                ms_window=milliseconds/windows, tok_window=tokens/windows,
                avg_T=weighted("avg_t", "windows"), hit_pct=weighted("cache_hit_rate", "m_out_tokens"),
                counters=mechanism)


def drop_gate(pairs):
    return all(i in pairs and pairs[i] > math.log(1.03) for i in (1, 2, 3))


def parity_gate(base, candidate):
    return len(base) == len(candidate) == 3 and all(len(a) == 128 and a == b for a,b in zip(base,candidate))


def speed_table(blocks, base="BASE"):
    from collections import defaultdict
    groups = defaultdict(dict)
    for row in blocks:
        groups[row["arm"]][row["round"]] = row
    reference = groups.get(base, {})
    output = {}
    for arm, rows in groups.items():
        pairs = {i: math.log(r["ms_token"]/reference[i]["ms_token"])
                 for i,r in rows.items() if i in reference}
        values = list(pairs.values())
        n = len(values)
        mean = statistics.mean(values) if n else None
        sd = statistics.stdev(values) if n > 1 else None
        t95 = [12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365]
        half = t95[n-2]*sd/math.sqrt(n) if n > 1 else None
        output[arm] = dict(blocks=list(rows.values()), pairs=pairs, log_mean=mean, log_sd=sd,
                           ci95=[mean-half, mean+half] if half is not None else None,
                           signs=[sum(v < 0 for v in values),sum(v == 0 for v in values),sum(v > 0 for v in values)],
                           drop=arm != base and drop_gate(pairs))
    return output


