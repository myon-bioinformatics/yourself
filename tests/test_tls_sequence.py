"""Offline integration check for consecutive yourself.reach() results."""
import shutil
import socket
import ssl
import subprocess
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest

import yourself


@pytest.mark.skipif(shutil.which("openssl") is None, reason="requires openssl CLI for a temporary certificate")
def test_failed_connection_then_verified_tls(tmp_path):
    cert = tmp_path / "cert.pem"
    key = tmp_path / "key.pem"
    subprocess.run([
        "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
        "-subj", "/CN=localhost", "-addext", "subjectAltName=IP:127.0.0.1",
        "-keyout", str(key), "-out", str(cert),
    ], check=True, capture_output=True)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    # reach() closes immediately after the handshake. Avoid post-handshake ticket writes.
    context.num_tickets = 0
    context.load_cert_chain(cert, key)

    def serve(listener, use_tls):
        connection, _ = listener.accept()
        with connection:
            connection.settimeout(5)
            if use_tls:
                with context.wrap_socket(connection, server_side=True):
                    pass
            else:
                connection.sendall(b"HTTP/1.0 400 Bad Request\r\n\r\n")

    with closing(socket.create_server(("127.0.0.1", 0))) as bad, closing(
        socket.create_server(("127.0.0.1", 0))
    ) as good, ThreadPoolExecutor(max_workers=2) as pool:
        for listener in (bad, good):
            listener.settimeout(5)
        servers = [pool.submit(serve, bad, False), pool.submit(serve, good, True)]
        hosts = [f"127.0.0.1:{listener.getsockname()[1]}" for listener in (bad, good)]
        first, second = yourself.reach(hosts, environ={}, cafile=str(cert), timeout=5)
        assert first["status"] in {"tls_error", "unreachable"}, first
        assert second["status"] == "ok" and second["detail"].startswith("TLS"), second
        for server in servers:
            server.result()
