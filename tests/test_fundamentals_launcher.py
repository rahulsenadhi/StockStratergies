import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest

import precompute_fundamentals as pf
from core.fundamentals_http import WorkerLock
from core.fundamentals_writer import write_state
from core.screener_history import PARSER_VERSION, POLICY_VERSION

NOW = datetime(2026, 11, 26, 6, 0, tzinfo=timezone.utc)  # 11:30 IST


class Spawn:
    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    def __call__(self, args, **kwargs):
        if self.fail:
            raise OSError('cannot start')
        self.calls.append((args, kwargs))


def ready(root):
    write_state('pilot_validated', {'parser': PARSER_VERSION, 'policy': POLICY_VERSION, 'passed': True}, root=root)
    return root


def launch(tmp_path, spawn, **kwargs):
    return pf.launch_refresh(tmp_path, spawn=spawn, python_bin='py.exe', now=NOW,
                             data_root=kwargs.pop('data_root', tmp_path / 'data'), **kwargs)


def test_starts_hidden_detached_automatic_worker(tmp_path):
    ready(tmp_path / 'data')
    spawn = Spawn()
    r = launch(tmp_path, spawn)
    assert r.status == 'started'
    (args, kw), = spawn.calls
    assert args == ['py.exe', str(tmp_path / 'download_fundamentals.py'), '--automatic',
                    '--data-dir', str(tmp_path / 'data')]
    assert kw['cwd'] == str(tmp_path)
    assert kw['stdin'] is subprocess.DEVNULL and kw['stderr'] is subprocess.STDOUT
    assert kw['stdout'].name == str(tmp_path / 'data' / 'worker.log')
    assert kw['stdout'].closed  # the launcher keeps no handle open
    if sys.platform == 'win32':
        assert kw['creationflags'] & subprocess.CREATE_NO_WINDOW
        assert kw['creationflags'] & subprocess.DETACHED_PROCESS
    else:
        assert kw['start_new_session'] is True


@pytest.mark.parametrize('setup,word', [
    (lambda d: None, 'pilot'),
    (lambda d: write_state('blocked_until', (NOW + timedelta(hours=5)).isoformat(), root=d), 'blocked'),
    (lambda d: write_state('automatic_day', '2026-11-26', root=d), 'today'),
    (lambda d: (d / 'stop.request').touch(), 'stop'),
])
def test_defers_without_starting(tmp_path, setup, word):
    d = tmp_path / 'data'
    d.mkdir()
    if word != 'pilot':
        ready(d)
    setup(d)
    spawn = Spawn()
    r = launch(tmp_path, spawn)
    assert r.status == 'deferred' and word in r.message.lower()
    assert spawn.calls == []


def test_yesterdays_batch_and_expired_block_do_not_defer(tmp_path):
    d = ready(tmp_path / 'data')
    write_state('automatic_day', '2026-11-25', root=d)
    write_state('blocked_until', (NOW - timedelta(minutes=1)).isoformat(), root=d)
    assert launch(tmp_path, Spawn()).status == 'started'


def test_running_worker_is_not_doubled(tmp_path):
    d = ready(tmp_path / 'data')
    spawn = Spawn()
    with WorkerLock(d):
        r = launch(tmp_path, spawn)
    assert r.status == 'already-running' and spawn.calls == []


def test_spawn_failure_is_reported_not_raised(tmp_path):
    ready(tmp_path / 'data')
    r = launch(tmp_path, Spawn(fail=True))
    assert r.status == 'failed' and 'cannot start' in r.message


def test_missing_parser_python_is_reported(tmp_path):
    ready(tmp_path / 'data')
    spawn = Spawn()
    r = pf.launch_refresh(tmp_path, spawn=spawn, python_bin=None, now=NOW, data_root=tmp_path / 'data')
    assert r.status == 'failed' and 'lxml' in r.message and spawn.calls == []


def test_worker_python_prefers_project_venv(tmp_path):
    venv = tmp_path / '.venv' / ('Scripts/python.exe' if sys.platform == 'win32' else 'bin/python')
    venv.parent.mkdir(parents=True)
    venv.write_text('')
    assert pf.worker_python(tmp_path) == str(venv)


def test_main_always_exits_zero(monkeypatch, capsys):
    monkeypatch.setattr(pf, 'launch_refresh', lambda *a, **k: pf.LaunchResult('failed', 'boom'))
    assert pf.main() == 0
    assert 'boom' in capsys.readouterr().out


def test_main_exits_zero_even_when_imports_fail(monkeypatch, capsys):
    def broken(*a, **k):
        raise ImportError('No module named pandas')
    monkeypatch.setattr(pf, 'launch_refresh', broken)
    assert pf.main() == 0
    assert 'pandas' in capsys.readouterr().out
