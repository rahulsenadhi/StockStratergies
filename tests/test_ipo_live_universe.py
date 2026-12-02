"""IPO live screener scans every saved IPO price file, not only the 15 names hard-coded in 2024."""
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

import master_dashboard as md


def _ipo_csv(path, days, last_close):
    idx = pd.bdate_range(end=datetime.now().date() - timedelta(days=1), periods=days)
    close = np.full(days, 100.0)
    close[-1] = last_close
    vol = np.full(days, 1e6)
    vol[-1] = 5e6
    pd.DataFrame({"Open": close, "High": close, "Low": close * 0.98, "Close": close, "Volume": vol},
                 index=idx).to_csv(path, index_label="Date")


def test_every_recent_ipo_file_is_screened_with_names_from_the_summary(tmp_path, monkeypatch):
    folder = tmp_path / "ipo_data"
    folder.mkdir()
    _ipo_csv(folder / "NEWCO.NS.csv", 80, 120.0)          # broke out above its base on high volume
    _ipo_csv(folder / "QUIET.NS.csv", 80, 100.0)
    _ipo_csv(folder / "NIFTYBEES.NS.csv", 80, 100.0)      # benchmark, not an IPO
    pd.DataFrame({"Ticker": ["NEWCO.NS"], "Company": ["New Company Ltd"]}).to_csv(folder / "ipo_summary.csv", index=False)
    pe_calls = []
    monkeypatch.setattr(md, "BASE_DIR", str(tmp_path))
    monkeypatch.setattr(md, "_get_pe", lambda t: pe_calls.append(t) or 15.0)
    monkeypatch.setattr(md, "_load_promoter_quality", lambda: {})
    out = md._compute_ipo_signals()
    assert set(out["Ticker"]) == {"NEWCO", "QUIET"}
    row = out.set_index("Ticker").loc["NEWCO"]
    assert row["Company"] == "New Company Ltd" and row["Signal"] == "Live Breakout"
    assert out.set_index("Ticker").loc["QUIET", "Company"] == "QUIET"
    assert "NEWCO.NS" in pe_calls                           # PE looked up only for buy / watch rows


def test_ipos_older_than_a_year_are_left_out(tmp_path, monkeypatch):
    folder = tmp_path / "ipo_data"
    folder.mkdir()
    _ipo_csv(folder / "OLDCO.NS.csv", 400, 120.0)
    monkeypatch.setattr(md, "BASE_DIR", str(tmp_path))
    monkeypatch.setattr(md, "_get_pe", lambda t: None)
    monkeypatch.setattr(md, "_load_promoter_quality", lambda: {})
    assert md._compute_ipo_signals().empty
