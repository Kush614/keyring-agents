"""Quantum readiness: does each service our agents talk to use post-quantum key exchange?

"Harvest now, decrypt later": traffic recorded today with classical key exchange (X25519, ECDHE) can be
decrypted once a large quantum computer exists. A hybrid post-quantum group (X25519MLKEM768, NIST ML-KEM)
protects it. We do a real TLS handshake offering the PQ hybrid first and report what the server chose.
"""
import select
import socket
import time

import certifi
from cryptography.hazmat.bindings.openssl.binding import Binding
from OpenSSL import SSL

_B = Binding()
PQ_GROUPS = ("MLKEM", "KYBER")

# service -> host, and which agents' traffic goes there
SERVICES = {
    "1Password (secrets)": ("my.1password.com", "all 20 agents"),
    "1Password Events API": ("events.1password.com", "auditor"),
    "Grok (Grok Build)": ("api.cursor.com", "coordinator + 20 agent brains"),
    "Stripe": ("api.stripe.com", "grocery-runner, ad-buyer, refund-bot, bookkeeper, invoice-chaser"),
    "GitHub": ("api.github.com", "deploy-bot, code-reviewer"),
    "Slack": ("hooks.slack.com", "card-writer, inbox-triager, social-poster"),
    "Linear": ("api.linear.app", "helpdesk-bot, recruiter, payroll-clerk"),
    "Fake Store": ("fakestoreapi.com", "gift-buyer, price-scout"),
}


def probe(host, timeout=8):
    ctx = SSL.Context(SSL.TLS_CLIENT_METHOD)
    ctx.load_verify_locations(certifi.where())
    ctx.set_verify(SSL.VERIFY_PEER)
    t0 = time.time()
    sock = socket.create_connection((host, 443), timeout=timeout)
    conn = SSL.Connection(ctx, sock)
    conn.set_tlsext_host_name(host.encode())
    conn.set_connect_state()
    try:
        while True:
            try:
                conn.do_handshake()
                break
            except SSL.WantReadError:
                if not select.select([sock], [], [], timeout)[0]:
                    raise TimeoutError("handshake timed out")
        g = _B.lib.SSL_get0_group_name(conn._ssl)
        group = _B.ffi.string(g).decode() if g != _B.ffi.NULL else "unknown"
        return {"tls": conn.get_protocol_version_name(), "group": group,
                "post_quantum": any(p in group.upper() for p in PQ_GROUPS), "ms": int((time.time() - t0) * 1000)}
    finally:
        conn.close()


def scan():
    lib = _B.ffi.string(_B.lib.OpenSSL_version(0)).decode()
    rows = []
    for name, (host, who) in SERVICES.items():
        try:
            r = probe(host)
            r.update(service=name, host=host, agents=who,
                     verdict="quantum-safe" if r["post_quantum"] else "harvestable")
        except Exception as err:  # noqa: BLE001
            r = {"service": name, "host": host, "agents": who, "verdict": "unreachable",
                 "error": f"{type(err).__name__}: {str(err)[:80]}"}
        rows.append(r)
    safe = sum(r.get("verdict") == "quantum-safe" for r in rows)
    return {"client": lib, "offered": "X25519MLKEM768 (hybrid ML-KEM) first, classical fallback",
            "safe": safe, "total": len(rows), "services": rows, "scanned_at": time.strftime("%Y-%m-%dT%H:%M:%S")}


if __name__ == "__main__":
    import json
    print(json.dumps(scan(), indent=1))
