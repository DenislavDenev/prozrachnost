import datetime as dt
import email.utils
import ssl
import time
import certifi
import httpx
from .pipeline import network_wait, route_unavailable
from .config import USER_AGENT

class Failed(RuntimeError):
    pass

class _NoAlpn(ssl.SSLContext):
    """sgs.justice.bg resets the handshake when the client offers ALPN http/1.1, as httpx always does.
    Certificates and host names are checked as before; only the optional ALPN extension is left out."""

    def set_alpn_protocols(self, protocols):
        pass

def tls():
    context = _NoAlpn(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(certifi.where())
    return context

class Client:
    def __init__(self, transport=None, pause=1, sleep=time.sleep):
        self.client = httpx.Client(headers={'User-Agent': USER_AGENT}, timeout=90,
                                  transport=transport, follow_redirects=False, verify=tls())
        self.pause, self.sleep, self.last = pause, sleep, 0

    def close(self):
        self.client.close()

    @network_wait()
    def request(self, method, url, **kw):
        for attempt in range(4):
            self.sleep(max(0, self.last + self.pause - time.monotonic()))
            try:
                r = self.client.request(method, url, **kw)
            except httpx.HTTPError as e:
                if isinstance(e, httpx.ConnectError) and route_unavailable(e) and attempt < 3:
                    self.sleep((30, 120, 600)[attempt])
                    continue
                raise Failed('Грешка при четене: ' + str(e)) from e
            finally:
                self.last = time.monotonic()
            if r.status_code == 403:
                raise Failed('403: отказан достъп, не се заобикаля защитата')
            if r.status_code == 429 or r.status_code >= 500:
                if attempt == 3:
                    raise Failed('HTTP ' + str(r.status_code))
                value, delay = r.headers.get('Retry-After'), [30, 120, 600][attempt]
                if value:
                    try:
                        delay = max(0, float(value))
                    except ValueError:
                        try:
                            delay = max(0, (email.utils.parsedate_to_datetime(value) - dt.datetime.now(dt.timezone.utc)).total_seconds())
                        except (ValueError, TypeError):
                            pass
                self.sleep(delay)
                continue
            if r.status_code != 200:
                raise Failed('HTTP ' + str(r.status_code))
            return r.content

    def get(self, url):
        return self.request('GET', url)
