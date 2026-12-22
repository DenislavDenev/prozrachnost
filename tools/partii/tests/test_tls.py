import ssl

from ingest.http import tls


def test_tls_checks_certificates_and_offers_no_alpn():
    context = tls()
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
    # httpx sets the protocols on the context it is given; this one must ignore that
    context.set_alpn_protocols(["http/1.1"])
    out = ssl.MemoryBIO()
    conn = context.wrap_bio(ssl.MemoryBIO(), out, server_hostname="sgs.justice.bg")
    try:
        conn.do_handshake()
    except ssl.SSLWantReadError:
        pass
    hello = out.read()
    assert b"sgs.justice.bg" in hello and b"http/1.1" not in hello
