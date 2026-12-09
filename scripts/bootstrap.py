"""Provision local development credentials on first start."""

import os
import secrets
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def ssl(*args: str) -> None:
    subprocess.run(
        ["openssl", *args], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE
    )


def main() -> None:
    state = ROOT / ".local"
    state.mkdir(mode=0o700, exist_ok=True)
    target = state / "certs"
    if not target.exists():
        with tempfile.TemporaryDirectory(dir=state) as temp:
            output = Path(temp) / "certs"
            output.mkdir()
            ca = str(output / "ca.crt")
            key = str(Path(temp) / "ca.key")
            ssl(
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-days",
                "365",
                "-keyout",
                key,
                "-out",
                ca,
                "-subj",
                "/CN=OpenFieldNet development CA",
                "-addext",
                "basicConstraints=critical,CA:TRUE",
            )
            for identity in [
                "broker",
                "health",
                "center",
                "sim-01",
                "sim-02",
                "sim-03",
                "station-fixed-01",
                "station-fixed-02",
                "station-mobile-01",
            ]:
                path = output / identity
                path.mkdir()
                csr = str(Path(temp) / "req")
                ssl(
                    "req",
                    "-new",
                    "-newkey",
                    "rsa:2048",
                    "-nodes",
                    "-keyout",
                    str(path / "tls.key"),
                    "-out",
                    csr,
                    "-subj",
                    f"/CN={identity}",
                )
                ext = Path(temp) / "extensions"
                ext.write_text(
                    "extendedKeyUsage=serverAuth\nsubjectAltName=DNS:broker,DNS:localhost\n"
                    if identity == "broker"
                    else "extendedKeyUsage=clientAuth\n"
                )
                ssl(
                    "x509",
                    "-req",
                    "-in",
                    csr,
                    "-CA",
                    ca,
                    "-CAkey",
                    key,
                    "-set_serial",
                    str(secrets.randbits(126) + 1),
                    "-days",
                    "90",
                    "-extfile",
                    str(ext),
                    "-out",
                    str(path / "tls.crt"),
                )
                for file in path.iterdir():
                    file.chmod(0o444)
                path.chmod(0o755)
            Path(ca).chmod(0o444)
            output.rename(target)
    env = ROOT / ".env"
    if not env.exists():
        with os.fdopen(os.open(env, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as file:
            file.write(
                f"OFN_VIEWER_TOKEN={secrets.token_urlsafe(32)}\nPOSTGRES_PASSWORD={secrets.token_hex(24)}\nOFN_DB_PASSWORD={secrets.token_hex(24)}\n"
            )

    with env.open("r+") as file:
        contents = file.read()
        if not any(line.startswith("OFN_OPERATOR_TOKEN=") for line in contents.splitlines()):
            file.write("\nOFN_OPERATOR_TOKEN=" + secrets.token_urlsafe(32) + "\n")


if __name__ == "__main__":
    main()
