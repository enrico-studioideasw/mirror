#!/usr/bin/env python3
"""Avvia catalogo e risorse RAM/DISK da una sola configurazione."""

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path


BLOCK_BYTES = 4096


def portal_payload(config):
    catalog = config["catalog"]
    return {
        "node_id": config["node_id"],
        "catalog": {
            "host": catalog.get("public_host", catalog.get("host", "127.0.0.1")),
            "port": catalog["port"],
            "protocol": "mirror-control/1",
        },
    }


def announce_to_portal(config):
    payload = json.dumps(portal_payload(config)).encode("utf-8")
    request = urllib.request.Request(
        config["MIRROR_PORTAL"],
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(
        request, timeout=config.get("MIRROR_PORTAL_TIMEOUT", 5)
    ) as response:
        if not 200 <= response.status < 300:
            raise RuntimeError("il portale ha risposto HTTP " + str(response.status))


def portal_loop(config, stopped):
    interval = config.get("MIRROR_PORTAL_SECONDS", 60)
    while not stopped.is_set():
        try:
            announce_to_portal(config)
            print("Nodo annunciato a", config["MIRROR_PORTAL"])
        except Exception as error:
            print("Annuncio al portale fallito:", error, file=sys.stderr)
        stopped.wait(interval)


def read_meminfo(path="/proc/meminfo"):
    values = {}
    with open(path, encoding="ascii") as source:
        for line in source:
            key, value = line.split(":", 1)
            values[key] = int(value.strip().split()[0]) * 1024
    return values


def offered_bytes(resource):
    percentage = resource["export_percent"]
    if not 0 < percentage <= 100:
        raise ValueError("export_percent deve essere maggiore di 0 e non oltre 100")
    root = Path(resource["storage_root"])
    root.mkdir(parents=True, exist_ok=True)
    filesystem = shutil.disk_usage(root)
    if resource["kind"] == "disk":
        physical_total = filesystem.total
        physically_available = filesystem.free
    elif resource["kind"] == "ram":
        memory = read_meminfo()
        physical_total = memory["MemTotal"]
        physically_available = min(memory["MemAvailable"], filesystem.free)
    else:
        raise ValueError("kind deve essere disk oppure ram")
    ceiling = physical_total * percentage // 100
    result = min(ceiling, physically_available)
    return result - result % BLOCK_BYTES


def load_config(path):
    config_path = Path(path).resolve()
    with open(config_path, encoding="utf-8") as source:
        config = json.load(source)
    if "node_id" not in config or "catalog" not in config:
        raise ValueError("servono node_id e catalog")
    config.setdefault("resources", [])
    config.setdefault("compute", [])
    enabled = [item for item in config["resources"] if item.get("enabled", False)]
    compute = [item for item in config["compute"] if item.get("enabled", False)]
    if not enabled and not compute:
        raise ValueError("nessuna risorsa abilitata")
    for resource in enabled:
        for key in (
            "kind", "resource_id", "storage_root", "export_percent",
            "control_port", "nbd_port", "auth_token",
        ):
            if key not in resource:
                raise ValueError(resource.get("resource_id", "risorsa") + ": manca " + key)
    config["resources"] = enabled
    for resource in compute:
        for key in (
            "resource_id", "slots", "control_port", "auth_token",
            "job_root", "chroot_root",
        ):
            if key not in resource:
                raise ValueError(resource.get("resource_id", "vCPU") + ": manca " + key)
    config["compute"] = compute
    if "MIRROR_PORTAL" in config:
        if not isinstance(config["MIRROR_PORTAL"], str) or not config["MIRROR_PORTAL"]:
            raise ValueError("MIRROR_PORTAL deve essere un URL non vuoto")
        interval = config.get("MIRROR_PORTAL_SECONDS", 60)
        if not isinstance(interval, int) or interval < 1:
            raise ValueError("MIRROR_PORTAL_SECONDS deve essere un intero positivo")
    config["config_dir"] = str(config_path.parent)
    return config


def write_runtime_configs(config, state_root, certificate):
    runtime = state_root / "runtime"
    runtime.mkdir(parents=True, exist_ok=True)
    catalog_resources = []
    service_configs = []
    for resource in config["resources"]:
        amount = offered_bytes(resource)
        if amount < BLOCK_BYTES:
            raise RuntimeError(resource["resource_id"] + ": disponibilita insufficiente")
        resource_config = {
            "node_id": config["node_id"],
            "resource_id": resource["resource_id"],
            "storage_root": str(Path(resource["storage_root"]).resolve()),
            "offer_bytes": amount,
            "reserve_fraction": 0,
            "host": resource.get("control_host", "127.0.0.1"),
            "port": resource["control_port"],
            "nbd_host": resource.get("nbd_host", "127.0.0.1"),
            "nbd_public_host": resource.get(
                "nbd_public_host", resource.get("nbd_host", "127.0.0.1")
            ),
            "nbd_port": resource["nbd_port"],
            "auth_token": resource["auth_token"],
            "memory_kind": resource["kind"],
            "export_percent": resource["export_percent"],
            "price_um_per_mib_second": resource.get("price_um_per_mib_second", 0),
        }
        resource_path = runtime / (resource["kind"] + ".json")
        resource_path.write_text(json.dumps(resource_config, indent=2), encoding="utf-8")
        os.chmod(resource_path, 0o600)
        service_configs.append(("storage", resource, resource_path))
        catalog_resources.append(
            {
                "resource_id": resource["resource_id"],
                "public_host": resource.get(
                    "public_control_host", resource_config["host"]
                ),
                "public_port": resource["control_port"],
                "connector": {
                    "host": resource_config["host"],
                    "port": resource["control_port"],
                    "server_name": resource.get("server_name", "127.0.0.1"),
                    "ca": str(certificate),
                    "token": resource["auth_token"],
                },
            }
        )
    for resource in config["compute"]:
        resource_config = {
            "node_id": config["node_id"],
            "resource_id": resource["resource_id"],
            "slots": resource["slots"],
            "host": resource.get("control_host", "127.0.0.1"),
            "port": resource["control_port"],
            "auth_token": resource["auth_token"],
            "job_root": str(Path(resource["job_root"]).resolve()),
            "chroot_root": str(Path(resource["chroot_root"]).resolve()),
            "python": resource.get("python", "/usr/bin/python3"),
            "chroot_command": resource.get("chroot_command", "/usr/sbin/chroot"),
            "uid": resource.get("uid", 65534),
            "gid": resource.get("gid", 65534),
            "max_seconds": resource.get("max_seconds", 60),
        }
        resource_path = runtime / "vcpu.json"
        resource_path.write_text(json.dumps(resource_config, indent=2), encoding="utf-8")
        os.chmod(resource_path, 0o600)
        service_configs.append(("compute", resource, resource_path))
        catalog_resources.append(
            {
                "resource_id": resource["resource_id"],
                "public_host": resource.get(
                    "public_control_host", resource_config["host"]
                ),
                "public_port": resource["control_port"],
                "connector": {
                    "host": resource_config["host"],
                    "port": resource["control_port"],
                    "server_name": resource.get("server_name", "127.0.0.1"),
                    "ca": str(certificate),
                    "token": resource["auth_token"],
                },
            }
        )
    catalog = dict(config["catalog"])
    catalog["node_id"] = config["node_id"]
    catalog["resources"] = catalog_resources
    catalog_path = runtime / "catalog.json"
    catalog_path.write_text(json.dumps(catalog, indent=2), encoding="utf-8")
    os.chmod(catalog_path, 0o600)
    return service_configs, catalog_path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("--state-root", required=True)
    parser.add_argument("--certificate", required=True)
    parser.add_argument("--private-key", required=True)
    args = parser.parse_args()
    config = load_config(args.config)
    state_root = Path(args.state_root).resolve()
    state_root.mkdir(parents=True, exist_ok=True)
    base = Path(__file__).resolve().parent
    service_configs, catalog_path = write_runtime_configs(
        config, state_root, Path(args.certificate).resolve()
    )
    processes = []
    portal_stopped = threading.Event()
    portal_thread = None

    def stop(_signal=None, _frame=None):
        for process in reversed(processes):
            process.terminate()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        for service_type, resource, resource_path in service_configs:
            if service_type == "storage":
                database = state_root / (resource["kind"] + ".sqlite")
                command = [
                    sys.executable, str(base / "storage_service.py"),
                    "--config", str(resource_path), "--database", str(database),
                    "--certificate", args.certificate,
                    "--private-key", args.private_key,
                ]
            else:
                command = [
                    sys.executable, str(base / "vcpu_service.py"),
                    "--config", str(resource_path),
                    "--certificate", args.certificate,
                    "--private-key", args.private_key,
                ]
            processes.append(subprocess.Popen(command))
        time.sleep(0.3)
        failed = [process for process in processes if process.poll() is not None]
        if failed:
            raise RuntimeError("avvio di una risorsa fallito")
        processes.append(
            subprocess.Popen(
                [
                    sys.executable, str(base / "mirrord.py"),
                    "--config", str(catalog_path), "--certificate", args.certificate,
                    "--private-key", args.private_key,
                ]
            )
        )
        if "MIRROR_PORTAL" in config:
            portal_thread = threading.Thread(
                target=portal_loop,
                args=(config, portal_stopped),
                daemon=True,
            )
            portal_thread.start()
        print("Nodo MIRROR avviato con", len(service_configs), "risorse")
        while all(process.poll() is None for process in processes):
            time.sleep(0.5)
        raise RuntimeError("un servizio MIRROR si e arrestato")
    finally:
        portal_stopped.set()
        if portal_thread:
            portal_thread.join(timeout=1)
        stop()
        for process in reversed(processes):
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()


if __name__ == "__main__":
    main()
