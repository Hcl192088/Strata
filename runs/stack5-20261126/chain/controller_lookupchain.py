"""LCQ 2-arm chain controller (cloned from controller_mtpq4confirm.py, 2026-11-23).

Arms: BASE (live config as is) / LC3 (live config + --lookup-chain 3), same live exe,
11 rounds ABBA = 22 blocks, 10 requests per block (warm-up + measured).
No parity stage: greedy output across engine restarts is not reproducible (see STACK4ARM).
Restore path kept from the source chain: every cleanup step is logged, never raised; the live
API is restarted by Task Scheduler (`schtasks /Run /TN Strata-Task020-API`), then verified 120 s
later (health loaded + engine exe sha + config sha) before chain_done.txt is written.
"""
import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import psutil

from abctl import BEST, CONFIG, CONFIG_SHA, SHA
from controller_routekl import inventory, powershell, read, write

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PIPE = "Strata-STACK5-PIPE"
WDOG = "Strata-STACK5-WDOG"
API = "Strata-Task020-API"
ROUNDS = "11"
RESTORE_WAIT_S = 120


def setup():
    sys.path.insert(0, str(ROOT / "base-copy"))
    import base
    ns = base.ns
    ns.EXE_C, ns.EXE_C_SHA = Path(BEST), SHA
    ns.CONFIG, ns.CONFIG_SHA = Path(CONFIG), CONFIG_SHA
    ns.log.path = ROOT / "controller.log"
    return ns


def log(text):
    with (ROOT / "controller.log").open("a", encoding="utf-8") as fh:
        fh.write("%s %s\n" % (dt.datetime.now().isoformat(timespec="seconds"), text))


def live_verify(ns):
    health = ns.http_json("/health", 8)
    cfg = read(CONFIG)
    engines = [pid for kind, pid, _ in ns.api_pids() if kind == 0]
    from psutil import Process
    for pid in engines:
        env = Process(pid).environ()
        for key in ("STRATA_EXP_MODE", "STRATA_ATTN_DAILY", "STRATA_ROUTE_PRIOR"):
            assert env.get(key) == cfg["env"][key], key
    hashes = [ns.sha(Path(Process(pid).exe())) for pid in engines]
    result = dict(loaded=health.get("loaded"), model=health.get("model"),
                  exe_sha=hashes, cfg_sha=ns.sha(Path(CONFIG)))
    assert result == dict(loaded=True, model=cfg["model_name"], exe_sha=[SHA], cfg_sha=CONFIG_SHA), result
    return result


def run_summary():
    try:
        r = subprocess.run([sys.executable, "-u", str(HERE / "speed_summary.py"), str(ROOT)],
                           capture_output=True, timeout=180)
        print("SPEED_SUMMARY_RC", r.returncode,
              (r.stdout + r.stderr).decode("utf-8", "replace")[-1200:], flush=True)
        return r.returncode
    except Exception as exc:
        print("SPEED_SUMMARY_ERROR", repr(exc), flush=True)
        return -1


def restore_live(ns):
    """Restore via Task Scheduler, wait 120 s, re-check, log both, return (ok, check)."""
    log_path = ROOT / "restore.log"

    def note(text):
        try:
            with log_path.open("a", encoding="utf-8") as fh:
                fh.write("%s %s\n" % (dt.datetime.now().isoformat(timespec="seconds"), text))
        except Exception as exc:
            print("RESTORE_LOG_ERROR", repr(exc), flush=True)
    note("restore_begin")
    try:
        own = [c for c in psutil.Process().children(recursive=True)
               if (c.name() or "").lower() == "strata.exe"]
        for c in own:
            note("terminate_own_engine pid=%d" % c.pid)
            try:
                c.terminate()
            except Exception as exc:
                note("terminate_own_engine_error pid=%d %r" % (c.pid, exc))
        t0 = time.time()
        while time.time() - t0 < 90 and ns.engines():
            time.sleep(1)
        note("own_engine_wait_left=%s secs=%.1f" % (json.dumps(ns.engines()), time.time() - t0))
    except Exception as exc:
        note("own_engine_cleanup_error %r" % (exc,))
    try:
        if any(kind == 0 for kind, _, _ in ns.api_pids()):
            note("live engine already present")
        else:
            r = subprocess.run(["schtasks", "/Run", "/TN", API], check=True, capture_output=True, timeout=60)
            note("schtasks_run rc=%d" % r.returncode)
    except Exception as exc:
        note("schtasks_run_error %r" % (exc,))
    try:
        note("first_check %s" % json.dumps(live_verify(ns)))
    except Exception as exc:
        note("first_check pending %r" % (exc,))
    note("wait_before_second_check=%d" % RESTORE_WAIT_S)
    time.sleep(RESTORE_WAIT_S)
    try:
        live_verify(ns)
        health = ns.http_json("/health", 20)
        engines = [pid for kind, pid, _ in ns.api_pids() if kind == 0]
        from psutil import Process
        check = dict(health=health, engine_pids=engines,
                     exe_sha=[ns.sha(Path(Process(pid).exe())) for pid in engines],
                     cfg_sha=ns.sha(Path(CONFIG)))
    except Exception as exc:
        check = dict(error=repr(exc))
    ok = bool(check.get("health", {}).get("loaded")) if isinstance(check.get("health"), dict) else False
    ok = ok and check.get("exe_sha") == [SHA] and check.get("cfg_sha") == CONFIG_SHA
    note("second_check ok=%s health_loaded=%s exe_sha=%s cfg_sha=%s model=%s engine_pids=%s" % (
        ok,
        check.get("health", {}).get("loaded") if isinstance(check.get("health"), dict) else None,
        json.dumps(check.get("exe_sha")), check.get("cfg_sha"),
        check.get("health", {}).get("model") if isinstance(check.get("health"), dict) else None,
        json.dumps(check.get("engine_pids"))))
    return ok, check


def disable_tasks():
    for task in (PIPE, WDOG):
        try:
            powershell("$ErrorActionPreference='Stop'; Disable-ScheduledTask -TaskName '%s'" % task)
            log("disabled task %s" % task)
        except Exception as exc:
            log("disable_task_error %s %r" % (task, exc))


def main():
    assert os.environ["COMPUTERNAME"] == "DESKTOP-LKMLUPC"
    start = dt.datetime.now()
    limits_path = HERE / "limits.json"
    limits = read(limits_path)
    manifest = read(HERE / "arms.json")
    speed = ROOT / "speed"
    cmd = [sys.executable, "-u", str(HERE / "abctl.py"), str(speed),
           "--arms-file", str(HERE / "arms.json"), "--rounds", ROUNDS,
           "--limits-file", str(limits_path)]
    ns = setup()
    state = dict(started=start.isoformat(timespec="seconds"), before=live_verify(ns))
    for arm in manifest["arms"]:
        assert ns.sha(Path(arm["exe"])) == arm["sha"], arm["name"]
    allow = {pid for _, pid, _ in ns.api_pids()} | set(ns.watch_pids())
    assert not [(p["pid"], p["name"]) for p in ns.processes() if p["pid"] not in allow], "PROCESS_GATE"
    print("LIVE_VERIFY_READ_ONLY", json.dumps(state["before"]), flush=True)
    if sys.argv[1:] == ["--dry-run"]:
        subprocess.run([*cmd, "--dry-run"], check=True)
        return
    assert not sys.argv[1:]
    assert not dt.time(7, 45) <= start.time() <= dt.time(8, 20), "START_WINDOW"
    assert not limits["stop_now"]
    for path in ("chain_started.txt", "chain_done.txt", "state.json", "parity", "speed"):
        assert not (ROOT / path).exists(), path
    tasks = inventory()
    (ROOT / "tasks-before-start.txt").write_text(tasks, encoding="utf-8")
    for line in tasks.splitlines():
        if "WDOG" in line and "state=Disabled" not in line:
            assert "state=Running" not in line and "next=[]" in line, line
    (ROOT / "chain_started.txt").write_text(state["started"], encoding="ascii")
    write(ROOT / "state.json", state)
    powershell("$ErrorActionPreference='Stop'; Start-ScheduledTask -TaskName '%s'" % WDOG)
    try:
        ns.stop_api(ROOT)
        if read(limits_path)["stop_now"]:
            return
        deadline = start + dt.timedelta(minutes=limits["ab_minutes"])
        speed.mkdir()
        subprocess.run([*cmd, "--deadline-iso", deadline.isoformat()], check=True)
    finally:
        state["speed_summary_rc"] = run_summary()
        write(ROOT / "state.json", state)
        ok = False
        try:
            if not any(kind == 0 for kind, _, _ in ns.api_pids()):
                ok, check = restore_live(ns)
                state["restore"] = dict(ok=ok, check=check)
            else:
                state["restore"] = dict(skipped="api engine still present")
                log("restore_skipped api_engine_present")
        except Exception as exc:
            state["restore_error"] = repr(exc)
            log("restore_error %r" % (exc,))
        try:
            state["live_verify_after"] = live_verify(ns)
        except Exception as exc:
            state["live_verify_after_error"] = repr(exc)
            log("live_verify_after_error %r" % (exc,))
        write(ROOT / "state.json", state)
        if ok:
            (ROOT / "chain_done.txt").write_text("CHAIN_DONE\n", encoding="ascii")
            log("chain_done written after verified restore")
            disable_tasks()
        else:
            log("chain_done_not_written restore_not_verified")


if __name__ == "__main__":
    from hcq8_controller import main as hcq8_main
    hcq8_main()
