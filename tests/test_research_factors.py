import json
from datetime import date, datetime, timezone

import research_factors as rf
from core.factor_signals import Signal
from core.fundamentals_writer import create_snapshot, save_company
from core.screener_history import PARSER_VERSION, POLICY_VERSION
from tests.test_screener_history import parsed


def history_root(tmp_path):
    root = tmp_path / 'fundamentals'
    save_company(root, 'TEST.NS', [parsed()], datetime(2026, 11, 22, tzinfo=timezone.utc))
    return root, create_snapshot(root, mode='estimated', generation_id=PARSER_VERSION + ':' + POLICY_VERSION)


def signals(strategy):
    out = []
    for year in (2023, 2024, 2025):
        d = date(year, 9, 1)
        out.append(Signal(strategy, 'TEST.NS', d, d, 100.0, d, 105.0, 5.0, 'closed', 'x', 100.0))
    return out


def loaders(fail=None):
    def make(name):
        def load():
            if name == fail:
                raise RuntimeError('price files missing')
            return signals(name)
        return load
    return {name: make(name) for name in rf.STRATEGIES}


def test_writes_versioned_json_with_snapshot(tmp_path):
    root, sid = history_root(tmp_path)
    out = rf.run(tmp_path, sid, loaders=loaders(), history_root=root)
    saved = json.loads((tmp_path / rf.OUT_NAME).read_text(encoding='utf-8'))
    assert saved == json.loads(json.dumps(out))
    assert saved['version'] == 1 and saved['snapshot_id'] == sid and saved['mode'] == 'estimated'
    momentum = saved['strategies']['momentum_edge']
    assert momentum['signals']['total'] == 3 and momentum['signals']['by_year'] == {'2023': 1, '2024': 1, '2025': 1}
    assert set(momentum['checks']) == set(rf.CHECK_LABELS)


def test_one_strategy_error_does_not_stop_others(tmp_path):
    root, sid = history_root(tmp_path)
    out = rf.run(tmp_path, sid, loaders=loaders(fail='ipo_edge'), history_root=root)
    assert 'price files missing' in out['strategies']['ipo_edge']['error']
    assert out['strategies']['monthly_rotation']['signals']['total'] == 3


def test_missing_snapshot_exits_1(tmp_path, capsys):
    assert rf.main(['--root', str(tmp_path), '--history-root', str(tmp_path / 'none')]) == 1
    assert 'snapshot' in capsys.readouterr().out.lower()


def test_output_has_limits_and_luck_note(tmp_path):
    root, sid = history_root(tmp_path)
    out = rf.run(tmp_path, sid, loaders=loaders(), history_root=root)
    assert out['limits'] and 'luck' in out['luck_note'].lower()
    assert 'Price to book' in out['not_available']
    assert out['pead'].startswith('Checked separately')
