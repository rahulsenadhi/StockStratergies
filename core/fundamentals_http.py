"""One worker, bounded requests and polite public-company access."""
from __future__ import annotations

import math
import os
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import requests

ORIGIN = 'https://www.screener.in'


class Clock:
    monotonic = staticmethod(time.monotonic)
    now = staticmethod(lambda: datetime.now(timezone.utc))


class ProviderBlocked(RuntimeError):
    MIN_SECONDS, MAX_SECONDS = 86400, 7 * 86400

    def __init__(self, status, retry_after=86400):
        super().__init__(f'Provider blocked requests (HTTP {status})')
        if math.isnan(retry_after):
            retry_after = self.MIN_SECONDS
        # At least a day; at most a week, so a huge or infinite Retry-After still saves a cooldown.
        self.retry_after = min(self.MAX_SECONDS, max(self.MIN_SECONDS, retry_after))


class MissingPage(RuntimeError):
    pass


class BudgetExpired(RuntimeError):
    pass


class WorkerLock:
    def __init__(self, root: Path):
        self.path = Path(root) / 'worker.lock'
        self.handle = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = self.path.open('a+b')
        self.handle.seek(0, 2)
        if self.handle.tell() == 0:
            self.handle.write(b'0')
            self.handle.flush()
        self.handle.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            self.handle.close()
            self.handle = None
            raise BlockingIOError('A company-history worker is already running') from exc
        return self

    def __exit__(self, *args):
        if self.handle:
            self.handle.seek(0)
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
            self.handle.close()


class PoliteClient:
    def __init__(self, session, clock, sleep, *, deadline=None, stopped=lambda: False,
                 last_request=None, on_request=lambda at: None):
        self.session, self.clock, self.sleep = session, clock, sleep
        self.deadline, self.stopped, self.on_request = deadline, stopped, on_request
        self.last = None
        if last_request:
            elapsed = (clock.now() - datetime.fromisoformat(last_request)).total_seconds()
            self.last = clock.monotonic() - max(0, elapsed)
        self.robots = None

    def _budget(self, extra=0):
        if self.stopped():
            raise BudgetExpired('Stop requested')
        if self.deadline is not None and self.clock.monotonic() + extra >= self.deadline:
            raise BudgetExpired('Batch time limit reached')

    def _request(self, url):
        for attempt in range(3):
            self._budget()
            delay = max(0, 3 - (self.clock.monotonic() - self.last)) if self.last is not None else 0
            self._budget(delay)
            self.sleep(delay)
            self._budget()
            self.last = self.clock.monotonic()
            self.on_request(self.clock.now().isoformat())
            response = None
            try:
                if hasattr(self.session, 'cookies'):
                    self.session.cookies.clear()
                response = self.session.get(url, timeout=(10, 30), allow_redirects=False, stream=True)
                status = response.status_code
                if status in (403, 429):
                    retry = response.headers.get('Retry-After', '')
                    try:
                        seconds = float(retry)
                    except ValueError:
                        try:
                            seconds = (parsedate_to_datetime(retry) - self.clock.now()).total_seconds()
                        except (TypeError, ValueError):
                            seconds = 86400
                    raise ProviderBlocked(status, seconds)
                if status >= 500:
                    raise requests.HTTPError(f'HTTP {status}')
                if status == 404:
                    raise MissingPage(url)
                if status not in (200, 301, 302, 303, 307, 308):
                    raise ValueError(f'HTTP {status} at company source')
                content, length = [], 0
                if status == 200:
                    for chunk in response.iter_content(chunk_size=65536):
                        self._budget()
                        length += len(chunk)
                        if length > 10 * 1024 * 1024:
                            raise ValueError('Company page exceeds 10 MB')
                        content.append(chunk)
                return status, b''.join(content).decode('utf-8', errors='strict'), response.headers
            except (requests.ConnectionError, requests.Timeout, requests.HTTPError):
                if attempt == 2:
                    raise
                delay = 6 * (attempt + 1)
                self._budget(delay)
                self.sleep(delay)
            finally:
                if response is not None:
                    response.close()

    def check_robots(self):
        status, body, _ = self._request(ORIGIN + '/robots.txt')
        if status != 200 or 'user-agent:' not in body.lower():
            raise ValueError('Could not verify robots rules')
        self.robots = RobotFileParser()
        self.robots.parse(body.splitlines())

    def fetch(self, url):
        for _ in range(4):
            parsed = urlparse(url)
            if parsed.scheme != 'https' or parsed.netloc != 'www.screener.in' or not parsed.path.startswith('/company/') or parsed.query or '/source/' in parsed.path:
                raise ValueError('Unsafe company redirect or URL')
            # Only /company/CODE/ and /company/CODE/consolidated/ are in scope.
            parts = parsed.path.strip('/').split('/')
            if len(parts) not in (2, 3) or (len(parts) == 3 and parts[2] != 'consolidated'):
                raise ValueError('Out-of-scope company redirect')
            if self.robots is None or not self.robots.can_fetch('*', url):
                raise ValueError('Company URL disallowed by robots')
            status, body, headers = self._request(url)
            if status == 200:
                return body, url
            location = headers.get('Location')
            if not location:
                raise ValueError('Redirect without location')
            url = urljoin(url, location)
        raise ValueError('Too many company redirects')
