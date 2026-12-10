"""Owner 14 Nov 2026 night ("make power dynamic instead of fixed"; batch jobs on the config of the 14 Nov rebuild): the
WSL VM is a ceiling and the host watchdog sets the jobs container's CPUs AND memory by need: SESSION (freeze window /
unverified day), OFF_IDLE (off-market, nothing heavy), OFF_HEAVY (off-market and a heavy job runs or is due), never
heavy above the Windows RAM ceiling; memory is lowered only once the container uses less than the new limit.
Fixed clocks, the real session schedule and ops.conf values, a fake Docker, fake heavy / RAM / usage readers."""
import importlib.util
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
IST = timezone(timedelta(hours=5, minutes=30))
SESSION_DAY = datetime(2026, 11, 6, 11, 0, tzinfo=IST)    # a Friday session, inside the freeze
NIGHT = datetime(2026, 11, 6, 20, 0, tzinfo=IST)          # the same Friday, after the close
WEEKEND = datetime(2026, 11, 7, 11, 0, tzinfo=IST)        # a Saturday
MIB = 1024 * 1024


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


wd = _load("watchdog_dynamic_profile", "deploy/docker/watchdog.py")
LIVE_CONF = wd.POLICY.load_conf()
# the profile's behaviour is tested with its own heavy values, VM size and CPUs kept for the live services; the owner's
# live values are asserted once, below
CONF = {**LIVE_CONF, "WSL_VM_NIGHT_MEMORY_MB": "22528", "JOBS_HEAVY_LIVE_CPUS": "2", "JOBS_CPUS_HEAVY": "18",
        "JOBS_MEMORY_HEAVY_MB": "12288", "JOBS_CPUS_OFF_MARKET": "4", "JOBS_HEAVY_WINDOWS_RAM_MAX_PCT": "85", "JOBS_HEAVY_WINDOWS_RAM_HOLD": "1"}
N = {k: float(CONF[k]) for k in ("JOBS_CPUS_SESSION", "JOBS_CPUS_OFF_MARKET", "JOBS_CPUS_HEAVY", "JOBS_MEMORY_MB",
                                 "JOBS_MEMORY_HEAVY_MB", "JOBS_HEAVY_WINDOWS_RAM_MAX_PCT")}
JOBS = f"{wd.PROJECT}-jobs"


def container(cpus, memory_mb):
    labels = {"com.docker.compose.project": wd.PROJECT, "com.docker.compose.service": "jobs"}
    return [{"Name": f"/{JOBS}", "Config": {"Labels": labels}, "State": {"Status": "running"},
             "HostConfig": {"NanoCpus": int(cpus * wd.NANO), "Memory": int(memory_mb * MIB)}}]


class FakeDocker:
    def __init__(self):
        self.calls = []

    def __call__(self, *args, timeout=60):
        self.calls.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")


NIGHT_VM_MB = float(CONF["WSL_VM_NIGHT_MEMORY_MB"]) * 0.975   # T-3804: the kernel shows a little less than .wslconfig
BIG_VM = (NIGHT_VM_MB, 24)   # a night-size VM with room for every heavy CPU (the clamp has its own test)


LIVE_MB = 2000.0   # T-3863: what the live services use (docker stats of every other container)


def step(tmp_path, at, rows, *, heavy="", ram=50.0, used=1000.0, state=None, vm=BIG_VM, switch=False, live=LIVE_MB):
    docker, new_state = FakeDocker(), {}
    note, actions = wd.jobs_cpu_step(rows, state or {}, new_state, CONF, at.timestamp(), blocked="", dry_run=False,
                                     state_dir=tmp_path, docker=docker, heavy_fn=lambda: heavy,
                                     windows_used_fn=lambda: ram, memory_used_fn=lambda: used, vm_size_fn=lambda: vm,
                                     vm_switch=switch, live_used_fn=lambda: live)
    return note, docker.calls, new_state


def rows_of(tmp_path):
    path = tmp_path / wd.REST.REST_LOG
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def update(cpus, memory_mb=None):
    args = ("update", "--cpus", f"{cpus:g}")
    if memory_mb is not None:
        args += ("--memory", f"{memory_mb:g}m", "--memory-swap", f"{memory_mb:g}m")
    return [args + (JOBS,)]


def test_the_profile_values_are_the_owner_config():
    # the 14 Nov rebuild config for heavy jobs; small otherwise; the heavy CPUs fit the 22-CPU VM ceiling
    assert tuple(float(LIVE_CONF[k]) for k in ("JOBS_CPUS_HEAVY", "JOBS_MEMORY_HEAVY_MB", "JOBS_HEAVY_LIVE_CPUS")) == (22, 12288, 0)
    assert N["JOBS_MEMORY_MB"] < N["JOBS_MEMORY_HEAVY_MB"] and N["JOBS_CPUS_OFF_MARKET"] < N["JOBS_CPUS_HEAVY"] <= 22
    jobs = yaml.safe_load((ROOT / "deploy/docker/compose.yaml").read_text(encoding="utf-8"))["services"]["jobs"]
    assert float(jobs["cpus"]) == N["JOBS_CPUS_SESSION"]                       # a recreated container starts small
    assert jobs["mem_limit"] == jobs["memswap_limit"] == f"{CONF['JOBS_MEMORY_MB']}m"


def test_off_market_with_a_heavy_job_goes_heavy_cpus_and_memory_together(tmp_path):
    note, calls, _ = step(tmp_path, WEEKEND, container(N["JOBS_CPUS_OFF_MARKET"], N["JOBS_MEMORY_MB"]),
                          heavy="running: backtest_run")
    assert note["profile"] == "OFF_HEAVY" and note["result"] == "changed"
    assert calls == update(N["JOBS_CPUS_HEAVY"], N["JOBS_MEMORY_HEAVY_MB"])   # memory and swap equal: no swap
    row = rows_of(tmp_path)[-1]
    assert row["profile"] == "OFF_HEAVY" and row["memory_to_mb"] == N["JOBS_MEMORY_HEAVY_MB"]


def test_t3804_the_heavy_profile_needs_the_night_size_of_the_wsl_vm(tmp_path):
    # owner 17 Nov 2026: where the size switches (MM_WSL_VM_SWITCH=1) the VM is 12 GB until the night rest; 12 GB of jobs
    # in it would starve the live services. Below the night size (or unknown) a heavy job stays at OFF_IDLE, said plainly.
    rows = container(N["JOBS_CPUS_OFF_MARKET"], N["JOBS_MEMORY_MB"])
    session_vm = 16384 * 0.975   # a daytime VM below the night size, whatever ops.conf holds today
    for vm in ((session_vm, 12), None):
        note, calls, _ = step(tmp_path, NIGHT, rows, heavy="due in the after-close chain: backtest_run", vm=vm, switch=True)
        assert note["profile"] == "OFF_IDLE" and "not the night size" in note["held"] and calls == []
        assert note["held_plain"].startswith("Night jobs run small: the WSL VM is ")
    note, calls, _ = step(tmp_path, NIGHT, rows, heavy="due in the after-close chain: backtest_run", switch=True)
    assert note["profile"] == "OFF_HEAVY" and calls == update(N["JOBS_CPUS_HEAVY"], N["JOBS_MEMORY_HEAVY_MB"])


def test_t3804_with_the_switch_off_the_heavy_profile_is_never_held_for_the_vm_size(tmp_path):
    # review N1: a machine without MM_WSL_VM_SWITCH=1 (or a watchdog that does not see it) keeps the old behaviour: no
    # night-size hold, only the clamp to what the VM has with room for the live services (T-3863); an unknown size is
    # held at the idle profile (T-3863: read the VM, never assume it)
    rows = container(N["JOBS_CPUS_OFF_MARKET"], N["JOBS_MEMORY_MB"])
    session_vm = 16384 * 0.975   # a daytime VM below the night size, whatever ops.conf holds today
    note, calls, _ = step(tmp_path, NIGHT, rows, heavy="running: backtest_run", vm=(session_vm, 12))
    room = min(int(CONF["JOBS_MEMORY_HEAVY_MB"]), int(session_vm - float(CONF["VM_DOCKER_RESERVE_MB"]) - LIVE_MB))   # 16 GB session VM: the heavy ask is the bound
    assert note["profile"] == "OFF_HEAVY" and "held" not in note and calls == update(10, room)
    note, calls, _ = step(tmp_path, NIGHT, rows, heavy="running: backtest_run", vm=None)
    assert note["profile"] == "OFF_IDLE" and "size is unknown" in note["held"] and calls == []
    assert note["held_plain"].startswith("Night jobs run small: Docker did not say how big the WSL VM is")
    src = (ROOT / "deploy" / "docker" / "watchdog.py").read_text(encoding="utf-8")
    assert src.count("vm_switch=REST.vm_switch_on()") == 2   # the watchdog run and the deploy's --jobs-cpus step


def test_t3804_a_held_heavy_profile_is_said_on_system_health():
    heavy_work = {"machine": {"level": "ok", "line": "Machine memory fine."}}
    shown = wd.with_held_line(heavy_work, {"held_plain": "Night jobs run small: x."})
    assert shown["machine"]["line"] == "Machine memory fine. Night jobs run small: x." and shown["machine"]["jobs_held"]
    assert wd.with_held_line(heavy_work, {}) == heavy_work


def test_t3804_the_heavy_profile_asks_for_no_more_cpus_than_the_vm_has_and_says_so(tmp_path):
    # JOBS_CPUS_HEAVY 18 (owner's value, untouched) in the 16-CPU night VM: `docker update --cpus 18` would be refused
    rows = container(N["JOBS_CPUS_OFF_MARKET"], N["JOBS_MEMORY_MB"])
    note, calls, _ = step(tmp_path, NIGHT, rows, heavy="running: backtest_run", vm=(NIGHT_VM_MB, 16))
    assert note["profile"] == "OFF_HEAVY" and calls == update(14, N["JOBS_MEMORY_HEAVY_MB"])   # 2 CPUs stay live
    assert note["clamped"] == ("Jobs given 14 of 16 CPUs and 12.0 of 21.4 GB: the VM has 16 CPUs / 21.4 GB; 2 CPUs and "
                               "9.4 GB stay with the live services (asked: JOBS_CPUS_HEAVY 18, JOBS_MEMORY_HEAVY_MB 12288).")
    assert rows_of(tmp_path)[-1]["clamped"] == note["clamped"]                 # the rest-log row says it too
    code, line = wd.jobs_cpus_now(NIGHT.timestamp(), inspect_fn=lambda: rows, conf=CONF, state_dir=tmp_path,
                                  docker=FakeDocker(), heavy_why="the rebuild starts next", windows_used_fn=lambda: 40.0,
                                  memory_used_fn=lambda: 300.0, vm_size_fn=lambda: (NIGHT_VM_MB, 16),
                                  live_used_fn=lambda: LIVE_MB)
    assert code == 0 and "Jobs given 14 of 16 CPUs" in line                       # the deploy's one plain line
    assert "clamped" not in step(tmp_path, NIGHT, rows, heavy="running: backtest_run")[0]   # enough CPUs: no clamp


def test_t3804_the_heavy_memory_never_exceeds_the_vm_minus_the_docker_reserve():
    idle = wd.jobs_cpu_target(NIGHT, CONF)
    conf = {**CONF, "JOBS_MEMORY_HEAVY_MB": "22000"}   # a heavy ceiling above what the VM can give
    out = wd.heavy_target(idle, conf, "running: backtest_run", 40.0, (22000.0, 16), live_used_mb=0.0)
    room = 22000 - float(CONF["VM_DOCKER_RESERVE_MB"])
    assert out["profile"] == "OFF_HEAVY" and out["memory_mb"] == room
    assert f"and {room / 1024:.1f} of 21.5 GB" in out["clamped"] and "JOBS_MEMORY_HEAVY_MB 22000" in out["clamped"]
    plain = wd.heavy_target(idle, CONF, "running: backtest_run", 40.0, (22000.0, 24), live_used_mb=0.0)
    assert plain["memory_mb"] == N["JOBS_MEMORY_HEAVY_MB"] and plain["cpus"] == N["JOBS_CPUS_HEAVY"] and "clamped" not in plain


def test_the_owners_pc_never_keeps_a_night_job_small_for_windows_memory():
    # owner 10 Dec 2026: "size rule is always getting missed due to some job or the other"
    idle = wd.jobs_cpu_target(NIGHT, LIVE_CONF)
    out = wd.heavy_target(idle, LIVE_CONF, "running: research_rules", 96.5, (22528.0, 22), live_used_mb=4000.0)
    assert (out["profile"], out["cpus"], out["memory_mb"]) == ("OFF_HEAVY", 22, 12288) and "held" not in out


def test_off_market_without_a_heavy_job_stays_idle(tmp_path):
    note, calls, _ = step(tmp_path, WEEKEND, container(N["JOBS_CPUS_OFF_MARKET"], N["JOBS_MEMORY_MB"]))
    assert note["profile"] == "OFF_IDLE" and note["action"] == "none" and calls == []


def test_in_session_a_heavy_job_never_goes_heavy_and_the_reader_is_not_asked(tmp_path):
    asked = []
    docker, new_state = FakeDocker(), {}
    note, _ = wd.jobs_cpu_step(container(N["JOBS_CPUS_HEAVY"], N["JOBS_MEMORY_HEAVY_MB"]), {}, new_state, CONF,
                               SESSION_DAY.timestamp(), blocked="", dry_run=False, state_dir=tmp_path, docker=docker,
                               heavy_fn=lambda: asked.append(1) or "running: backtest_run",
                               windows_used_fn=lambda: 10.0, memory_used_fn=lambda: 500.0)
    assert note["profile"] == "SESSION" and asked == []
    assert docker.calls == update(N["JOBS_CPUS_SESSION"], N["JOBS_MEMORY_MB"])


def test_above_the_windows_ram_ceiling_it_stays_idle_with_one_line_per_streak(tmp_path):
    ceiling = N["JOBS_HEAVY_WINDOWS_RAM_MAX_PCT"]
    rows = container(N["JOBS_CPUS_OFF_MARKET"], N["JOBS_MEMORY_MB"])
    state = {}
    for ram in (ceiling + 1, ceiling + 5, None):   # None: unknown is held too (fail closed)
        note, calls, state = step(tmp_path, WEEKEND, rows, heavy="due in the after-close chain: research_rules",
                                  ram=ram, state=state)
        assert note["profile"] == "OFF_IDLE" and "ceiling" in note["held"] and calls == []
    held = [r for r in rows_of(tmp_path) if r["event"] == "jobs_heavy_held"]
    assert len(held) == 1 and "research_rules" in held[0]["reason"]
    note, calls, state = step(tmp_path, WEEKEND, rows, heavy="running: research_rules", ram=ceiling, state=state)
    assert note["profile"] == "OFF_HEAVY" and "jobs_heavy_held" not in state


def test_memory_is_lowered_only_once_the_use_is_under_the_new_limit(tmp_path):
    heavy = container(N["JOBS_CPUS_HEAVY"], N["JOBS_MEMORY_HEAVY_MB"])
    note, calls, _ = step(tmp_path, WEEKEND, heavy, used=N["JOBS_MEMORY_MB"] + 100)
    assert calls == update(N["JOBS_CPUS_OFF_MARKET"]) and "memory stays" in note["reason"]   # CPUs now, memory next run
    note, calls, _ = step(tmp_path, WEEKEND, heavy, used=None)
    assert calls == update(N["JOBS_CPUS_OFF_MARKET"])                                          # unknown use: wait
    note, calls, _ = step(tmp_path, WEEKEND, heavy, used=N["JOBS_MEMORY_MB"] - 600)
    assert calls == update(N["JOBS_CPUS_OFF_MARKET"], N["JOBS_MEMORY_MB"]) and note["result"] == "changed"


def test_the_deploy_step_gives_the_rebuild_the_heavy_profile_off_market_only(tmp_path):
    def now_at(at, rows):
        docker = FakeDocker()
        code, line = wd.jobs_cpus_now(at.timestamp(), inspect_fn=lambda: rows, conf=CONF, state_dir=tmp_path,
                                      docker=docker, heavy_why="the deploy's backtest rebuild starts next",
                                      windows_used_fn=lambda: 40.0, memory_used_fn=lambda: 300.0,
                                      vm_size_fn=lambda: BIG_VM, live_used_fn=lambda: LIVE_MB)
        return code, line, docker.calls
    small = container(N["JOBS_CPUS_SESSION"], N["JOBS_MEMORY_MB"])
    code, line, calls = now_at(NIGHT, small)
    assert code == 0 and "OFF_HEAVY" in line and calls == update(N["JOBS_CPUS_HEAVY"], N["JOBS_MEMORY_HEAVY_MB"])
    code, line, calls = now_at(SESSION_DAY, small)
    assert code == 0 and calls == [] and "SESSION" in line


BATCHES = [{"name": "session_backfill", "module": "backtest.tools.backfill", "arg": "", "after_close": True},
           {"name": "backtest_run", "module": "backtest.core.run_wait", "arg": "--session", "after_close": True},
           {"name": "fo_eod_load", "module": "backtest.tools.fo_bhavcopy", "arg": "load", "after_close": True},
           {"name": "fo_bhavcopy_fetch", "module": "backtest.tools.fo_bhavcopy", "arg": "nightly", "after_close": True},
           {"name": "pre_open", "module": "jobs.pre_open", "arg": "", "after_close": False}]
HEAVY = ("backtest_run", "fo_eod_load")


def test_a_heavy_job_is_running_by_its_module_and_first_argument():
    top = ("PID   COMMAND\n"
           "1     python -m jobs.loop\n"
           "42    python -m backtest.tools.fo_bhavcopy nightly --session 2026-11-06\n")
    assert wd.heavy_running(top, BATCHES, HEAVY) == []               # the light fetch of the same module
    top += "43    /opt/venv/bin/python -m backtest.tools.fo_bhavcopy load\n"
    top += "44    python -m backtest.core.run_wait --session 2026-11-06 --gate\n"
    assert wd.heavy_running(top, BATCHES, HEAVY) == ["fo_eod_load", "backtest_run"]


def test_a_heavy_job_is_due_until_it_has_a_final_result_for_the_chains_session():
    assert wd.heavy_due(None, BATCHES, HEAVY) == [] and wd.heavy_due({}, BATCHES, HEAVY) == []
    done = {"session_backfill": {"2026-11-05": {"status": "SUCCESS"}},
            "backtest_run": {"2026-11-05": {"status": "SUCCESS"}}, "fo_eod_load": {"2026-11-05": {"status": "FAILED"}}}
    assert wd.heavy_due(done, BATCHES, HEAVY) == []                  # yesterday's chain ended
    started = {**done, "session_backfill": {**done["session_backfill"], "2026-11-06": {"status": "SUCCESS"}}}
    assert wd.heavy_due(started, BATCHES, HEAVY) == ["backtest_run", "fo_eod_load"]   # tonight's chain began
    retry = {**started, "backtest_run": {"2026-11-06": {"status": "SUCCESS"}},
             "fo_eod_load": {"2026-11-06": {"status": "FAILED", "next_attempt_at": "2026-11-06T21:00:00+05:30"}}}
    assert wd.heavy_due(retry, BATCHES, HEAVY) == ["fo_eod_load"]
    morning = {**done, "pre_open": {"2026-11-09": {"status": "SUCCESS"}}}   # a morning job keys the next session
    assert wd.heavy_due(morning, BATCHES, HEAVY) == []


def test_the_heavy_jobs_in_ops_conf_are_after_close_jobs_of_batches_yaml():
    jobs = {j["name"]: j for j in wd.batch_jobs()}
    names = wd.heavy_jobs(CONF)
    assert names and all(n in jobs and jobs[n]["after_close"] and jobs[n]["module"] for n in names), names
    assert jobs["fo_eod_load"]["arg"] == "load" and jobs["backtest_run"]["module"] == "backtest.core.run_wait"


def test_docker_stats_memory_use_parses():
    assert wd.parse_mem_usage("1.5GiB / 12GiB") == 1536.0
    assert wd.parse_mem_usage("700MiB / 4.5GiB") == 700.0
    assert wd.parse_mem_usage("") is None and wd.parse_mem_usage("-- / --") is None


# -- T-3863 (17 Nov 2026 08:03: `docker update --cpus 18` refused, "only 12 CPUs available") --------------------------
MARKET_VM = (12288.0, 12)   # the market-hours VM (owner 17 Nov: .wslconfig 12 GB / 12 CPUs; docker info NCPU 12)
RESERVE = float(CONF["VM_DOCKER_RESERVE_MB"])


def test_t3863_on_the_market_hours_vm_jobs_get_what_it_has_minus_the_live_services(tmp_path):
    rows = container(N["JOBS_CPUS_OFF_MARKET"], N["JOBS_MEMORY_MB"])
    note, calls, _ = step(tmp_path, NIGHT, rows, heavy="running: backtest_run", vm=MARKET_VM, live=3000.0)
    assert calls == update(10, 12288 - RESERVE - 3000.0) and note["result"] == "changed" and note["profile"] == "OFF_HEAVY"
    assert note["clamped"].startswith("Jobs given 10 of 12 CPUs and 8.1 of 12.0 GB: the VM is at its market-hours size; "
                                      "2 CPUs and 3.9 GB stay with the live services")
    row = rows_of(tmp_path)[-1]
    assert row["result"] == "changed" and row["to"] == 10 and row["clamped"] == note["clamped"]
    # the deploy's --jobs-cpus step (the 08:03 failure) asks the same and says it in its one line
    code, line = wd.jobs_cpus_now(NIGHT.timestamp(), inspect_fn=lambda: rows, conf=CONF, state_dir=tmp_path,
                                  docker=FakeDocker(), heavy_why="the deploy's backtest rebuild starts next",
                                  windows_used_fn=lambda: 40.0, memory_used_fn=lambda: 300.0,
                                  vm_size_fn=lambda: MARKET_VM, live_used_fn=lambda: 3000.0)
    assert code == 0 and "Jobs given 10 of 12 CPUs" in line


def test_t3863_never_below_idle_and_unknown_live_use_keeps_the_idle_memory(tmp_path):
    rows = container(N["JOBS_CPUS_OFF_MARKET"], N["JOBS_MEMORY_MB"])
    note, calls, _ = step(tmp_path, NIGHT, rows, heavy="running: backtest_run", vm=MARKET_VM, live=None)
    assert calls == update(10) and "live services' memory use is unknown" in note["clamped"]
    crowded = step(tmp_path, NIGHT, rows, heavy="running: backtest_run", vm=MARKET_VM, live=11000.0)[1]
    assert crowded == update(10)                                     # no room: memory stays at the idle value
    tiny = step(tmp_path, NIGHT, rows, heavy="running: backtest_run", vm=(12288.0, 4), live=0.0)[1]
    assert tiny == update(N["JOBS_CPUS_OFF_MARKET"], 12288 - RESERVE)   # a 4-CPU VM: the idle CPUs, never above the VM


def test_t3863_in_session_the_market_hours_vm_changes_nothing(tmp_path):
    # inside the session hold the SESSION profile stands: no heavy profile, no docker call, no row
    rows = container(N["JOBS_CPUS_SESSION"], N["JOBS_MEMORY_MB"])
    note, calls, _ = step(tmp_path, SESSION_DAY, rows, heavy="running: backtest_run", vm=MARKET_VM, live=3000.0)
    assert note["profile"] == "SESSION" and note["action"] == "none" and calls == []
    assert rows_of(tmp_path) == []


def test_t3863_live_use_is_every_container_but_jobs():
    text = (f"{JOBS} 3GiB / 4.5GiB\nmarketmind-prod-ideas 1GiB / 2GiB\n"
            "marketmind-prod-feed-collector 512MiB / 1GiB\n")
    assert wd.live_used_mb(text) == 1536.0
    assert wd.live_used_mb("") is None and wd.live_used_mb("x ? / 1GiB") is None
    src = (ROOT / "deploy" / "docker" / "watchdog.py").read_text(encoding="utf-8")
    assert src.count("live_used_fn=live_containers_used_mb") == 2   # the watchdog run and the deploy's --jobs-cpus step


# ── T-3803 (17 Nov 2026 07:49-07:51 IST) ─────────────────────────────────────────────────────────────────────────────
# rest-log.jsonl: Windows RAM 88.2 % crossed the 85 % ceiling, the watchdog cut jobs from 18 to 4 CPUs under
# backtest_stale_rebuild (558 of 758, 14 minutes from its end), the rebuild stopped itself, a minute later the profile
# was heavy again and the rebuild restarted. That night the profile flipped eleven times.
HEAVY_ROWS = container(N["JOBS_CPUS_HEAVY"], N["JOBS_MEMORY_HEAVY_MB"])
IDLE_ROWS = container(N["JOBS_CPUS_OFF_MARKET"], N["JOBS_MEMORY_MB"])
ABOVE = N["JOBS_HEAVY_WINDOWS_RAM_MAX_PCT"] + 3.2


def test_t3803_a_running_heavy_job_is_never_shrunk_above_the_windows_ram_ceiling(tmp_path):
    state = {}
    for ram in (ABOVE, ABOVE + 2, None):   # None: an unknown RAM use never shrinks a running job either
        note, calls, state = step(tmp_path, WEEKEND, HEAVY_ROWS, heavy="running: backtest_stale_rebuild", ram=ram,
                                  used=9500.0, state=state)
        assert calls == []                                    # old code: update --cpus 4 under the running rebuild
        assert note["profile"] == "OFF_HEAVY" and note["action"] == "none" and "held" not in note
    assert [r["event"] for r in rows_of(tmp_path)] == ["jobs_heavy_kept"]   # one line per streak, no change row
    assert rows_of(tmp_path)[0]["reason"] == (
        f"Windows memory use is {ABOVE:g}% (the ceiling is {N['JOBS_HEAVY_WINDOWS_RAM_MAX_PCT']:g}%) while "
        "backtest_stale_rebuild is running: the jobs service keeps its 18 CPUs / 12.0 GB so the job can finish. "
        "Nothing new gets the larger size until the memory use is back under the ceiling.")
    shown = wd.with_held_line({"machine": {"line": "Machine memory tight."}}, note)   # System > Health says it
    assert "the jobs service keeps its 18 CPUs" in shown["machine"]["line"]
    # the job ended: the container goes back to the idle profile at once (the ceiling did not ask for it: no wait)
    note, calls, state = step(tmp_path, WEEKEND, HEAVY_ROWS, heavy="", ram=ABOVE, used=1000.0, state=state)
    assert calls == update(N["JOBS_CPUS_OFF_MARKET"], N["JOBS_MEMORY_MB"]) and "jobs_heavy_kept" not in state


def test_t3803_above_the_ceiling_a_job_that_has_not_started_gets_nothing_new(tmp_path):
    for why in ("due in the after-close chain: backtest_stale_rebuild", "running: backtest_stale_rebuild"):
        note, calls, _ = step(tmp_path, WEEKEND, IDLE_ROWS, heavy=why, ram=ABOVE)
        assert note["profile"] == "OFF_IDLE" and calls == [] and "ceiling" in note["held"]   # never raised above it
    # a job that is only due does not keep a large container above the ceiling (nothing is running in it)
    note, calls, _ = step(tmp_path, WEEKEND, HEAVY_ROWS, heavy="due in the after-close chain: research_rules", ram=ABOVE)
    assert calls == update(N["JOBS_CPUS_OFF_MARKET"], N["JOBS_MEMORY_MB"])


def test_t3803_the_ceiling_turns_the_profile_back_only_after_the_hold_time(tmp_path):
    hold = timedelta(minutes=wd.JOBS_PROFILE_HOLD_MINUTES_DEFAULT)
    due = "due in the after-close chain: research_rules"
    t0 = NIGHT
    note, calls, state = step(tmp_path, t0, IDLE_ROWS, heavy=due, ram=50.0)
    assert calls == update(N["JOBS_CPUS_HEAVY"], N["JOBS_MEMORY_HEAVY_MB"]) and state["jobs_profile"]["profile"] == "OFF_HEAVY"
    # a minute later the RAM use is above the ceiling: old code lowered at once (and raised again a minute after)
    note, calls, state = step(tmp_path, t0 + timedelta(minutes=1), HEAVY_ROWS, heavy=due, ram=ABOVE, state=state)
    assert calls == [] and note["action"] == "none" and "turns it back only 10 min after a change" in note["waits"]
    assert f"changed to OFF_HEAVY at {t0:%H:%M} IST" in note["waits"]
    note, calls, state = step(tmp_path, t0 + hold, HEAVY_ROWS, heavy=due, ram=ABOVE, state=state)
    assert calls == update(N["JOBS_CPUS_OFF_MARKET"], N["JOBS_MEMORY_MB"]) and state["jobs_profile"]["by_ceiling"] is True
    # the RAM use dips under the ceiling a minute later: no raise yet, the same hold time after the lowering
    note, calls, state = step(tmp_path, t0 + hold + timedelta(minutes=1), IDLE_ROWS, heavy=due, ram=50.0, state=state)
    assert calls == [] and "changed to OFF_IDLE" in note["waits"]
    note, calls, state = step(tmp_path, t0 + hold + hold, IDLE_ROWS, heavy=due, ram=50.0, state=state)
    assert calls == update(N["JOBS_CPUS_HEAVY"], N["JOBS_MEMORY_HEAVY_MB"])
    changes = [(r["from"], r["to"]) for r in rows_of(tmp_path) if r["event"] == "jobs_cpus"]
    assert changes == [(4.0, 18.0), (18.0, 4.0), (4.0, 18.0)]             # three changes in 20 minutes, not one a minute


def test_t3803_a_first_heavy_job_and_a_job_after_a_finished_one_never_wait(tmp_path):
    # the lowering after a job that ended is not the ceiling's: the next heavy job gets the heavy profile at once
    before = {"jobs_profile": {"profile": "OFF_HEAVY", "at": NIGHT.timestamp() - 60, "by_ceiling": False}}
    note, calls, state = step(tmp_path, NIGHT, HEAVY_ROWS, heavy="", ram=50.0, state=before)
    assert calls == update(N["JOBS_CPUS_OFF_MARKET"], N["JOBS_MEMORY_MB"]) and state["jobs_profile"]["by_ceiling"] is False
    note, calls, state = step(tmp_path, NIGHT + timedelta(minutes=1), IDLE_ROWS, heavy="running: backtest_run", ram=50.0,
                              state=state)
    assert calls == update(N["JOBS_CPUS_HEAVY"], N["JOBS_MEMORY_HEAVY_MB"])


def test_t3803_the_session_profile_is_never_kept_or_delayed(tmp_path):
    # the freeze start: session size at once, whatever runs in the container and whenever the profile last changed
    asked = []
    docker, new_state = FakeDocker(), {}
    state = {"jobs_profile": {"profile": "OFF_HEAVY", "at": SESSION_DAY.timestamp() - 60, "by_ceiling": False},
             "jobs_heavy_kept": True}
    note, _ = wd.jobs_cpu_step(HEAVY_ROWS, state, new_state, CONF, SESSION_DAY.timestamp(), blocked="", dry_run=False,
                               state_dir=tmp_path, docker=docker,
                               heavy_fn=lambda: asked.append(1) or "running: backtest_stale_rebuild",
                               windows_used_fn=lambda: ABOVE, memory_used_fn=lambda: 500.0)
    assert note["profile"] == "SESSION" and asked == [] and "kept" not in note
    assert docker.calls == update(N["JOBS_CPUS_SESSION"], N["JOBS_MEMORY_MB"]) and "jobs_heavy_kept" not in new_state


def test_a_deploy_grants_no_heavy_profile_while_the_deploy_rebuild_switch_is_off(tmp_path):
    """19 Nov 2026 16:03 (owner: a deploy must not start the backtest rebuild): the watchdog's post-deploy step granted 18 CPUs
    'because the deploy's backtest rebuild starts next' while loop.stale_rebuild.on_deploy was false."""
    off = tmp_path / "batches_off.yaml"
    off.write_text("loop:\n  stale_rebuild: {quiet_minutes: 120, on_deploy: false}\n", encoding="utf-8")
    on = tmp_path / "batches_on.yaml"
    on.write_text("loop:\n  stale_rebuild: {quiet_minutes: 120, on_deploy: true}\n", encoding="utf-8")
    assert wd.deploy_rebuild_reason(off) == ""
    assert wd.deploy_rebuild_reason(on) == wd.DEPLOY_REBUILD_WHY
    assert wd.deploy_rebuild_reason(tmp_path / "missing.yaml") == wd.DEPLOY_REBUILD_WHY
