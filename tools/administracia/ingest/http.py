"""One connection's manners for the three sources: one request at a time, PAUSE between them, Retry-After on 429 and 5xx.
A refusal (403) is final, 404 and 410 say the thing is not there. A timeout is an error of the request, never a 404.
Certificates are always checked."""
import time
import urllib.error
import urllib.request

from .config import PAUSE, TIMEOUT, USER_AGENT


class Missing(Exception):
    """404 or 410: the source says there is nothing at this address."""


class Refused(Exception):
    """403: the source does not want us. Not retried, never worked around."""


class Unreachable(Exception):
    """No answer after the retries: a timeout, a broken connection, 429 or 5xx."""


_last = [0.0]


def fetch(url, timeout=TIMEOUT, retries=3, delay=30):
    """GET; returns the bytes of the answer."""
    headers = {'User-Agent': USER_AGENT, 'Accept': '*/*'}
    for attempt in range(retries):
        time.sleep(max(0.0, _last[0] + PAUSE - time.monotonic()))
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (404, 410):
                raise Missing(f'{e.code} {url}') from e
            if e.code == 403:
                raise Refused(f'403 {url}') from e
            if e.code != 429 and e.code < 500:
                raise Unreachable(f'{e.code} {url}') from e
            retry = e.headers.get('Retry-After') if e.headers else None
            wait = int(retry) if retry and retry.isdigit() else delay
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            wait = delay
        finally:
            _last[0] = time.monotonic()
        if attempt < retries - 1:
            time.sleep(min(wait, 600))
            delay = min(delay * 2, 600)
    raise Unreachable(f'{url}: няма отговор след {retries} опита')
