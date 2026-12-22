"""The manners for the sources this tool reads itself: one request at a time, PAUSE between them, Retry-After on 429 and
5xx, a refusal (403) is not retried, robots.txt is obeyed.

www.az.government.bg offers a Diffie-Hellman key shorter than OpenSSL accepts by default. For that host alone the size
requirement is lowered (SECLEVEL=1); the certificate and the host name are still checked."""
import ssl
import time
import urllib.error
import urllib.request
import urllib.robotparser
from urllib.parse import urlsplit

from .config import AZ_ROBOTS_OVERRIDE, PAUSE, USER_AGENT

WEAK_DH_HOSTS = ('www.az.government.bg',)


class Refused(Exception):
    """The source answered 403, 404 or 410: reported, not retried."""


def tls(host):
    ctx = ssl.create_default_context()   # verifies the chain and the name
    if host in WEAK_DH_HOSTS:
        ctx.set_ciphers('DEFAULT:@SECLEVEL=1')
    return ctx


_last = [0.0]


def fetch(url, timeout=120, retries=4, delay=30):
    """GET. Returns the bytes of the answer."""
    context = tls(urlsplit(url).hostname)
    for attempt in range(retries):
        time.sleep(max(0.0, _last[0] + PAUSE - time.monotonic()))
        try:
            request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT, 'Accept': '*/*'})
            with urllib.request.urlopen(request, timeout=timeout, context=context) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (403, 404, 410):
                raise Refused(f'{e.code} {url}') from e
            if e.code != 429 and e.code < 500:
                raise
            retry = e.headers.get('Retry-After') if e.headers else None
            wait = int(retry) if retry and retry.isdigit() else delay
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            if isinstance(getattr(e, 'reason', None), ssl.SSLCertVerificationError):
                raise
            wait = delay
        finally:
            _last[0] = time.monotonic()
        if attempt < retries - 1:
            time.sleep(min(wait, 600))
            delay = min(delay * 2, 600)
    raise RuntimeError(f'{url}: няма отговор след {retries} опита')


def allowed(robots_txt, url, override=None):
    """Whether robots.txt lets us fetch `url`. The owner can decide otherwise (TRUD_AZ_ROBOTS_OVERRIDE=1)."""
    if AZ_ROBOTS_OVERRIDE if override is None else override:
        return True
    rules = urllib.robotparser.RobotFileParser()
    rules.parse(robots_txt.decode('utf-8', 'replace').splitlines())
    return rules.can_fetch(USER_AGENT, url)
