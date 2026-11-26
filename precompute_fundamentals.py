"""Start the optional company-history download in the background, then return at once.

Runs as an update step before the holdings check.  It never waits for the download and
always exits 0, so prices, signals and holdings are never delayed or failed by it.
The worker itself (download_fundamentals.py --automatic) is authoritative: it takes the
worker lock, admits one automatic batch per India date and re-checks the pilot marker's
parser version.  This launcher only skips obvious no-ops so no process is started for them.

Project modules are imported lazily and every failure is caught, so even a Python without
lxml, pandas or requests cannot turn this optional step into a failed update.
"""
from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from importlib.util import find_spec
from pathlib import Path

ROOT = Path(__file__).resolve().parent
IST = timezone(timedelta(hours=5, minutes=30))
LOG_NAME = 'worker.log'


@dataclass
class LaunchResult:
    status: str  # started | already-running | deferred | failed
    message: str


def worker_python(repo_root: Path) -> str | None:
    """The project's .venv Python (it has lxml); else this Python if it has lxml; else None."""
    for rel in ('.venv/Scripts/python.exe', '.venv/bin/python'):
        candidate = Path(repo_root) / rel
        if candidate.exists():
            return str(candidate)
    return sys.executable if find_spec('lxml') else None


def _deferral(data_root: Path, now: datetime) -> str | None:
    from core.fundamentals_store import read_state
    marker = read_state('pilot_validated', None, root=data_root) or {}
    if marker.get('passed') is not True:
        return 'Company history waits for a validated pilot; nothing started.'
    blocked = read_state('blocked_until', None, root=data_root)
    if blocked and now < datetime.fromisoformat(blocked):
        return f'Company history paused: the website blocked requests until {blocked}.'
    if read_state('automatic_day', '', root=data_root) == now.astimezone(IST).date().isoformat():
        return 'Company history already ran its batch today.'
    if (data_root / 'stop.request').exists():
        return 'Company history is stopped; run download_fundamentals.py --resume to continue.'
    return None


def _is_running(data_root: Path) -> bool:
    from core.fundamentals_http import WorkerLock
    try:
        with WorkerLock(data_root):
            return False
    except BlockingIOError:
        return True


def _spawn_options() -> dict:
    if sys.platform == 'win32':
        flags = subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        return {'creationflags': flags}
    return {'start_new_session': True}


def launch_refresh(repo_root: Path, *, spawn=subprocess.Popen, python_bin: str | None = None,
                   now: datetime | None = None, data_root: Path | None = None) -> LaunchResult:
    repo_root = Path(repo_root)
    now = now or datetime.now(timezone.utc)
    try:
        if data_root is None:
            from core.fundamentals_store import DEFAULT_ROOT
            data_root = DEFAULT_ROOT
        data_root = Path(data_root)
        reason = _deferral(data_root, now)
        if reason:
            return LaunchResult('deferred', reason)
        if _is_running(data_root):
            return LaunchResult('already-running', 'Company history download is already running.')
        if python_bin is None:
            return LaunchResult('failed', 'No Python with lxml found (expected .venv); company history not started.')
        data_root.mkdir(parents=True, exist_ok=True)
        args = [python_bin, str(repo_root / 'download_fundamentals.py'), '--automatic', '--data-dir', str(data_root)]
        with open(data_root / LOG_NAME, 'ab') as log:  # the child keeps its own copy of the handle
            spawn(args, cwd=str(repo_root), stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                  close_fds=True, **_spawn_options())
        return LaunchResult('started', f'Company history batch started in the background (log: {data_root / LOG_NAME}).')
    except Exception as exc:  # optional work: report, never fail the update
        return LaunchResult('failed', f'Company history not started: {type(exc).__name__}: {exc}')


def main() -> int:
    try:
        result = launch_refresh(ROOT, python_bin=worker_python(ROOT))
    except Exception as exc:  # e.g. a missing library at import time
        result = LaunchResult('failed', f'Company history not started: {type(exc).__name__}: {exc}')
    print(f'precompute_fundamentals: {result.status}: {result.message}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
