#!/usr/bin/env python3
"""Agente MIRROR portabile: identità locale e inventario delle risorse."""

import argparse
import base64
import ctypes
import json
import os
import platform
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def load_config(path):
    config_path = Path(path).resolve()
    with open(config_path, encoding="utf-8") as source:
        config = json.load(source)
    if "MIRROR_PORTAL" not in config or "resources" not in config:
        raise ValueError("servono MIRROR_PORTAL e resources")
    config.setdefault("state_file", "mirror-agent-state.json")
    state_file = Path(config["state_file"])
    if not state_file.is_absolute():
        config["state_file"] = str(config_path.parent / state_file)
    config.setdefault("MIRROR_PORTAL_SECONDS", 30)
    if (
        not isinstance(config["MIRROR_PORTAL_SECONDS"], int)
        or config["MIRROR_PORTAL_SECONDS"] < 1
    ):
        raise ValueError("MIRROR_PORTAL_SECONDS deve essere un intero positivo")
    for kind in ("disk", "ram", "vcpu"):
        resource = config["resources"].get(kind, {})
        if resource.get("enabled", False):
            if resource.get("visibility") not in ("private", "public"):
                raise ValueError(kind + ": visibility deve essere private oppure public")
            if kind in ("disk", "ram"):
                percentage = resource.get("export_percent")
                if not isinstance(percentage, int) or not 0 < percentage <= 100:
                    raise ValueError(kind + ": export_percent non valido")
            elif not isinstance(resource.get("slots"), int) or resource["slots"] < 1:
                raise ValueError("vcpu: slots non valido")
    connector = config.get("connector")
    if connector:
        connector.setdefault("host", "127.0.0.1")
        connector.setdefault("port", 8765)
        connector.setdefault("public_host", connector["host"])
        storage_root = Path(connector.get("storage_root", "mirror-storage"))
        if not storage_root.is_absolute():
            storage_root = config_path.parent / storage_root
        connector["storage_root"] = str(storage_root)
    return config


def load_identity(state_file):
    path = Path(state_file).resolve()
    if path.exists():
        with open(path, encoding="utf-8") as source:
            return json.load(source)["node_id"]
    node_id = str(uuid.uuid4())
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"node_id": node_id}, indent=2), encoding="utf-8")
    return node_id


def windows_memory():
    class MemoryStatus(ctypes.Structure):
        _fields_ = [
            ("length", ctypes.c_ulong),
            ("memory_load", ctypes.c_ulong),
            ("total_physical", ctypes.c_ulonglong),
            ("available_physical", ctypes.c_ulonglong),
            ("total_page_file", ctypes.c_ulonglong),
            ("available_page_file", ctypes.c_ulonglong),
            ("total_virtual", ctypes.c_ulonglong),
            ("available_virtual", ctypes.c_ulonglong),
            ("available_extended_virtual", ctypes.c_ulonglong),
        ]
    status = MemoryStatus()
    status.length = ctypes.sizeof(status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        raise OSError("GlobalMemoryStatusEx fallita")
    return status.total_physical, status.available_physical


def linux_memory(path="/proc/meminfo"):
    values = {}
    with open(path, encoding="ascii") as source:
        for line in source:
            key, value = line.split(":", 1)
            values[key] = int(value.strip().split()[0]) * 1024
    return values["MemTotal"], values["MemAvailable"]


def observe(config):
    disk_path = config["resources"].get("disk", {}).get("path", ".")
    disk = shutil.disk_usage(disk_path)
    if os.name == "nt":
        memory_total, memory_available = windows_memory()
    else:
        memory_total, memory_available = linux_memory()
    return {
        "disk": {"total": disk.total, "available": disk.free},
        "ram": {"total": memory_total, "available": memory_available},
        "vcpu": {"total": os.cpu_count() or 1},
    }


def build_descriptor(config, metrics, node_id):
    resources = []
    for kind in ("disk", "ram", "vcpu"):
        settings = config["resources"].get(kind, {})
        if not settings.get("enabled", False):
            continue
        if kind == "vcpu":
            amount = min(settings["slots"], metrics[kind]["total"])
            properties = {"slots": amount, "host_slots": metrics[kind]["total"]}
        else:
            ceiling = metrics[kind]["total"] * settings["export_percent"] // 100
            amount = min(ceiling, metrics[kind]["available"])
            properties = {
                "offer_bytes": amount,
                "host_total_bytes": metrics[kind]["total"],
                "host_available_bytes": metrics[kind]["available"],
                "export_percent": settings["export_percent"],
            }
        descriptor = {
                "resource_id": node_id + "/" + kind,
                "type": "block" if kind in ("disk", "ram") else kind,
                "visibility": settings["visibility"],
                "properties": properties,
                "allocatable": False,
                "tariff": {
                    "currency": "M",
                    "price_um_per_mib_second": settings.get(
                        "price_um_per_mib_second", 0
                    ),
                },
            }
        if kind == "disk" and config.get("connector"):
            connector = config["connector"]
            descriptor["allocatable"] = True
            descriptor["connector"] = {
                "host": connector["public_host"],
                "port": connector["port"],
                "protocol": "mirror-agent-http/0",
            }
        resources.append(descriptor)
    return {
        "node_id": node_id,
        "platform": platform.system().lower(),
        "resources": resources,
    }


def announce(config, descriptor):
    request = urllib.request.Request(
        config["MIRROR_PORTAL"],
        data=json.dumps(descriptor).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        if not 200 <= response.status < 300:
            raise RuntimeError("il portale ha risposto HTTP " + str(response.status))


class DiskConnector:
    def __init__(self, config, node_id):
        self.config = config
        self.node_id = node_id
        self.quotes = {}
        self.allocations = {}
        self.slots = threading.BoundedSemaphore(
            config["resources"].get("vcpu", {}).get("slots", 1)
        )
        self.root = Path(config["connector"]["storage_root"])
        self.root.mkdir(parents=True, exist_ok=True)

    def dispatch(self, method, params):
        if method == "quote":
            requested = params.get("requested_bytes")
            if not isinstance(requested, int) or requested <= 0:
                raise ValueError("requested_bytes non valido")
            available = observe(self.config)["disk"]["available"]
            if requested > available:
                raise RuntimeError("spazio insufficiente")
            quote_id = str(uuid.uuid4())
            self.quotes[quote_id] = requested
            return {"quote_id": quote_id, "requested_bytes": requested}
        if method == "alloc":
            quote_id = params.get("quote_id")
            if quote_id not in self.quotes:
                raise ValueError("preventivo inesistente")
            allocation_id = str(uuid.uuid4())
            path = self.root / (allocation_id + ".img")
            with open(path, "xb") as target:
                target.truncate(self.quotes.pop(quote_id))
            result = {
                "allocation_id": allocation_id,
                "resource_id": self.node_id + "/disk",
                "allocated_bytes": path.stat().st_size,
                "state": "active",
                "path": str(path),
                "content_bytes": 0,
            }
            self.allocations[allocation_id] = result
            return dict(result)
        if method == "release":
            allocation_id = params.get("allocation_id")
            if allocation_id not in self.allocations:
                raise ValueError("allocazione inesistente")
            result = self.allocations[allocation_id]
            Path(result["path"]).unlink(missing_ok=True)
            result["state"] = "released"
            return dict(result)
        if method in ("read", "write"):
            allocation_id = params.get("allocation_id")
            if allocation_id not in self.allocations:
                raise ValueError("allocazione inesistente")
            allocation = self.allocations[allocation_id]
            if allocation["state"] != "active":
                raise RuntimeError("allocazione non attiva")
            offset = params.get("offset", 0)
            if not isinstance(offset, int) or offset < 0:
                raise ValueError("offset non valido")
            if method == "write":
                data = base64.b64decode(params.get("data", ""), validate=True)
                if offset + len(data) > allocation["allocated_bytes"]:
                    raise ValueError("scrittura oltre il limite del blocco")
                with open(allocation["path"], "r+b") as target:
                    target.seek(offset)
                    target.write(data)
                    target.flush()
                    os.fsync(target.fileno())
                allocation["content_bytes"] = max(
                    allocation.get("content_bytes", 0), offset + len(data)
                )
                return {"written_bytes": len(data), "offset": offset}
            length = params.get("length", allocation["allocated_bytes"] - offset)
            if not isinstance(length, int) or length < 0:
                raise ValueError("length non valido")
            length = min(length, allocation["allocated_bytes"] - offset)
            with open(allocation["path"], "rb") as source:
                source.seek(offset)
                data = source.read(length)
            return {
                "read_bytes": len(data),
                "offset": offset,
                "data": base64.b64encode(data).decode("ascii"),
            }
        if method == "run":
            allocation_id = params.get("allocation_id")
            if allocation_id not in self.allocations:
                raise ValueError("allocazione inesistente")
            allocation = self.allocations[allocation_id]
            if allocation["state"] != "active":
                raise RuntimeError("allocazione non attiva")
            arguments = params.get("args", [])
            if not isinstance(arguments, list) or not all(
                isinstance(item, str) for item in arguments
            ):
                raise ValueError("args deve essere una lista di stringhe")
            timeout = params.get("timeout", 60)
            if not isinstance(timeout, int) or not 1 <= timeout <= 60:
                raise ValueError("timeout fuori limite")
            if not self.slots.acquire(blocking=False):
                raise RuntimeError("nessuna vCPU locale disponibile")
            script = self.root / ("run-" + str(uuid.uuid4()) + ".py")
            started = time.monotonic()
            try:
                with open(allocation["path"], "rb") as source:
                    content = source.read(allocation.get("content_bytes", 0))
                if not content:
                    raise ValueError("il blocco non contiene un programma")
                script.write_bytes(content)
                result = subprocess.run(
                    [sys.executable, "-I", str(script), *arguments],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=timeout,
                )
                return {
                    "state": "finished",
                    "exit_code": result.returncode,
                    "stdout": result.stdout.decode("utf-8", "replace"),
                    "stderr": result.stderr.decode("utf-8", "replace"),
                    "elapsed_seconds": round(time.monotonic() - started, 6),
                    "vcpu_slots": 1,
                }
            except subprocess.TimeoutExpired as error:
                return {
                    "state": "timeout",
                    "exit_code": None,
                    "stdout": (error.stdout or b"").decode("utf-8", "replace"),
                    "stderr": (error.stderr or b"").decode("utf-8", "replace"),
                    "elapsed_seconds": round(time.monotonic() - started, 6),
                    "vcpu_slots": 1,
                }
            finally:
                script.unlink(missing_ok=True)
                self.slots.release()
        raise ValueError("metodo sconosciuto")


def make_connector_handler(connector):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            try:
                length = int(self.headers.get("Content-Length", "0"))
                request = json.loads(self.rfile.read(length))
                result = connector.dispatch(
                    request.get("method"), request.get("params") or {}
                )
                response = {"ok": True, "result": result}
                status = 200
            except Exception as error:
                response = {"ok": False, "error": str(error)}
                status = 400
            payload = json.dumps(response).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, _format, *_args):
            pass

    return Handler


def start_connector(config, node_id):
    if not config.get("connector"):
        return None
    connector = DiskConnector(config, node_id)
    server = ThreadingHTTPServer(
        (config["connector"]["host"], config["connector"]["port"]),
        make_connector_handler(connector),
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    config = load_config(args.config)
    node_id = load_identity(config["state_file"])
    descriptor = build_descriptor(config, observe(config), node_id)
    if args.dry_run:
        print(json.dumps(descriptor, indent=2))
        return
    start_connector(config, node_id)
    while True:
        descriptor = build_descriptor(config, observe(config), node_id)
        try:
            announce(config, descriptor)
            print("Nodo", node_id, "annunciato a", config["MIRROR_PORTAL"])
        except Exception as error:
            print("Annuncio fallito:", error, file=sys.stderr)
        if args.once:
            break
        time.sleep(config["MIRROR_PORTAL_SECONDS"])


if __name__ == "__main__":
    main()
