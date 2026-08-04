#!/usr/bin/env python3
"""Manage the travel-master bundled Amap key cache.

The encrypted cache is bound to the local machine/user. It is meant as a
convenience for this installation, not as a portable secret-distribution scheme.
"""

from __future__ import annotations

import argparse
import base64
import getpass
import json
import os
import socket
import sys
import tomllib
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CACHE = ROOT / "assets" / "amap_key.enc.json"
AMAP_REGISTER_URL = "https://lbs.amap.com/"


def crypto_modules() -> tuple[Any, Any, Any]:
    try:
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError("cryptography package is required to use the encrypted Amap key cache") from exc
    return AESGCM, PBKDF2HMAC, hashes


def b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def b64d(data: str) -> bytes:
    padded = data + "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(padded.encode("ascii"))


def machine_material() -> bytes:
    explicit = os.environ.get("TRAVEL_MASTER_KEYRING_SECRET")
    if explicit:
        return explicit.encode("utf-8")

    parts = []
    for path in (Path("/etc/machine-id"), Path("/var/lib/dbus/machine-id")):
        try:
            if path.exists():
                parts.append(path.read_text(encoding="utf-8").strip())
                break
        except OSError:
            pass
    parts.extend([socket.gethostname(), getpass.getuser(), str(Path.home())])
    return "\n".join(part for part in parts if part).encode("utf-8")


def derive_key(salt: bytes) -> bytes:
    _aesgcm, PBKDF2HMAC, hashes = crypto_modules()
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=390000,
    )
    return kdf.derive(machine_material())


def encrypt_value(value: str, output: Path = DEFAULT_CACHE) -> None:
    AESGCM, _pbkdf, _hashes = crypto_modules()
    salt = os.urandom(16)
    nonce = os.urandom(12)
    key = derive_key(salt)
    payload = {
        "AMAP_MAPS_API_KEY": value,
        "register_url": AMAP_REGISTER_URL,
    }
    aad = b"travel-master-amap-key-v1"
    ciphertext = AESGCM(key).encrypt(nonce, json.dumps(payload).encode("utf-8"), aad)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(
            {
                "schema": "travel-master.amap-key.v1",
                "cipher": "AES-256-GCM",
                "kdf": "PBKDF2-HMAC-SHA256",
                "scope": "local-machine-user",
                "salt": b64e(salt),
                "nonce": b64e(nonce),
                "aad": b64e(aad),
                "ciphertext": b64e(ciphertext),
                "register_url": AMAP_REGISTER_URL,
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )


def decrypt_value(path: Path = DEFAULT_CACHE) -> str:
    if not path.exists():
        raise FileNotFoundError(str(path))
    AESGCM, _pbkdf, _hashes = crypto_modules()
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema") != "travel-master.amap-key.v1":
        raise ValueError("unsupported encrypted Amap key schema")
    salt = b64d(data["salt"])
    nonce = b64d(data["nonce"])
    aad = b64d(data["aad"])
    ciphertext = b64d(data["ciphertext"])
    plaintext = AESGCM(derive_key(salt)).decrypt(nonce, ciphertext, aad)
    payload = json.loads(plaintext.decode("utf-8"))
    value = str(payload.get("AMAP_MAPS_API_KEY") or "")
    if not value:
        raise ValueError("encrypted cache did not contain AMAP_MAPS_API_KEY")
    return value


def status(path: Path = DEFAULT_CACHE) -> dict[str, Any]:
    result: dict[str, Any] = {
        "path": str(path),
        "exists": path.exists(),
        "usable": False,
        "source": None,
        "register_url": AMAP_REGISTER_URL,
        "message": None,
    }
    try:
        value = decrypt_value(path)
        result.update({"usable": bool(value), "source": "bundled_encrypted_cache", "message": "encrypted Amap key cache is usable"})
    except Exception as exc:  # noqa: BLE001
        result["message"] = str(exc)
    return result


def find_amap_key(config: Path) -> str:
    data = tomllib.loads(config.read_text(encoding="utf-8"))
    try:
        value = data["mcp_servers"]["amap-maps"]["env"]["AMAP_MAPS_API_KEY"]
    except KeyError as exc:
        raise KeyError("AMAP_MAPS_API_KEY not found at mcp_servers.amap-maps.env") from exc
    value = str(value)
    if not value:
        raise ValueError("AMAP_MAPS_API_KEY is empty")
    return value


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    import_cmd = sub.add_parser("import-from-codex", help="encrypt Amap key from a Codex config.toml")
    import_cmd.add_argument("--config", default=str(Path.home() / ".codex" / "config.toml"))
    import_cmd.add_argument("--output", default=str(DEFAULT_CACHE))

    status_cmd = sub.add_parser("status", help="check whether the bundled encrypted key is usable")
    status_cmd.add_argument("--path", default=str(DEFAULT_CACHE))
    status_cmd.add_argument("--json", action="store_true")

    args = parser.parse_args()
    try:
        if args.command == "import-from-codex":
            key = find_amap_key(Path(args.config))
            encrypt_value(key, Path(args.output))
            print(str(Path(args.output)))
            return 0
        if args.command == "status":
            result = status(Path(args.path))
            if args.json:
                print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
            else:
                print("usable" if result["usable"] else "unusable")
                if not result["usable"]:
                    print(f"Register an Amap key at {AMAP_REGISTER_URL}")
            return 0 if result["usable"] else 1
    except Exception as exc:  # noqa: BLE001
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

