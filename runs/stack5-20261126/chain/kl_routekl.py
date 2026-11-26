"""Compare raw little-endian float32 logits from STRATA_KL_DUMP."""

from pathlib import Path

import numpy as np


def compare(reference, candidate, targets, vocab, *, samples=False):
    targets = np.asarray(targets, dtype=np.int64)
    if targets.ndim != 1 or not len(targets):
        raise ValueError("Expected a nonempty sequence of reference token IDs")

    def rows(path):
        count, remainder = divmod(Path(path).stat().st_size, 4 * vocab)
        if remainder or count < len(targets):
            raise ValueError(f"{path}: rows={count}, partial_bytes={remainder}, n_ref={len(targets)}")
        data = np.memmap(path, dtype="<f4", mode="r", shape=(len(targets), vocab))
        return data, count - len(targets)

    base, base_extra = rows(reference)
    arm, arm_extra = rows(candidate)
    if np.any(targets < 0) or np.any(targets >= vocab):
        raise ValueError("Logits shape or token IDs disagree with the reference")

    kl, nll_delta, matches = [], [], 0
    for p, q, target in zip(base, arm, targets):
        p, q = p.astype(np.float64), q.astype(np.float64)
        for row in (p, q):
            if not np.isfinite(row).all():
                raise ValueError("Nonfinite logits")
            row -= row.max()
            row -= np.log(np.exp(row).sum())
        kl.append(max(0.0, float(np.dot(np.exp(p), p - q))))
        nll_delta.append(p[target] - q[target])
        matches += int(p.argmax() == q.argmax())
    result = dict(rows_extra=dict(reference=base_extra, candidate=arm_extra), tokens=len(targets), mean=float(np.mean(kl)),
                p99=float(np.percentile(kl, 99)), max=float(max(kl)),
                top1=matches / len(targets), perplexity_ratio=float(np.exp(np.mean(nll_delta))))
    if samples:
        result.update(kl_samples=kl, nll_delta=nll_delta)
    return result


def select(floor, tail7, arms):
    """Return eligibility and the largest passing arm in each family."""
    calibrated = 0.001 <= tail7 <= 0.05 and floor <= 0.25 * tail7
    selected = []
    if calibrated:
        for family in ("GATE_SKIP", "ROUTE_BIAS"):
            eligible = [(strength, name) for name, (kind, strength, mean) in arms.items()
                        if kind == family and mean <= 5 * tail7]
            if eligible:
                selected.append(max(eligible)[1])
    return calibrated, selected
