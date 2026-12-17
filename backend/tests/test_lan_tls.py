from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from budian_harness.lan_tls import ensure_lan_tls

pytestmark = pytest.mark.skipif(shutil.which("openssl") is None, reason="openssl is required")


def test_internal_ca_is_reused_and_server_cert_covers_lan_addresses(tmp_path):
    tls = ensure_lan_tls(
        tmp_path,
        ["192.168.1.23", "10.0.0.5", "not-an-ip", "192.168.1.23"],
    )

    assert tls.ca_cert.is_file()
    assert tls.ca_cert.parent.name == "tls"
    assert tls.ca_cert.stat().st_mode & 0o777 == 0o644
    assert (tls.ca_cert.parent / "lan-ca.key").stat().st_mode & 0o777 == 0o600
    assert tls.server_cert.is_file()
    assert tls.server_key.stat().st_mode & 0o777 == 0o600

    verified = subprocess.run(
        ["openssl", "verify", "-CAfile", str(tls.ca_cert), str(tls.server_cert)],
        check=True,
        capture_output=True,
        text=True,
    )
    assert "OK" in verified.stdout

    san = subprocess.check_output(
        ["openssl", "x509", "-in", str(tls.server_cert), "-noout", "-ext", "subjectAltName"],
        text=True,
    )
    assert "DNS:localhost" in san
    assert "IP Address:127.0.0.1" in san
    assert "IP Address:0:0:0:0:0:0:0:1" in san
    assert "IP Address:192.168.1.23" in san
    assert "IP Address:10.0.0.5" in san
    assert "not-an-ip" not in san

    ca_before = tls.ca_cert.read_bytes()
    second = ensure_lan_tls(tmp_path, ["192.168.1.23"])
    assert second.ca_cert.read_bytes() == ca_before
    assert "IP Address:10.0.0.5" not in subprocess.check_output(
        ["openssl", "x509", "-in", str(second.server_cert), "-noout", "-ext", "subjectAltName"],
        text=True,
    )
    subprocess.run(
        ["openssl", "verify", "-CAfile", str(second.ca_cert), str(second.server_cert)],
        check=True,
        capture_output=True,
    )


def test_relative_data_dir_generates_cert_under_same_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    tls = ensure_lan_tls(Path("relative-data"), ["192.168.1.23"])

    assert tls.ca_cert == (tmp_path / "relative-data/tls/lan-ca.crt").resolve()
    assert tls.server_cert == (tmp_path / "relative-data/tls/lan-server.crt").resolve()
    assert tls.ca_cert.is_absolute()
    subprocess.run(
        ["openssl", "verify", "-CAfile", str(tls.ca_cert), str(tls.server_cert)],
        check=True,
        capture_output=True,
    )
