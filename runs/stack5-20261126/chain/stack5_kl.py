"""Stack5 generation stages, using the cloned teacher-forced RPKL machinery."""
import datetime as dt
import re

import numpy as np

import controller_routekl as route
from kl_routekl import compare

PROMPTS = ("code_review", "sql", "debug", "algorithm", "arithmetic", "logic",
           "probability", "chat", "editing", "taiwan", "japanese", "planning", "long_summary")
COUNTERS = ("b6_mmvq_rows", "gu_swiglu", "q80_rows1")


def generate(cfg, arm, folder, prompt, tokens, deadline, reference=None):
    remaining = (deadline - dt.datetime.now()).total_seconds()
    if remaining <= 0 or route.read(route.HERE / "limits.json")["stop_now"]:
        raise RuntimeError("Stack5 generation stopped by limits")
    route.BLOCK_MIN["kl"] = min(remaining, 6 * 60) / 60
    return route.generate(cfg, arm, folder, route.ROOT / "kl-prompts" / (prompt + ".ids"),
                          tokens, reference)


def smoke(cfg, arm, deadline):
    folder = route.ROOT / "smoke" / arm["name"]
    generate(cfg, arm, folder, PROMPTS[0], 128, deadline)
    log = "\n".join((folder / name).read_text(encoding="utf-8", errors="replace")
                    for name in ("stdout.log", "stderr.log"))
    values = {}
    for key in COUNTERS:
        hits = re.findall(rf"\b{key}=(\d+)", log)
        values[key] = int(hits[-1]) if hits else None
    result = dict(counters=values, all_positive=all(value and value > 0 for value in values.values()))
    route.write(folder / "switch-counters.json", result)
    print("SMOKE_SWITCH_COUNTERS", result, flush=True)


def kl(cfg, arms, deadline):
    from pathlib import Path
    vocab = len(route.read(Path(cfg["tokenizer"]) / "vocab.json"))
    root = route.ROOT / "kl"
    references = {}
    summary = {}
    for name, arm in (("REF", arms["BOTH"]), ("FLOOR", arms["BOTH"]), ("STK", arms["STK"])):
        spec = dict(arm, name=name, env={**arm["env"], "STRATA_KL_DUMP": "1"})
        samples, nll, rows = [], [], []
        top1_hits = 0
        for prompt in PROMPTS:
            folder = root / name / prompt
            baseline = root / "REF" / prompt
            reference = None if name == "REF" else baseline / "emitted.ids"
            ids = generate(cfg, spec, folder, prompt, 220, deadline, reference)
            if reference is None:
                references[prompt] = ids
            assert ids == references[prompt] and len(ids) == 220, (name, prompt, len(ids))
            stats = compare(baseline / "logits.bin", folder / "logits.bin", ids, vocab, samples=True)
            samples.extend(stats.pop("kl_samples"))
            nll.extend(stats.pop("nll_delta"))
            top1_hits += round(stats["top1"] * stats["tokens"])
            route.write(folder / "comparison.json", stats)
            rows.append(dict(prompt=prompt, **stats))
        summary[name] = dict(mean=float(np.mean(samples)), p99=float(np.percentile(samples, 99)),
                             max=float(max(samples)), top1=top1_hits / len(samples),
                             perplexity_ratio=float(np.exp(np.mean(nll))),
                             n_logits_rows=len(samples), prompts=rows)
        route.write(root / "kl_summary.json", summary)
        print("KL_ARM", name, "rows", len(samples), "p99", summary[name]["p99"], flush=True)
    return summary
