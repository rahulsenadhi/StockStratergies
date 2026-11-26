"""Collect public company reports; --status and --reparse never contact the network."""
from __future__ import annotations

import argparse
import json
import time
from dataclasses import asdict
from pathlib import Path

import requests

from core.fundamentals_download import DownloadConfig, run_download, universe_manifest
from core.fundamentals_http import Clock
from core.fundamentals_reparse import reparse_archived
from core.fundamentals_store import DEFAULT_ROOT, read_state
from core.fundamentals_writer import write_state


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--data-dir', type=Path, default=DEFAULT_ROOT)
    p.add_argument('--symbols', nargs='+')
    p.add_argument('--full', action='store_true')
    p.add_argument('--automatic', action='store_true')
    p.add_argument('--limit', type=int, default=300)
    p.add_argument('--max-seconds', type=int, default=1200)
    p.add_argument('--status', action='store_true')
    p.add_argument('--stop', action='store_true')
    p.add_argument('--resume', action='store_true')
    p.add_argument('--resume-blocked', action='store_true')
    p.add_argument('--force', action='store_true')
    p.add_argument('--reparse', action='store_true',
                   help='re-read saved pages with the current parser into a new extraction generation (offline)')
    args = p.parse_args(argv)
    if args.status:
        print(json.dumps({k: read_state(k, None, root=args.data_dir) for k in ('run_summary', 'pilot_validated', 'blocked_until', 'automatic_day')}, indent=2))
        return 0
    if args.reparse:
        report = reparse_archived(args.data_dir, Clock().now())
        print(json.dumps(report, indent=2))
        return 1 if report['failed'] or report['stopped_reason'] else 0
    if args.stop:
        args.data_dir.mkdir(parents=True, exist_ok=True)
        (args.data_dir / 'stop.request').touch()
        print('Stop requested; worker will finish its current request safely.')
        return 0
    if args.limit <= 0 or args.max_seconds <= 0:
        p.error('Batch limits must be positive')
    if args.resume:
        (args.data_dir / 'stop.request').unlink(missing_ok=True)
    if args.resume_blocked:
        write_state('blocked_until', None, root=args.data_dir)
    targets, membership = universe_manifest(Path(__file__).resolve().parent, args.data_dir)
    if args.symbols:
        if len(args.symbols) > 20:
            p.error('A pilot accepts at most 20 symbols')
        wanted = set(args.symbols)
        targets = [t for t in targets if wanted.intersection(t.aliases)]
        unknown = wanted - {s for t in targets for s in t.aliases}
        if unknown:
            p.error('Unknown symbols: ' + ', '.join(sorted(unknown)))
    session = requests.Session()
    session.headers['User-Agent'] = 'Mozilla/5.0 (compatible; CompanyHistory/1.0)'
    cfg = DownloadConfig(args.data_dir, targets, None if args.full else args.limit,
                         None if args.full else args.max_seconds, bool(args.symbols), args.automatic, args.force, membership)
    with session:
        result = run_download(cfg, session=session, clock=Clock(), sleep=time.sleep)
    print(json.dumps(asdict(result), indent=2))
    return 1 if result.failed or result.stopped_reason else 0


if __name__ == '__main__':
    raise SystemExit(main())
