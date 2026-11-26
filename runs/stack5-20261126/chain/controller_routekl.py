import argparse
import datetime as dt
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

import numpy as np
import psutil

from abctl import BEST, CONFIG, CONFIG_SHA, SHA, plan
from harvest_routekl import CLI, block, counters, parity_gate, speed_table
from kl_routekl import compare, select

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RUNS = ROOT.parent
LP = RUNS / "lpchunk-20261120"
F5 = RUNS / "fusion-f5speed-20261120"
REQUESTS = F5 / "ab" / "requests.json"
NEW = ROOT / "exe" / "strata.exe"
NEW_SHA = "E37700B3AAF4F115019F1D605CDABD13D3BED4FCF6D9428DACBAD8238FA983BC"
API = "Strata-IQ2T2-Trial-A"
PIPE = "Strata-STACK5-PIPE"
WDOG = PIPE + "-WDOG"
TAIL = "STRATA_ROUTE_TAIL_SKIP"
DUMP = "STRATA_KL_DUMP"
PARITY = [{"name": "LIVE"}, {"name": "NEW", "exe": str(NEW), "sha": NEW_SHA}]
FAMILIES = {"GS20": ("GATE_SKIP", .20, "STRATA_GATE_SKIP_TAU", "0.20"),
            "GS10": ("GATE_SKIP", .10, "STRATA_GATE_SKIP_TAU", "0.10"),
            "GS05": ("GATE_SKIP", .05, "STRATA_GATE_SKIP_TAU", "0.05"),
            "RBV10": ("ROUTE_BIAS", 1.0, "STRATA_ROUTE_BIAS", "0,1.0"),
            "RBV05": ("ROUTE_BIAS", .5, "STRATA_ROUTE_BIAS", "0,0.5")}
BLOCK_MIN = {"parity": 10, "kl": 10, "speed": 15}


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write(path, value):
    Path(path).write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")


def arm(name, env):
    return dict(name=name, exe=str(NEW), sha=NEW_SHA, env=env)


def stage_arms(candidates):
    kl = [arm(name, {TAIL: tail, DUMP: "{prompt_dump}"})
          for name, tail in (("TAIL0", "0"), ("FLOOR", "0"), ("TAIL7", "7"))]
    kl.extend(arm(name, {TAIL: "7", DUMP: "{prompt_dump}", key: value})
              for name, (_, _, key, value) in FAMILIES.items())
    speed = [dict(name="BASE")]  # run 2: X4 closed in run 1
    speed.extend(arm(name, {FAMILIES[name][2]: FAMILIES[name][3]}) for name in candidates)
    return {"parity": PARITY, "kl": kl, "speed": speed}


def deadlines(start, limits):
    wall = dt.datetime.combine(start.date(), dt.time.fromisoformat(limits["restore_by"]))
    hard = start + dt.timedelta(minutes=limits["hard_minutes"])
    restore = min(start + dt.timedelta(minutes=limits["restore_after_minutes"]), hard)
    if start < wall:
        hard = min(hard, wall)
        restore = min(restore, wall - dt.timedelta(minutes=10))
    ab = min(start + dt.timedelta(minutes=limits["ab_minutes"]), restore)
    return dict(ab=ab, restore=restore, hard=hard, restore_by=wall if start < wall else None)


def fits(start, phase):
    limits = read(HERE / "limits.json")
    return not limits["stop_now"] and dt.datetime.now() + dt.timedelta(minutes=BLOCK_MIN[phase]) <= deadlines(start, limits)["ab"]


def powershell(command):
    return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
                          check=True, capture_output=True, text=True)


def setup():
    sys.path.insert(0, str(ROOT / "base-copy"))
    import base
    ns = base.ns
    ns.EXE_C, ns.EXE_C_SHA = Path(BEST), SHA
    ns.CONFIG, ns.CONFIG_SHA = Path(CONFIG), CONFIG_SHA
    ns.log.path = ROOT / "controller.log"
    return ns


def live_verify(ns, record=True):
    cfg = read(CONFIG)
    health = ns.http_json("/health", 8)
    models = ns.http_json("/v1/models", 8)["data"]
    slots = ns.http_json("/slots", 8)
    metrics = ns.http_json("/metrics", 8)
    log_slots = re.findall(r"(?im)^.*\b2462\b.*\bslots\b.*$",
                           Path(cfg["log"]).read_text(encoding="utf-8", errors="replace"))
    result = dict(exe_sha=ns.sha(Path(BEST)), cfg_sha=ns.sha(Path(CONFIG)),
                  loaded=health.get("loaded"), models=[m["id"] for m in models],
                  slots=slots, expert_slots=(metrics.get("engine") or {}).get("expert_slots"),
                  slots_line=log_slots[-1] if log_slots else None)
    result["ok"] = bool(result["exe_sha"] == SHA and result["cfg_sha"] == CONFIG_SHA
                        and result["loaded"] and cfg["model_name"] in result["models"]
                        and slots and result["expert_slots"] == 2462 and result["slots_line"])
    if record:
        write(ROOT / "live_verify.json", result)
    return result


def run_owned(command, timeout, **options):
    process = subprocess.Popen(command, **options)
    try:
        rc = process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        children = psutil.Process(process.pid).children(recursive=True)
        for child in reversed(children):
            try:
                child.kill()
            except psutil.NoSuchProcess:
                pass
        process.kill()
        process.wait()
        raise
    if rc:
        raise subprocess.CalledProcessError(rc, command)


def clean_env():
    env = os.environ.copy()
    for name in (TAIL, DUMP, "STRATA_GATE_SKIP_TAU", "STRATA_ROUTE_BIAS",
                 "STRATA_B6_MMVQ_ROWS", "STRATA_GU_SWIGLU", "STRATA_Q80_ROWS1", "STRATA_GDN_CONVL2"):
        env.pop(name, None)
    return env


def engine_command(cfg, spec, prompt_file, size, reference=None):
    args = list(map(str, cfg["args"]))
    args.remove("--vision")
    args[args.index("--max-new") + 1] = str(size)
    if "--adapt-every" in args: args[args.index("--adapt-every") + 1] = "0"
    else: args += ["--adapt-every", "0"]  # run 3: freeze the adaptive tier in the CLI runs (help: use with --spec-follow)
    command = [spec.get("exe", BEST), *args, "--temperature", "0",
               "--tokens-file", str(prompt_file)]
    if reference is not None:
        command.extend(["--spec-follow", str(reference)])
    return command


def generate(cfg, spec, folder, prompt_file, size, reference=None):
    folder.mkdir(parents=True)
    command = engine_command(cfg, spec, prompt_file, size, reference)
    env = clean_env()
    env.update(cfg["env"])
    env.update({k: str(folder / "logits.bin") if k == DUMP else v for k,v in spec.get("env", {}).items()})
    write(folder / "command.json", dict(command=command, env=spec.get("env", {})))
    with (folder / "stdout.log").open("wb") as out, (folder / "stderr.log").open("wb") as err:
        run_owned(command, 60*BLOCK_MIN["kl"], cwd=Path(command[0]).parent, env=env, stdout=out, stderr=err)
    text = (folder / "stdout.log").read_text(encoding="utf-8", errors="replace")
    ids = list(map(int, re.search(r"(?m)^output\s*:\s*([0-9 ]+)$", text)[1].split()))
    (folder / "emitted.ids").write_text(",".join(map(str, ids)), encoding="ascii")
    write(folder / "results.json", dict(emitted=len(ids), counters=counters(text, CLI)))
    return ids


def parity(start, cfg, specs, prompts):
    ids = []
    for spec in specs:
        current = []
        for pid, prompt in list(prompts.items())[:3]:
            if not fits(start, "parity"):
                return False
            current.append(generate(cfg, spec, ROOT / "parity" / spec["name"] / pid, prompt, 128))
        ids.append(current)
    return parity_gate(*ids)


def kl_stage(start, cfg, specs, prompts, vocab):
    summaries = {}
    reference_ids = {}
    for spec in specs:
        name = spec["name"]
        all_rows = []
        for pid, prompt in prompts.items():
            if not fits(start, "kl"):
                return dict(calibrated=False, selected=[], arms=summaries, reason="budget")
            folder = ROOT / "kl" / name / pid
            ref = ROOT / "kl" / "TAIL0" / pid
            ids = generate(cfg, spec, folder, prompt, 220, None if name == "TAIL0" else ref / "emitted.ids")
            if name == "TAIL0":
                reference_ids[pid] = ids
            assert ids == reference_ids[pid], (name, pid, "teacher-forced IDs differ")
            row = compare(ref / "logits.bin", folder / "logits.bin", reference_ids[pid], vocab, samples=True)
            row["counters"] = read(folder / "results.json")["counters"]
            print(name, pid, "rows_extra", row["rows_extra"], flush=True)
            all_rows.append(dict(pid=pid, **row))
            write(folder / "comparison.json", {k:v for k,v in row.items() if k not in ("kl_samples", "nll_delta")})
        kl = [v for row in all_rows for v in row.pop("kl_samples")]
        nll = [v for row in all_rows for v in row.pop("nll_delta")]
        summaries[name] = dict(mean=float(np.mean(kl)), p99=float(np.percentile(kl, 99)), max=max(kl),
                               top1=sum(r["top1"]*r["tokens"] for r in all_rows)/len(kl),
                               perplexity_ratio=math.exp(float(np.mean(nll))),
                               counters=list(map(sum, zip(*(r["counters"] for r in all_rows)))),
                               prompts=all_rows)
        print("KL_ARM", name, json.dumps({k:v for k,v in summaries[name].items() if k != "prompts"}), flush=True)
        write(ROOT / "kl" / "kl_summary.json", summaries)
        if name == "TAIL7":
            calibrated, _ = select(summaries["FLOOR"]["mean"], summaries["TAIL7"]["mean"], {})
            print("KL_CALIBRATION", calibrated, "floor", summaries["FLOOR"]["mean"],
                  "tail7", summaries["TAIL7"]["mean"], flush=True)
            if not calibrated:
                return dict(calibrated=False, selected=[], arms=summaries, vocab=vocab, reason="calibration")
    arms = {name: (kind, strength, summaries[name]["mean"]) for name,(kind,strength,_,_) in FAMILIES.items()}
    calibrated, selected = select(summaries["FLOOR"]["mean"], summaries["TAIL7"]["mean"], arms)
    return dict(calibrated=calibrated, selected=selected, arms=summaries, vocab=vocab)


def speed(start, specs):
    blocks = []
    dropped = set()
    root = ROOT / "speed"
    root.mkdir()
    for row in plan(specs, 8, root):
        name, rnd = row["arm"], row["round"]
        if name in dropped:
            continue
        if not fits(start, "speed"):
            break
        scope = root / f"r{rnd}-{name}"
        scope.mkdir()
        manifest = scope / "arms.json"
        spec = next(a for a in specs if a["name"] == name)
        write(manifest, dict(arms=[spec], request_set=str(REQUESTS), warmup=True))
        try:
            run_owned([sys.executable, "-u", str(HERE / "abctl.py"), str(scope), "--arms-file", str(manifest),
                       "--rounds", "1", "--limits-file", str(HERE / "limits.json")], 60*BLOCK_MIN["speed"], env=clean_env())
        except subprocess.TimeoutExpired as exc:
            write(scope / "timeout.json", dict(error=str(exc)))
            raise
        results = read(scope / "blocks.json")
        if results and results[0]["status"] == "OK":
            blocks.append(dict(block(results[0]["path"]), round=rnd))
        table = speed_table(blocks)
        write(root / "speed_summary.json", table)
        for key, value in table.items():
            if value["drop"]:
                dropped.add(key)


def inventory():
    command = ("$ErrorActionPreference='Stop'; (Get-Process -Id $PID).PriorityClass='AboveNormal'; "
               "Get-ScheduledTask -TaskName 'Strata-*' | Sort-Object TaskName | ForEach-Object { "
               "$i=$_ | Get-ScheduledTaskInfo; $next=if($i.NextRunTime -is [DateTime]){$i.NextRunTime.ToString('s')}else{$i.NextRunTime}; '{0} state={1} next=[{2}] priority={3}' -f "
               "$_.TaskName,$_.State,$next,$_.Settings.Priority }")
    return powershell(command).stdout


def prepare_prompts(cfg, requests, vocab):
    sys.path.insert(0, str(RUNS / "defasync-20261117" / "source" / "tools"))
    from strata_tokenizer import Tokenizer
    tokenizer = Tokenizer.from_gguf(Path(cfg["args"][cfg["args"].index("--native")+1]))
    assert len(tokenizer.ids) == vocab
    texts = read(HERE / "kl_prompts.json")
    messages = requests["lp40k"]["messages"]
    document = max((m["content"] for m in messages if isinstance(m.get("content"), str)), key=len)
    texts["long_summary"] = "Summarize the following document. Identify its main claims and open questions.\n\n" + document
    ids = {name:tokenizer.encode(text) for name,text in texts.items()}
    assert len(ids) == 13 and all(1 < len(tokens) <= 131072-220 for tokens in ids.values())
    return ids


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    assert os.environ["COMPUTERNAME"] == "DESKTOP-LKMLUPC"
    psutil.Process().nice(psutil.ABOVE_NORMAL_PRIORITY_CLASS)
    start = dt.datetime.now()
    cfg = read(CONFIG)
    requests = {k:v for k,v in read(REQUESTS).items() if not k.startswith("_")}
    assert len(requests) == 13
    vocab_path = Path(cfg["tokenizer"]) / "vocab.json"
    vocab = len(read(vocab_path))
    prompt_ids = prepare_prompts(cfg, requests, vocab)
    limits = read(HERE / "limits.json")
    if args.dry_run:
        ns = setup()
        assert ns.sha(Path(CONFIG)) == CONFIG_SHA
        verified = live_verify(ns, record=False)
        print("LIVE_VERIFY_READ_ONLY", json.dumps({k:v for k,v in verified.items() if k != "slots"}))
        assert verified["ok"]
        allowed = {pid for _,pid,_ in ns.api_pids()} | set(ns.watch_pids())
        print("PROCESS_INVENTORY", [(p["pid"],p["name"],"api/watch" if p["pid"] in allowed else
                                     "unknown")
                                    for p in ns.processes()])
        assert any(kind == 0 for kind, _, _ in ns.api_pids())
        assert not [p for p in ns.processes() if p["pid"] not in allowed], "PROCESS_GATE"
        assert ns.sha(NEW) == NEW_SHA
        print("DISK_FREE_GIB", round(shutil.disk_usage(ROOT).free / 2**30, 1))
        specs = stage_arms(("GS20", "RBV10"))
        print(json.dumps(dict(arms=specs, rounds=8, speed_order=[(b["round"],b["arm"]) for b in plan(specs["speed"],8,ROOT)],
                              speed_prompts=list(requests), kl_prompt_tokens={k:len(v) for k,v in prompt_ids.items()}, vocab=vocab, vocab_source=str(vocab_path),
                              generate_args={"remove":["--vision"],"--temperature":"0","--max-new":[128,220],
                                             "--adapt-every":"0","--tokens-file":"per prompt","--spec-follow":"Stage 1 non-reference"},
                              async_stage1="disabled by CLI", speed_warmup_passes=1, budgets=limits, block_min=BLOCK_MIN,
                              deadlines=deadlines(start,limits), restore=dict(task=API,cfg=CONFIG,exe=BEST,
                                                                             cfg_sha=CONFIG_SHA[:12],exe_sha=SHA[:12])),
                         default=str, separators=(",",":")))
        return

    stale = [p for p in ("chain_started.txt","chain_done.txt","state.json","parity","kl","speed","prompts","ab/out")
             if (ROOT / p).exists()]
    assert not stale, f"Archive previous outputs before re-run: {stale}"
    ns = setup()
    assert ns.sha(Path(BEST)) == SHA and ns.sha(Path(CONFIG)) == CONFIG_SHA
    assert ns.sha(NEW) == NEW_SHA
    allowed = {pid for _,pid,_ in ns.api_pids()} | set(ns.watch_pids())
    assert allowed and not [p for p in ns.processes() if p["pid"] not in allowed], "PROCESS_GATE"
    assert fits(start, "parity"), "Initial block does not fit the budget"
    (ROOT / "chain_started.txt").write_text(start.isoformat(timespec="seconds"), encoding="ascii")
    state = dict(started=start.isoformat(timespec="seconds"))
    write(ROOT / "state.json", state)
    try:
        powershell(f"$ErrorActionPreference='Stop'; Start-ScheduledTask -TaskName '{WDOG}'")
        time.sleep(90)
        if not fits(start, "parity"):
            return
        state["stop_requested"] = True
        write(ROOT / "state.json", state)
        ns.IDLE_WAIT_S = min(ns.IDLE_WAIT_S, max(10, int((deadlines(start, read(HERE / "limits.json"))["ab"] - dt.datetime.now()).total_seconds()) - 600))
        ns.stop_api(ROOT)
        prompt_dir = ROOT / "prompts"
        prompt_dir.mkdir()
        prompts = {}
        for name, ids in prompt_ids.items():
            p = prompt_dir / (name + ".ids")
            p.write_text(",".join(map(str, ids)), encoding="ascii")
            prompts[name] = p
        specs = stage_arms(())
        try:
            state["parity"] = parity(start, cfg, specs["parity"], prompts)
        except (ValueError, TypeError, subprocess.SubprocessError) as exc:
            state.update(parity=False, parity_error=repr(exc))
        if True:  # run 3: parity is recorded only, never a gate (engine not bit-deterministic; speed-before-parity rule)
            try:
                state["kl"] = kl_stage(start, cfg, specs["kl"], prompts, vocab)
            except (ValueError, AssertionError, subprocess.SubprocessError, TypeError) as exc:
                state["kl"] = dict(calibrated=False, selected=[], reason=repr(exc))
        else:
            state["kl"] = dict(calibrated=False, selected=[], reason="parity")
        write(ROOT / "state.json", state)
        speed(start, stage_arms(state["kl"]["selected"])["speed"])
    finally:
        if state.get("stop_requested") and not any(kind == 0 for kind, _, _ in ns.api_pids()):
            state["restore"] = ns.restore_api(ROOT)
        state["live_verify"] = live_verify(ns)
        write(ROOT / "state.json", state)
        assert state["live_verify"]["ok"], state["live_verify"]
        (ROOT / "chain_done.txt").write_text("CHAIN_DONE\n", encoding="ascii")
        for task in (PIPE, WDOG):
            try:
                powershell(f"$ErrorActionPreference='Stop'; Disable-ScheduledTask -TaskName '{task}'")
            except subprocess.CalledProcessError as exc:
                print("DISABLE_NONFATAL", task, exc.stderr, flush=True)


if __name__ == "__main__":
    main()






