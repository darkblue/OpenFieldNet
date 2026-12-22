"""TLS verification against private loopback test certificates."""

import socket
import ssl
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from ofn_edge.bench_inventory import cert_inventory
from ofn_transport.mqtt import client_context


def openssl(*flags):
    subprocess.run(["openssl", *map(str, flags)], check=True, capture_output=True, timeout=10)


def ca(root: Path):
    root.mkdir()
    openssl(
        "req",
        "-x509",
        "-newkey",
        "rsa:2048",
        "-nodes",
        "-days",
        "1",
        "-subj",
        "/CN=isolated-qa",
        "-addext",
        "basicConstraints=critical,CA:TRUE",
        "-keyout",
        root / "ca.key",
        "-out",
        root / "ca.crt",
    )


def issue(root: Path, name: str, *, serial: int, server=False):
    path = root / name
    path.mkdir()
    openssl(
        "req",
        "-newkey",
        "rsa:2048",
        "-nodes",
        "-subj",
        f"/CN={name}",
        "-keyout",
        path / "tls.key",
        "-out",
        path / "request",
    )
    ext = path / "extensions"
    ext.write_text(
        "extendedKeyUsage=serverAuth\nsubjectAltName=DNS:localhost\n"
        if server
        else "extendedKeyUsage=clientAuth\n"
    )
    openssl(
        "x509",
        "-req",
        "-in",
        path / "request",
        "-CA",
        root / "ca.crt",
        "-CAkey",
        root / "ca.key",
        "-set_serial",
        serial,
        "-out",
        path / "tls.crt",
        "-days",
        "1",
        "-extfile",
        ext,
    )
    (path / "tls.key").chmod(0o600)
    return path


def signing_config(certs: Path, work: Path):
    index, number, serial, conf = (
        work / name for name in ("index", "crlnumber", "serial", "ca.cnf")
    )
    index.touch()
    number.write_text("1000\n")
    serial.write_text("1000\n")
    conf.write_text(
        "[ca]\ndefault_ca=fixture\n[fixture]\n"
        f"database={index}\ncertificate={certs / 'ca.crt'}\nprivate_key={certs / 'ca.key'}\n"
        f"crlnumber={number}\nserial={serial}\nnew_certs_dir={work}\n"
        "default_md=sha256\ndefault_crl_days=1\npolicy=match\n[match]\ncommonName=supplied\n"
    )
    return conf


@pytest.fixture(scope="module")
def certs(tmp_path_factory):
    home = tmp_path_factory.mktemp("ofn-loopback-tls")
    trusted, unknown = home / "private", home / "untrusted"
    ca(trusted)
    ca(unknown)
    issue(trusted, "localhost", serial=10, server=True)
    issue(trusted, "qa-edge", serial=20)
    issue(trusted, "qa-new", serial=21)
    expired = issue(trusted, "qa-expired", serial=22)
    issuer = signing_config(trusted, home)
    openssl(
        "ca",
        "-config",
        issuer,
        "-in",
        expired / "request",
        "-out",
        expired / "tls.crt",
        "-startdate",
        "200101000000Z",
        "-enddate",
        "200102000000Z",
        "-batch",
    )
    untrusted = issue(unknown, "qa-external", serial=30)
    (trusted / "qa-external").symlink_to(untrusted, target_is_directory=True)
    return trusted


def exchange(server, client, name="localhost"):
    with socket.create_server(("127.0.0.1", 0)) as listener, ThreadPoolExecutor(1) as pool:
        listener.settimeout(3)

        def peer():
            stream, _ = listener.accept()
            try:
                with stream, server.wrap_socket(stream, server_side=True) as tls:
                    tls.sendall(b"identity verified")
            except (ssl.SSLError, OSError):
                return False
            return True

        future = pool.submit(peer)
        try:
            with (
                socket.create_connection(listener.getsockname(), timeout=3) as stream,
                client.wrap_socket(stream, server_hostname=name) as tls,
            ):
                version = tls.version() if tls.recv(64) == b"identity verified" else None
        except (ssl.SSLError, OSError):
            version = None
        return version if future.result(timeout=4) else None


def server_context(certs, ca_file):
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.minimum_version = ssl.TLSVersion.TLSv1_2
    server.load_cert_chain(certs / "localhost/tls.crt", certs / "localhost/tls.key")
    server.load_verify_locations(cafile=str(ca_file))
    server.verify_mode = ssl.CERT_REQUIRED
    return server


def test_mtls_rejects_invalid_identity_expiry_hostname_and_legacy_tls(certs):
    server = server_context(certs, certs / "ca.crt")
    legal = client_context(certs, "qa-edge")
    assert exchange(server, legal) in ("TLSv1.2", "TLSv1.3")
    assert exchange(server, legal, "unexpected.invalid") is None
    assert exchange(server, client_context(certs, "qa-external")) is None
    assert exchange(server, client_context(certs, "qa-expired")) is None
    no_identity = ssl.create_default_context(cafile=str(certs / "ca.crt"))
    assert exchange(server, no_identity) is None
    with pytest.warns(DeprecationWarning):
        legal.minimum_version = legal.maximum_version = ssl.TLSVersion.TLSv1_1
    assert exchange(server, legal) is None
    report = cert_inventory(certs, "qa-edge")
    assert report["status"] == "PASS" and report["handshake"] == "UNKNOWN"
    assert cert_inventory(certs, "qa-expired")["chain"] == "EXPIRED"


def test_revocation_and_replacement_on_new_connections(certs, tmp_path):
    conf = signing_config(certs, tmp_path)
    openssl("ca", "-config", conf, "-revoke", certs / "qa-edge/tls.crt", "-batch")
    openssl("ca", "-config", conf, "-gencrl", "-out", tmp_path / "revoked.crl", "-batch")
    bundle = tmp_path / "validated.pem"
    bundle.write_bytes((certs / "ca.crt").read_bytes() + (tmp_path / "revoked.crl").read_bytes())
    server = server_context(certs, bundle)
    server.verify_flags |= ssl.VERIFY_CRL_CHECK_LEAF
    assert exchange(server, client_context(certs, "qa-edge")) is None
    assert exchange(server, client_context(certs, "qa-new")) in ("TLSv1.2", "TLSv1.3")
