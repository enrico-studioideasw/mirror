#!/usr/bin/env python3
"""Collaudo del nodo completo con catalogo, RAM, disco e vCPU."""

import hashlib
import json
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

from integration_test import call, free_port, wait_ready


def main():
    base = Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory() as temporary_name:
        temporary = Path(temporary_name)
        temporary.chmod(0o755)
        ram_root = Path("/dev/shm") / ("mirror-test-" + uuid.uuid4().hex)
        disk_root = temporary / "disk"
        ram_root.mkdir()
        disk_root.mkdir()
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
        catalog_port = free_port()
        resources = []
        for kind, root in (("disk", disk_root), ("ram", ram_root)):
            resources.append(
                {
                    "enabled": True,
                    "kind": kind,
                    "resource_id": "integration/" + kind,
                    "storage_root": str(root),
                    "export_percent": 1,
                    "control_port": free_port(),
                    "nbd_port": free_port(),
                    "auth_token": kind + "-" + uuid.uuid4().hex,
                }
            )
        catalog_token = "catalog-" + uuid.uuid4().hex
        compute = {
            "enabled": True,
            "resource_id": "integration/vcpu",
            "slots": 1,
            "control_port": free_port(),
            "auth_token": "vcpu-" + uuid.uuid4().hex,
            "chroot_root": "/",
            "job_root": str(temporary / "jobs"),
            "python": "/usr/bin/python3",
            "uid": 65534,
            "gid": 65534,
            "max_seconds": 5,
        }
        config_path = temporary / "node.json"
        config_path.write_text(
            json.dumps(
                {
                    "node_id": "integration-node",
                    "catalog": {
                        "host": "127.0.0.1",
                        "port": catalog_port,
                        "auth_token": catalog_token,
                    },
                    "resources": resources,
                    "compute": [compute],
                }
            ),
            encoding="utf-8",
        )
        process = subprocess.Popen(
            [
                sys.executable, str(base / "mirror_node.py"),
                "--config", str(config_path), "--state-root",
                str(temporary / "state"), "--certificate", str(certificate),
                "--private-key", str(private_key),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        results = {}
        try:
            wait_ready(catalog_port, certificate, catalog_token)
            listed = call(catalog_port, certificate, catalog_token, "list")
            assert {item["resource_id"] for item in listed["resources"]} == {
                "integration/disk", "integration/ram", "integration/vcpu"
            }
            for resource in resources:
                quote = call(
                    resource["control_port"], certificate,
                    resource["auth_token"], "quote",
                    {"requested_bytes": 1024 * 1024},
                )
                allocation = call(
                    resource["control_port"], certificate,
                    resource["auth_token"], "alloc",
                    {
                        "quote_id": quote["quote_id"],
                        "idempotency_key": "node-test-" + resource["kind"],
                    },
                )
                payload = ("MIRROR " + resource["kind"] + "\n").encode()
                source = temporary / (resource["kind"] + "-in")
                target = temporary / (resource["kind"] + "-out")
                source.write_bytes(payload)
                subprocess.run(
                    ["nbdcopy", str(source), allocation["endpoint"]["uri"]],
                    check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                subprocess.run(
                    ["nbdcopy", allocation["endpoint"]["uri"], str(target)],
                    check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                observed = target.read_bytes()[:len(payload)]
                assert observed == payload
                call(
                    resource["control_port"], certificate,
                    resource["auth_token"], "release",
                    {"allocation_id": allocation["allocation_id"]},
                )
                results[resource["kind"]] = {
                    "bytes": allocation["allocated_bytes"],
                    "checksum": hashlib.sha256(observed).hexdigest(),
                    "released": True,
                }
            execution = call(
                compute["control_port"], certificate, compute["auth_token"], "run",
                {
                    "source": "import sys\nprint('vcpu', sys.argv[1])\n",
                    "args": ["online"],
                    "timeout": 5,
                },
            )
            assert execution["exit_code"] == 0, execution
            assert execution["stdout"] == "vcpu online\n"
            results["vcpu"] = {
                "state": execution["state"],
                "stdout": execution["stdout"].strip(),
            }
            print(json.dumps({"catalog_resources": 3, "results": results}, indent=2))
        finally:
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
            ram_root.rmdir()


if __name__ == "__main__":
    main()
