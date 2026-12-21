"""Exercise the daily schedule with a fake launchctl and a temporary home."""

from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import plistlib
from subprocess import CompletedProcess

import pytest

spec = spec_from_file_location("schedule", Path(__file__).resolve().parents[1] / "scripts" / "schedule.py")
schedule = module_from_spec(spec)
spec.loader.exec_module(schedule)


@pytest.fixture
def job(tmp_path, monkeypatch):
    root = tmp_path / "example checkout"
    root.mkdir()
    monkeypatch.setattr(schedule, "ROOT", root)
    monkeypatch.setattr(schedule.Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr(schedule.os, "getuid", lambda: 501)
    python = root / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.symlink_to(schedule.sys.executable)
    monkeypatch.setattr(schedule.sys, "executable", str(python))
    path = tmp_path / "Library" / "LaunchAgents" / f"{schedule.LABEL}.plist"
    state = {"path": None, "fail": None, "calls": []}

    def fake(*args):
        action = args[0]
        state["calls"].append(args)
        if state["fail"] == action:
            return CompletedProcess(args, 5, "", "failed")
        if action == "print":
            if not state["path"]:
                return CompletedProcess(args, 113, "", "Could not find service")
            return CompletedProcess(args, 0, f"\tpath = {state['path']}\n\tstate = waiting\n", "")
        if action == "bootstrap":
            state["path"] = args[2]
        elif action == "bootout":
            state["path"] = None
        return CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(schedule, "launchctl", fake)
    return path, state


def test_schedule_and_repeat_operations(job, capsys):
    path, state = job
    schedule.manage("install")
    cfg = plistlib.loads(path.read_bytes())
    assert cfg["ProgramArguments"] == [schedule.sys.executable, "-u", "-m", "backcast.cli", "collect"]
    assert cfg["WorkingDirectory"] == str(schedule.ROOT)
    assert cfg["StartCalendarInterval"] == {"Hour": 6, "Minute": 15}
    assert not cfg.get("RunAtLoad")
    data = schedule.ROOT / "data"
    assert cfg["EnvironmentVariables"] == {"BACKCAST_HOME": str(data)}
    assert data.is_dir()
    assert Path(cfg["StandardOutPath"]).parent == Path(cfg["StandardErrorPath"]).parent == data
    schedule.manage("install")
    schedule.manage("status")
    assert "state = waiting" in capsys.readouterr().out
    schedule.manage("uninstall")
    schedule.manage("uninstall")
    assert not path.exists()
    assert [c for c in state["calls"] if c[0] != "print"] == [
        ("bootstrap", "gui/501", str(path)), ("bootout", f"gui/501/{schedule.LABEL}")]


@pytest.mark.parametrize("action", ["install", "uninstall"])
def test_job_collisions(job, action):
    path, state = job
    state["path"] = "/another/job.plist"
    with pytest.raises(SystemExit, match="different job"):
        schedule.manage(action)
    path.parent.mkdir(parents=True)
    other = plistlib.dumps({"Label": schedule.LABEL, "Program": "other"})
    path.write_bytes(other)
    with pytest.raises(SystemExit, match="Another configuration"):
        schedule.manage(action)
    assert path.read_bytes() == other
    assert all(c[0] == "print" for c in state["calls"])


def test_launchctl_failure_preserves_existing_jobs(job):
    path, state = job
    for action in ("print", "bootstrap"):
        state["fail"] = action
        with pytest.raises(SystemExit, match="failed"):
            schedule.manage("install")
        assert not path.exists()
    state["fail"] = "bootout"
    schedule.manage("install")
    with pytest.raises(SystemExit, match="failed"):
        schedule.manage("uninstall")
    assert path.exists()
