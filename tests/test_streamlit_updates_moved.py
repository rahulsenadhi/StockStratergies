"""Streamlit no longer starts updates: the Next.js app (web/) does, so two apps never
write the same files at once. Streamlit shows a note pointing there instead."""
from contextlib import contextmanager

import pytest

from tests.test_modern_table import md  # master_dashboard loaded with a fake streamlit


class Recorder:
    """Stands in for streamlit: records button/caption calls, everything else is a no-op."""

    def __init__(self):
        self.buttons, self.captions = [], []
        self.session_state = {}

    def button(self, label, *a, **k):
        self.buttons.append(label)
        return False

    def caption(self, text, *a, **k):
        self.captions.append(text)

    @contextmanager
    def _ctx(self, *a, **k):
        yield self

    container = popover = expander = status = _ctx

    def columns(self, spec, *a, **k):
        n = spec if isinstance(spec, int) else len(spec)
        return [self] * n

    def __getattr__(self, name):
        return lambda *a, **k: None


@pytest.fixture
def rec(monkeypatch):
    r = Recorder()
    monkeypatch.setitem(md._render_sidebar_refresh.__globals__, 'st', r)
    monkeypatch.setitem(md.render_staleness_banner.__globals__, 'st', r)
    return r


def test_note_text():
    from core.workflow_ui import UPDATES_MOVED_NOTE
    assert UPDATES_MOVED_NOTE == ('Updates now run from the new app: http://localhost:3000 '
                                  '(Update all data in its sidebar).')


def test_sidebar_has_no_update_buttons(rec):
    from core.workflow_ui import UPDATES_MOVED_NOTE
    md._render_sidebar_refresh()
    assert rec.buttons == []
    assert UPDATES_MOVED_NOTE in rec.captions


def test_staleness_banner_has_no_update_button(rec, monkeypatch):
    monkeypatch.setitem(md.render_staleness_banner.__globals__, 'dataset_staleness',
                        lambda folder: {'days_behind': 3, 'latest_date': '2026-11-03'})
    from core.workflow_ui import UPDATES_MOVED_NOTE
    md.render_staleness_banner('nse_bse', 'data/nse_bse')
    assert rec.buttons == []
    assert UPDATES_MOVED_NOTE in rec.captions


def test_step_lists_still_defined_for_the_web_app():
    assert set(md._PIPELINES) == {'Monthly', 'IPO', 'Momentum', 'PEAD'}
    assert all('precompute_ui_home.py' in v for v in md._PRECOMPUTE_FOR.values())
    assert all('precompute_ui_monthly.py' in v
               and v.index('precompute_ui_monthly.py') > v.index('precompute_ui_home.py')
               for k, v in md._PRECOMPUTE_FOR.items() if k != 'PEAD')
    assert 'precompute_ui_monthly.py' not in md._PRECOMPUTE_FOR['PEAD']
    assert 'precompute_ui_momentum.py' in md._PRECOMPUTE_FOR['Momentum']
    assert 'precompute_ui_momentum.py' in md._PRECOMPUTE_FOR['IPO']
    # the last three steps are the company-history launcher, holdings check and Today's plan
    assert md._PRECOMPUTE_FOR['Momentum'][-4] == 'precompute_ui_momentum_charts.py'
    assert md._PRECOMPUTE_FOR['Momentum'][-5] == 'precompute_ui_ipo.py'
    others = md._PRECOMPUTE_FOR['IPO'] + md._PRECOMPUTE_FOR['Monthly'] + md._PRECOMPUTE_FOR['PEAD']
    assert 'precompute_ui_momentum_charts.py' not in others
    assert md._PRECOMPUTE_FOR['IPO'][-4] == 'precompute_ui_ipo.py'
    assert 'precompute_ui_ipo.py' not in md._PRECOMPUTE_FOR['Monthly'] + md._PRECOMPUTE_FOR['PEAD']
    assert 'precompute_ui_momentum.py' not in md._PRECOMPUTE_FOR['Monthly'] + md._PRECOMPUTE_FOR['PEAD']


def test_portfolio_monitor_is_last_step_of_every_update_path():
    from pathlib import Path
    # the holdings check runs last, followed only by Today's plan, which reads its results
    assert all(v[-2:] == ['portfolio_monitor.py', 'precompute_ui_plan.py'] for v in md._PRECOMPUTE_FOR.values())
    root = Path(md.__file__).resolve().parent
    run_all = (root / 'run_all.py').read_text(encoding='utf-8')
    assert run_all.index("'portfolio_monitor.py'") > run_all.index("'precompute_ui_home.py'")
    bat = (root / 'refresh_data.bat').read_text(encoding='utf-8')
    assert bat.rindex('portfolio_monitor.py') > bat.rindex('precompute_ui_home.py')
    assert '[12/12]' in bat and '/11]' not in bat
    steps = (root / 'web' / 'lib' / 'desk' / 'update-steps.ts').read_text(encoding='utf-8')
    assert steps.count('["portfolio_monitor.py"]') == 4


def test_company_history_launcher_runs_once_just_before_the_holdings_check():
    from pathlib import Path
    for steps in md._PRECOMPUTE_FOR.values():
        assert steps.count('precompute_fundamentals.py') == 1
        assert steps[-3:] == ['precompute_fundamentals.py', 'portfolio_monitor.py', 'precompute_ui_plan.py']
    root = Path(md.__file__).resolve().parent
    bat = (root / 'refresh_data.bat').read_text(encoding='utf-8')
    assert bat.count('precompute_fundamentals.py') == 1
    assert bat.index('precompute_fundamentals.py') < bat.rindex('portfolio_monitor.py')
    ts = (root / 'web' / 'lib' / 'desk' / 'update-steps.ts').read_text(encoding='utf-8')
    lines = [line.strip() for line in ts.splitlines()]
    launches = [i for i, line in enumerate(lines) if line == '["precompute_fundamentals.py"],']
    assert len(launches) == 4
    assert all(lines[i + 1] == '["portfolio_monitor.py"],' for i in launches)


def test_stock_check_runs_last_in_the_scheduled_refresh_with_the_project_python():
    from pathlib import Path
    root = Path(md.__file__).resolve().parent
    bat = (root / 'refresh_data.bat').read_text(encoding='utf-8')
    line = next(l for l in bat.splitlines() if 'precompute_stock_check.py' in l and not l.startswith(('echo', 'REM')))
    assert '.venv\Scripts\python.exe' in line          # needs lxml, which the system Python lacks
    assert bat.index('precompute_stock_check.py') > bat.rindex('precompute_ui_plan.py')
    for steps in md._PRECOMPUTE_FOR.values():           # too slow (minutes) for the interactive update buttons
        assert 'precompute_stock_check.py' not in steps


def test_nse_files_fill_gaps_right_after_the_yahoo_download():
    from pathlib import Path
    steps = md._PIPELINES['Momentum']
    i = steps.index(['nse_bse_downloader.py'])
    assert steps[i + 1] == ['nse_bhavcopy_fill.py'] and steps[i + 2] == ['convert_to_parquet.py', '--sync', 'nse_bse']
    root = Path(md.__file__).resolve().parent
    bat = (root / 'refresh_data.bat').read_text(encoding='utf-8')
    assert bat.index('nse_bse_downloader.py') < bat.index('nse_bhavcopy_fill.py') < bat.index('convert_to_parquet.py --sync nse_bse')
    ts = (root / 'web' / 'lib' / 'desk' / 'update-steps.ts').read_text(encoding='utf-8')
    assert '["nse_bse_downloader.py"],\n    ["nse_bhavcopy_fill.py"],' in ts.replace('\r\n', '\n')
