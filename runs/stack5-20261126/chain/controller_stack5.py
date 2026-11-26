"""STACK5 scheduled entry point."""
import datetime as dt
import json
import os
import subprocess
import sys
import traceback

import controller_lookupchain as lifecycle
from controller_routekl import run_owned
from stack5_kl import kl, smoke

ROOT = lifecycle.ROOT
HERE = lifecycle.HERE


def main():
    assert os.environ["COMPUTERNAME"] == "DESKTOP-LKMLUPC"
    start = dt.datetime.now()
    limits_path = HERE / "limits.json"
    limits = lifecycle.read(limits_path)
    assert (limits["ab_minutes"], limits["restore_after_minutes"],
            limits["watchdog_minutes"], limits["hard_minutes"]) == (85, 85, 95, 100)
    assert not limits["stop_now"]
    restore_at = start + dt.timedelta(minutes=limits["restore_after_minutes"])
    last_block_start = restore_at - dt.timedelta(minutes=3)
    ns = lifecycle.setup()
    before = lifecycle.live_verify(ns)
    cfg = lifecycle.read(lifecycle.CONFIG)
    assert cfg["exe"].lower() == lifecycle.BEST.lower()
    for arm in lifecycle.read(HERE / "arms.json")["arms"]:
        assert ns.sha(arm["exe"]) == arm["sha"], arm["name"]
    allowed = {pid for _, pid, _ in ns.api_pids()} | set(ns.watch_pids())
    foreign = [p for p in ns.processes() if p["pid"] not in allowed]
    assert not foreign, ("PROCESS_GATE", foreign)
    assert not dt.time(7, 45) <= start.time() <= dt.time(8, 20), "START_WINDOW"
    assert not any((ROOT / name).exists() for name in ("chain_started.txt", "chain_done.txt", "state.json", "speed"))
    tasks = lifecycle.inventory()
    (ROOT / "tasks-before-start.txt").write_text(tasks, encoding="utf-8")
    for line in tasks.splitlines():
        if "WDOG" in line and "state=Disabled" not in line:
            assert "state=Running" not in line and "next=[]" in line, line
    speed = ROOT / "speed"
    state = dict(started=start.isoformat(timespec="seconds"), before=before)
    state_path = ROOT / "state.json"
    (ROOT / "chain_started.txt").write_text(state["started"], encoding="ascii")
    lifecycle.write(state_path, state)
    lifecycle.powershell("$ErrorActionPreference='Stop'; Start-ScheduledTask -TaskName '%s'" % lifecycle.WDOG)
    try:
        ns.stop_api(ROOT)
        arms = {arm["name"]: arm for arm in lifecycle.read(HERE / "arms.json")["arms"]}
        smoke(cfg, arms["STK"], restore_at)
        kl(cfg, arms, restore_at)
        command = [sys.executable, "-u", str(HERE / "abctl.py"), str(speed),
                   "--arms-file", str(HERE / "arms.json"), "--rounds", "12",
                   "--limits-file", str(limits_path), "--deadline-iso", last_block_start.isoformat()]
        run_owned(command, max(0, (restore_at - dt.datetime.now()).total_seconds()))
        state["speed"] = lifecycle.read(speed / "progress.json")
    except Exception:
        state["error"] = traceback.format_exc()
        print(state["error"], flush=True)
    finally:
        try:
            ok, check = lifecycle.restore_live(ns)
            state["restore"] = dict(ok=ok, check=check)
        except Exception:
            state["restore"] = dict(ok=False, error=traceback.format_exc())
        lifecycle.write(state_path, state)
        if state["restore"]["ok"]:
            lifecycle.disable_tasks()
            (ROOT / "chain_done.txt").write_text("CHAIN_DONE\n", encoding="ascii")
    if not state["restore"]["ok"]:
        raise RuntimeError("restore verification failed")
    if (speed / "blocks.json").is_file():
        subprocess.run([sys.executable, str(HERE / "stack5_summary.py"), str(speed)], check=True, timeout=60)
    if state.get("speed") != {"completed": 36, "total": 36, "status": "DONE"}:
        raise RuntimeError("STACK5 incomplete; see state.json and speed/progress.json")


if __name__ == "__main__":
    main()
