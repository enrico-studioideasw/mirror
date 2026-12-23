#!/usr/bin/env python3
"""Collaudo locale end-to-end di catalogo e risorsa disco."""

import hashlib
import json
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import mirrorctl


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def call(port, ca, token, method, params=None):
    context = ssl.create_default_context(cafile=str(ca))
    with socket.create_connection(("127.0.0.1", port), timeout=2) as raw:
        with context.wrap_socket(raw, server_hostname="127.0.0.1") as secure:
            stream = secure.makefile("rwb")
            mirrorctl.rpc(stream, 1, "auth", {"token": token})
            return mirrorctl.rpc(stream, 2, method, params)


def wait_ready(port, ca, token):
    deadline = time.time() + 5
    while time.time() < deadline:
        try:
            call(port, ca, token, "hello")
            return
        except (ConnectionError, OSError, ssl.SSLError):
            time.sleep(0.05)
    raise RuntimeError("servizio non pronto")


def main():
    base = Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory() as temporary_name:
        temporary = Path(temporary_name)
        storage_root = temporary / "allocations"
        storage_root.mkdir()
        certificate = temporary / "cert.pem"
        private_key = temporary / "key.pem"
        subprocess.run(
            [
                "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                "-days", "1", "-keyout", str(private_key), "-out",
                str(certificate), "-subj", "/CN=127.0.0.1", "-addext",
                "subjectAltName=IP:127.0.0.1",
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        resource_port = free_port()
        catalog_port = free_port()
        nbd_port = free_port()
        resource_token = "resource-" + uuid.uuid4().hex
        catalog_token = "catalog-" + uuid.uuid4().hex
        resource_config = temporary / "resource.json"
        catalog_config = temporary / "catalog.json"
        resource_config.write_text(
            json.dumps(
                {
                    "node_id": "integration-resource",
                    "resource_id": "integration/disk",
                    "storage_root": str(storage_root),
                    "offer_bytes": 4 * 1024 * 1024,
                    "reserve_fraction": 0,
                    "host": "127.0.0.1",
                    "port": resource_port,
                    "nbd_host": "127.0.0.1",
                    "nbd_public_host": "127.0.0.1",
                    "nbd_port": nbd_port,
                    "auth_token": resource_token,
                }
            ),
            encoding="utf-8",
        )
        catalog_config.write_text(
            json.dumps(
                {
                    "node_id": "integration-catalog",
                    "host": "127.0.0.1",
                    "port": catalog_port,
                    "auth_token": catalog_token,
                    "resources": [
                        {
                            "resource_id": "integration/disk",
                            "connector": {
                                "host": "127.0.0.1",
                                "port": resource_port,
                                "server_name": "127.0.0.1",
                                "ca": str(certificate),
                                "token": resource_token,
                            },
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )

        processes = []
        try:
            processes.append(
                subprocess.Popen(
                    [
                        sys.executable, str(base / "storage_service.py"),
                        "--config", str(resource_config), "--database",
                        str(temporary / "storage.sqlite"), "--certificate",
                        str(certificate), "--private-key", str(private_key),
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                )
            )
            wait_ready(resource_port, certificate, resource_token)
            processes.append(
                subprocess.Popen(
                    [
                        sys.executable, str(base / "mirrord.py"), "--config",
                        str(catalog_config), "--certificate", str(certificate),
                        "--private-key", str(private_key),
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                )
            )
            wait_ready(catalog_port, certificate, catalog_token)

            listed = call(catalog_port, certificate, catalog_token, "list")
            item = listed["resources"][0]
            assert item["resource_id"] == "integration/disk"
            assert item["connector"]["port"] == resource_port
            assert item["catalog_status"] == "online"

            quote = call(
                resource_port, certificate, resource_token, "quote",
                {"requested_bytes": 1024 * 1024},
            )
            key = "integration-retry"
            allocation = call(
                resource_port, certificate, resource_token, "alloc",
                {"quote_id": quote["quote_id"], "idempotency_key": key},
            )
            retry = call(
                resource_port, certificate, resource_token, "alloc",
                {"quote_id": quote["quote_id"], "idempotency_key": key},
            )
            assert allocation["allocation_id"] == retry["allocation_id"]

            payload = b"Covo Malvagio: primo blocco MIRROR.\n"
            input_path = temporary / "input.bin"
            output_path = temporary / "output.bin"
            input_path.write_bytes(payload)
            subprocess.run(
                ["nbdcopy", str(input_path), allocation["endpoint"]["uri"]],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            subprocess.run(
                ["nbdcopy", allocation["endpoint"]["uri"], str(output_path)],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            read_back = output_path.read_bytes()[:len(payload)]
            assert hashlib.sha256(read_back).digest() == hashlib.sha256(payload).digest()

            released = call(
                resource_port, certificate, resource_token, "release",
                {"allocation_id": allocation["allocation_id"]},
            )
            assert released["state"] == "released"
            assert not (storage_root / allocation["endpoint"]["export_name"]).exists()
            print(json.dumps({
                "catalog": "online",
                "resource_id": item["resource_id"],
                "allocated_bytes": allocation["allocated_bytes"],
                "retry": "same-allocation",
                "checksum": hashlib.sha256(payload).hexdigest(),
                "release": "file-removed",
            }, indent=2))
        finally:
            for process in reversed(processes):
                process.terminate()
            for process in reversed(processes):
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()


if __name__ == "__main__":
    main()
