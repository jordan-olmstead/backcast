"""Manage the per-user macOS schedule for backcast collect."""

import argparse
import os
from pathlib import Path
import plistlib
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
LABEL = "local.backcast.collect"


def config():
    data = ROOT / "data"
    return {
        "Label": LABEL,
        # Resolving this symlink would bypass the virtual environment.
        "ProgramArguments": [sys.executable, "-u", "-m", "backcast.cli", "collect"],
        "WorkingDirectory": str(ROOT),
        "EnvironmentVariables": {"BACKCAST_HOME": str(data)},
        "StartCalendarInterval": {"Hour": 6, "Minute": 15},
        "StandardOutPath": str(data / "collect.log"),
        "StandardErrorPath": str(data / "collect.err"),
        "Umask": 0o077,
    }


def launchctl(*args):
    return subprocess.run(["/bin/launchctl", *args], capture_output=True, text=True)


def manage(action):
    domain = f"gui/{os.getuid()}"
    target = f"{domain}/{LABEL}"
    path = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
    job = config()
    if path.is_symlink() or (path.exists() and path.read_bytes() != plistlib.dumps(job)):
        sys.exit(f"Another configuration uses {path}. Check the checkout and Python environment.")

    current = launchctl("print", target)
    loaded = current.returncode == 0
    lines = [line.strip() for line in current.stdout.splitlines()]
    if loaded:
        if not path.exists() or f"path = {path}" not in lines:
            sys.exit(f"A different job uses {target}.")
    elif current.returncode != 113 and "Could not find service" not in current.stderr:
        sys.exit(current.stderr.strip() or f"Cannot inspect {target}")

    if action == "uninstall":
        if loaded:
            result = launchctl("bootout", target)
            if result.returncode:
                sys.exit(result.stderr.strip() or f"Cannot unload {target}")
        path.unlink(missing_ok=True)
        print(f"{LABEL} uninstalled")
        return

    if action == "install" and not loaded:
        (ROOT / "data").mkdir(mode=0o700, exist_ok=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        created = not path.exists()
        if created:
            with path.open("xb") as f:
                plistlib.dump(job, f)
        result = launchctl("bootstrap", domain, str(path))
        if result.returncode:
            if created:
                path.unlink()
            sys.exit(result.stderr.strip() or f"Cannot load {target}")
        loaded = True

    if not loaded:
        sys.exit(f"{LABEL} is not loaded")
    print(f"{LABEL} loaded, daily at 06:15 local time")
    if action == "status":
        for line in lines:
            if line.startswith(("state = ", "last exit code = ", "runs = ")):
                print(line)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["install", "status", "uninstall"])
    args = parser.parse_args()
    if sys.platform != "darwin":
        sys.exit("This schedule uses macOS launchd.")
    manage(args.action)


if __name__ == "__main__":
    main()
