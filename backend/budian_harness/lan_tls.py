"""Internal-CA TLS material for LAN sharing.

The CA is generated once per data directory and reused.  The server certificate
is regenerated on each start so that a changed LAN address or an approaching
expiry is picked up without asking clients to trust a new CA.
"""

from __future__ import annotations

import ipaddress
import os
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


class TlsSetupError(RuntimeError):
    """A user-visible certificate setup failure."""


@dataclass(frozen=True)
class LanTlsFiles:
    ca_cert: Path
    server_cert: Path
    server_key: Path


def _openssl(args: list[str], *, cwd: Path) -> None:
    try:
        subprocess.run(
            ["openssl", *args],
            cwd=str(cwd),
            check=True,
            capture_output=True,
            text=True,
            timeout=60,
        )
    except FileNotFoundError as exc:
        raise TlsSetupError("未找到 openssl，无法生成 HTTPS 证书；请先安装 openssl。") from exc
    except subprocess.TimeoutExpired as exc:
        raise TlsSetupError("生成 HTTPS 证书超时，请重试。") from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or "").strip().splitlines()
        tail = detail[-1] if detail else "未知错误"
        raise TlsSetupError(f"生成 HTTPS 证书失败：{tail}") from exc


def _write_private(path: Path, mode: int) -> None:
    os.chmod(path, mode)


def _san_list(lan_ips: Iterable[str]) -> str:
    entries: list[str] = ["DNS:localhost", "IP:127.0.0.1", "IP:::1"]
    seen = {"127.0.0.1", "::1"}
    for raw in lan_ips:
        try:
            address = ipaddress.ip_address(str(raw).strip())
        except ValueError:
            continue
        normalized = str(address)
        if normalized in seen:
            continue
        seen.add(normalized)
        entries.append(f"IP:{normalized}")
    return ",".join(entries)


def ensure_lan_tls(data_dir: Path, lan_ips: Iterable[str] = ()) -> LanTlsFiles:
    """Ensure an internal CA and a server certificate exist under ``data_dir/tls``.

    The CA files are created only when missing.  The server certificate is
    replaced on every call; it is signed by the existing CA, so already trusted
    clients do not need to install anything again.
    """

    data_dir = Path(data_dir).expanduser().resolve()
    tls_dir = data_dir / "tls"
    tls_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    _write_private(tls_dir, 0o700)

    ca_cert = tls_dir / "lan-ca.crt"
    ca_key = tls_dir / "lan-ca.key"
    server_cert = tls_dir / "lan-server.crt"
    server_key = tls_dir / "lan-server.key"

    with tempfile.TemporaryDirectory(prefix=".tls-", dir=str(tls_dir)) as tmp_name:
        tmp = Path(tmp_name)

        if not (ca_cert.exists() and ca_key.exists()):
            _openssl(
                [
                    "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-sha256",
                    "-days", "3650",
                    "-keyout", "ca.key", "-out", "ca.crt",
                    "-subj", "/CN=Budian Harness LAN CA/O=Budian Harness",
                    "-addext", "basicConstraints=critical,CA:TRUE",
                    "-addext", "keyUsage=critical,keyCertSign,cRLSign",
                    "-addext", "subjectKeyIdentifier=hash",
                ],
                cwd=tmp,
            )
            _write_private(tmp / "ca.key", 0o600)
            os.replace(tmp / "ca.key", ca_key)
            os.replace(tmp / "ca.crt", ca_cert)
            _write_private(ca_cert, 0o644)

        _openssl(
            [
                "req", "-newkey", "rsa:2048", "-nodes", "-sha256",
                "-keyout", "server.key", "-out", "server.csr",
                "-subj", "/CN=Budian Harness LAN",
            ],
            cwd=tmp,
        )
        (tmp / "server.ext").write_text(
            "basicConstraints=CA:FALSE\n"
            "keyUsage=critical,digitalSignature,keyEncipherment\n"
            "extendedKeyUsage=serverAuth\n"
            f"subjectAltName={_san_list(lan_ips)}\n",
            encoding="utf-8",
        )
        _openssl(
            [
                "x509", "-req", "-in", "server.csr",
                "-CA", str(ca_cert), "-CAkey", str(ca_key), "-CAcreateserial",
                "-out", "server.crt", "-days", "397", "-sha256",
                "-extfile", "server.ext",
            ],
            cwd=tmp,
        )
        _write_private(tmp / "server.key", 0o600)
        os.replace(tmp / "server.key", server_key)
        os.replace(tmp / "server.crt", server_cert)
        _write_private(server_cert, 0o644)

    return LanTlsFiles(ca_cert=ca_cert, server_cert=server_cert, server_key=server_key)
