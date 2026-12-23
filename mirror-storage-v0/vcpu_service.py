#!/usr/bin/env python3
"""Primo worker MIRROR: esecuzione Python in slot vCPU limitati."""

import argparse
import asyncio
import hmac
import json
import os
import shutil
import ssl
import subprocess
import tempfile
import time
import uuid
from pathlib import Path


MAX_MESSAGE_BYTES = 1024 * 1024
MAX_SOURCE_BYTES = 256 * 1024
MAX_OUTPUT_BYTES = 1024 * 1024


def now():
    return int(time.time())


def load_config(path):
    with open(path, encoding="utf-8") as source:
        config = json.load(source)
    required = (
        "node_id", "resource_id", "slots", "auth_token", "job_root",
        "chroot_root",
    )
    missing = [key for key in required if key not in config]
    if missing:
        raise ValueError("configurazione incompleta: " + ", ".join(missing))
    if not isinstance(config["slots"], int) or config["slots"] < 1:
        raise ValueError("slots deve essere un intero positivo")
    config.setdefault("host", "127.0.0.1")
    config.setdefault("port", 7450)
    config.setdefault("python", "/usr/bin/python3")
    config.setdefault("chroot_command", "/usr/sbin/chroot")
    config.setdefault("uid", 65534)
    config.setdefault("gid", 65534)
    config.setdefault("max_seconds", 60)
    config["chroot_root"] = str(Path(config["chroot_root"]).resolve())
    config["job_root"] = str(Path(config["job_root"]).resolve())
    root = Path(config["chroot_root"])
    jobs = Path(config["job_root"])
    if jobs != root and root not in jobs.parents:
        raise ValueError("job_root deve trovarsi dentro chroot_root")
    return config


class Worker:
    def __init__(self, config):
        self.config = config
        self.semaphore = asyncio.Semaphore(config["slots"])
        self.running = 0
        self.allocations = {}
        Path(config["job_root"]).mkdir(parents=True, exist_ok=True)
        os.chmod(config["job_root"], 0o755)

    def descriptor(self):
        return {
            "resource_id": self.config["resource_id"],
            "type": "compute",
            "data_protocol": "mirror-python-rpc/0",
            "visibility": "authorized",
            "properties": {
                "unit": "vCPU",
                "runtime": "python3",
                "slots": self.config["slots"],
                "available_slots": self.available_slots(),
                "max_seconds": self.config["max_seconds"],
                "isolation": ["chroot", "unprivileged-user"],
                "volumes": False,
            },
            "tariff": {"id": "free-v0", "currency": "M", "charges": []},
            "observed_at": now(),
        }

    def available_slots(self):
        reserved = sum(
            item["slots"] for item in self.allocations.values()
            if item["state"] == "active"
        )
        return self.config["slots"] - self.running - reserved

    def allocate(self, slots):
        if not isinstance(slots, int) or slots < 1:
            raise ValueError("slots deve essere un intero positivo")
        if slots > self.available_slots():
            raise RuntimeError("slot vCPU insufficienti")
        allocation_id = str(uuid.uuid4())
        result = {
            "allocation_id": allocation_id,
            "resource_id": self.config["resource_id"],
            "type": "vcpu",
            "slots": slots,
            "state": "active",
            "created_at": now(),
        }
        self.allocations[allocation_id] = result
        return dict(result)

    def release(self, allocation_id):
        if allocation_id not in self.allocations:
            raise ValueError("allocazione vCPU inesistente")
        self.allocations[allocation_id]["state"] = "released"
        self.allocations[allocation_id]["updated_at"] = now()
        return dict(self.allocations[allocation_id])

    def _execute(self, source, arguments, timeout):
        root = Path(self.config["chroot_root"])
        jobs = Path(self.config["job_root"])
        job_dir = Path(tempfile.mkdtemp(prefix="job-", dir=jobs))
        os.chmod(job_dir, 0o755)
        script = job_dir / "main.py"
        script.write_text(source, encoding="utf-8")
        os.chmod(script, 0o644)
        inside_script = "/" + str(script.relative_to(root))
        command = [
            self.config.get("chroot_command", "/usr/sbin/chroot"),
            "--userspec={}:{}".format(self.config["uid"], self.config["gid"]),
            str(root),
            self.config["python"],
            "-I",
            inside_script,
            *arguments,
        ]
        started = time.monotonic()
        try:
            result = subprocess.run(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=timeout,
                env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
            )
            stdout = result.stdout[:MAX_OUTPUT_BYTES].decode("utf-8", "replace")
            stderr = result.stderr[:MAX_OUTPUT_BYTES].decode("utf-8", "replace")
            return {
                "state": "finished",
                "exit_code": result.returncode,
                "stdout": stdout,
                "stderr": stderr,
                "output_truncated": (
                    len(result.stdout) > MAX_OUTPUT_BYTES
                    or len(result.stderr) > MAX_OUTPUT_BYTES
                ),
                "elapsed_seconds": round(time.monotonic() - started, 6),
            }
        except subprocess.TimeoutExpired as error:
            return {
                "state": "timeout",
                "exit_code": None,
                "stdout": (error.stdout or b"")[:MAX_OUTPUT_BYTES].decode(
                    "utf-8", "replace"
                ),
                "stderr": (error.stderr or b"")[:MAX_OUTPUT_BYTES].decode(
                    "utf-8", "replace"
                ),
                "output_truncated": False,
                "elapsed_seconds": round(time.monotonic() - started, 6),
            }
        finally:
            shutil.rmtree(job_dir)

    async def run(self, params):
        source = params.get("source")
        arguments = params.get("args", [])
        timeout = params.get("timeout", self.config["max_seconds"])
        if not isinstance(source, str) or not source:
            raise ValueError("source deve essere una stringa non vuota")
        if len(source.encode("utf-8")) > MAX_SOURCE_BYTES:
            raise ValueError("source troppo grande")
        if not isinstance(arguments, list) or not all(
            isinstance(item, str) for item in arguments
        ):
            raise ValueError("args deve essere una lista di stringhe")
        if not isinstance(timeout, int) or not 1 <= timeout <= self.config["max_seconds"]:
            raise ValueError("timeout fuori limite")
        async with self.semaphore:
            self.running += 1
            try:
                return await asyncio.to_thread(
                    self._execute, source, arguments, timeout
                )
            finally:
                self.running -= 1


async def dispatch(worker, method, params):
    if method == "hello":
        return {
            "protocol": "mirror-control/1",
            "node_id": worker.config["node_id"],
        }
    if method == "info":
        return worker.descriptor()
    if method == "alloc":
        return worker.allocate(params.get("slots"))
    if method == "release":
        return worker.release(params.get("allocation_id"))
    if method == "run":
        return await worker.run(params)
    raise ValueError("metodo sconosciuto")


async def serve_connection(reader, writer, worker):
    authenticated = False
    try:
        while True:
            line = await reader.readline()
            if not line or len(line) > MAX_MESSAGE_BYTES:
                break
            request_id = None
            try:
                request = json.loads(line)
                request_id = request.get("id")
                method = request.get("method")
                params = request.get("params") or {}
                if request.get("jsonrpc") != "2.0" or request_id is None:
                    raise ValueError("richiesta JSON-RPC non valida")
                if method == "auth":
                    authenticated = hmac.compare_digest(
                        str(params.get("token", "")),
                        str(worker.config["auth_token"]),
                    )
                    if not authenticated:
                        raise PermissionError("autenticazione fallita")
                    result = {"authenticated": True}
                elif method == "hello":
                    result = await dispatch(worker, method, params)
                elif not authenticated:
                    raise PermissionError("autenticazione richiesta")
                else:
                    result = await dispatch(worker, method, params)
                response = {"jsonrpc": "2.0", "id": request_id, "result": result}
            except Exception as error:
                response = {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "error": {
                        "code": -32000,
                        "message": str(error),
                        "type": type(error).__name__,
                    },
                }
            writer.write((json.dumps(response, separators=(",", ":")) + "\n").encode())
            await writer.drain()
    finally:
        writer.close()
        await writer.wait_closed()


async def main_async(args):
    worker = Worker(load_config(args.config))
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(args.certificate, args.private_key)
    server = await asyncio.start_server(
        lambda reader, writer: serve_connection(reader, writer, worker),
        worker.config["host"],
        worker.config["port"],
        ssl=tls,
        limit=MAX_MESSAGE_BYTES + 1,
    )
    addresses = ", ".join(str(sock.getsockname()) for sock in server.sockets)
    print("mirror-vcpu-v0 in ascolto su", addresses)
    async with server:
        await server.serve_forever()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("--certificate", required=True)
    parser.add_argument("--private-key", required=True)
    asyncio.run(main_async(parser.parse_args()))


if __name__ == "__main__":
    main()
