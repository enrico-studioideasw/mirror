#!/usr/bin/env python3
"""Primo connettore MIRROR: allocazioni disco file-backed."""

import argparse
import asyncio
import base64
import hmac
import json
import os
import secrets
import shutil
import sqlite3
import ssl
import subprocess
import time
import uuid
from pathlib import Path


MAX_MESSAGE_BYTES = 1024 * 1024
BLOCK_BYTES = 4096


def now():
    return int(time.time())


def open_database(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript(
        """
        PRAGMA journal_mode=WAL;
        PRAGMA foreign_keys=ON;
        CREATE TABLE IF NOT EXISTS quotes (
            quote_id TEXT PRIMARY KEY,
            requested_bytes INTEGER NOT NULL,
            expires_at INTEGER NOT NULL,
            created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS allocations (
            allocation_id TEXT PRIMARY KEY,
            idempotency_key TEXT NOT NULL UNIQUE,
            quote_id TEXT NOT NULL,
            allocated_bytes INTEGER NOT NULL,
            state TEXT NOT NULL,
            path TEXT NOT NULL,
            created_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL,
            FOREIGN KEY (quote_id) REFERENCES quotes(quote_id)
        );
        """
    )
    return db


def load_config(path):
    with open(path, encoding="utf-8") as source:
        config = json.load(source)
    required = ("resource_id", "storage_root", "offer_bytes", "auth_token")
    missing = [key for key in required if key not in config]
    if missing:
        raise ValueError("configurazione incompleta: " + ", ".join(missing))
    config["storage_root"] = str(Path(config["storage_root"]).resolve())
    config.setdefault("reserve_fraction", 0.25)
    config.setdefault("quote_seconds", 300)
    config.setdefault("host", "127.0.0.1")
    config.setdefault("port", 7444)
    config.setdefault("nbd_host", "127.0.0.1")
    config.setdefault("nbd_public_host", config["nbd_host"])
    config.setdefault("nbd_port", 10809)
    if not 0 <= config["reserve_fraction"] < 1:
        raise ValueError("reserve_fraction deve essere fra 0 incluso e 1 escluso")
    if config["offer_bytes"] < BLOCK_BYTES:
        raise ValueError("offer_bytes troppo piccolo")
    return config


def cleanup_interrupted(db, root):
    """Chiude allocazioni interrotte e rimuove soltanto i loro file noti."""
    rows = db.execute(
        "SELECT allocation_id, path FROM allocations WHERE state = 'pending'"
    ).fetchall()
    for row in rows:
        path = (root / row["path"]).resolve()
        if path.parent == root:
            path.unlink(missing_ok=True)
        db.execute(
            "UPDATE allocations SET state = 'failed', updated_at = ? "
            "WHERE allocation_id = ?",
            (now(), row["allocation_id"]),
        )
    rows = db.execute(
        "SELECT path FROM allocations WHERE state = 'released'"
    ).fetchall()
    for row in rows:
        path = (root / row["path"]).resolve()
        if path.parent == root:
            path.unlink(missing_ok=True)
    db.commit()


def used_bytes(db):
    row = db.execute(
        "SELECT COALESCE(SUM(allocated_bytes), 0) AS total FROM allocations "
        "WHERE state IN ('pending', 'active')"
    ).fetchone()
    return row["total"]


def capacity(config, db):
    disk = shutil.disk_usage(config["storage_root"])
    reserve = int(disk.total * config["reserve_fraction"])
    usable_free = max(0, disk.free - reserve)
    offered_free = max(0, config["offer_bytes"] - used_bytes(db))
    return {
        "total_bytes": disk.total,
        "free_bytes": disk.free,
        "reserved_bytes": reserve,
        "offer_bytes": config["offer_bytes"],
        "allocated_bytes": used_bytes(db),
        "available_bytes": min(usable_free, offered_free),
    }


def descriptor(config, db):
    observed = capacity(config, db)
    return {
        "resource_id": config["resource_id"],
        "node_id": config["node_id"],
        "type": "block",
        "data_protocol": "nbd",
        "visibility": "authorized",
        "properties": {
            "block_bytes": BLOCK_BYTES,
            "access": "rw",
            "persistent": True,
            "backend": "file-backed",
            "available_bytes": observed["available_bytes"],
            "reserve_fraction": config["reserve_fraction"],
            "export_percent": config.get("export_percent"),
            "replicas": 1,
            "flush": "host fsync",
        },
        "tariff": {
            "id": "block-time-v0",
            "currency": "M",
            "price_um_per_mib_second": config.get(
                "price_um_per_mib_second", 0
            ),
        },
        "observed": observed,
        "observed_at": now(),
    }


def make_quote(config, db, requested_bytes):
    if not isinstance(requested_bytes, int) or requested_bytes <= 0:
        raise ValueError("requested_bytes deve essere un intero positivo")
    if requested_bytes % BLOCK_BYTES:
        raise ValueError("requested_bytes deve essere multiplo di block_bytes")
    if requested_bytes > capacity(config, db)["available_bytes"]:
        raise RuntimeError("capacita insufficiente")
    quote_id = str(uuid.uuid4())
    expires_at = now() + config["quote_seconds"]
    db.execute(
        "INSERT INTO quotes VALUES (?, ?, ?, ?)",
        (quote_id, requested_bytes, expires_at, now()),
    )
    db.commit()
    return {
        "quote_id": quote_id,
        "resource_id": config["resource_id"],
        "requested_bytes": requested_bytes,
        "expires_at": expires_at,
        "tariff": {
            "id": "block-time-v0",
            "currency": "M",
            "price_um_per_mib_second": config.get(
                "price_um_per_mib_second", 0
            ),
        },
    }


def allocation_result(row, config):
    return {
        "allocation_id": row["allocation_id"],
        "state": row["state"],
        "allocated_bytes": row["allocated_bytes"],
        "data_protocol": "nbd",
        "endpoint": {
            "host": config["nbd_public_host"],
            "port": config["nbd_port"],
            "export_name": row["path"],
            "uri": "nbd://{}:{}/{}".format(
                config["nbd_public_host"], config["nbd_port"], row["path"]
            ),
        },
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def allocate(config, db, quote_id, idempotency_key):
    if not isinstance(idempotency_key, str) or not idempotency_key:
        raise ValueError("idempotency_key obbligatoria")
    existing = db.execute(
        "SELECT * FROM allocations WHERE idempotency_key = ?",
        (idempotency_key,),
    ).fetchone()
    if existing:
        if existing["quote_id"] != quote_id:
            raise RuntimeError("idempotency_key gia usata con un altro preventivo")
        return allocation_result(existing, config)

    quote = db.execute(
        "SELECT * FROM quotes WHERE quote_id = ?", (quote_id,)
    ).fetchone()
    if not quote:
        raise ValueError("preventivo inesistente")
    if quote["expires_at"] < now():
        raise RuntimeError("preventivo scaduto")
    if quote["requested_bytes"] > capacity(config, db)["available_bytes"]:
        raise RuntimeError("capacita cambiata dopo il preventivo")

    allocation_id = str(uuid.uuid4())
    relative_path = allocation_id + ".img"
    root = Path(config["storage_root"])
    path = root / relative_path
    timestamp = now()
    db.execute("BEGIN IMMEDIATE")
    try:
        db.execute(
            "INSERT INTO allocations VALUES (?, ?, ?, ?, 'pending', ?, ?, ?)",
            (
                allocation_id,
                idempotency_key,
                quote_id,
                quote["requested_bytes"],
                relative_path,
                timestamp,
                timestamp,
            ),
        )
        with open(path, "xb") as target:
            os.posix_fallocate(target.fileno(), 0, quote["requested_bytes"])
            target.flush()
            os.fsync(target.fileno())
        db.execute(
            "UPDATE allocations SET state = 'active', updated_at = ? "
            "WHERE allocation_id = ?",
            (now(), allocation_id),
        )
        db.commit()
    except Exception:
        db.rollback()
        path.unlink(missing_ok=True)
        raise
    row = db.execute(
        "SELECT * FROM allocations WHERE allocation_id = ?", (allocation_id,)
    ).fetchone()
    return allocation_result(row, config)


def status(config, db, allocation_id):
    row = db.execute(
        "SELECT * FROM allocations WHERE allocation_id = ?", (allocation_id,)
    ).fetchone()
    if not row:
        raise ValueError("allocazione inesistente")
    return allocation_result(row, config)


def active_allocation_path(config, db, allocation_id):
    row = db.execute(
        "SELECT * FROM allocations WHERE allocation_id = ?", (allocation_id,)
    ).fetchone()
    if not row or row["state"] != "active":
        raise ValueError("allocazione inesistente o non attiva")
    root = Path(config["storage_root"])
    path = (root / row["path"]).resolve()
    if path.parent != root:
        raise RuntimeError("percorso allocazione fuori dalla radice")
    return row, path


def read_block(config, db, allocation_id, offset, length):
    row, path = active_allocation_path(config, db, allocation_id)
    if not isinstance(offset, int) or not isinstance(length, int):
        raise ValueError("offset e length devono essere interi")
    if offset < 0 or length < 0 or offset + length > row["allocated_bytes"]:
        raise ValueError("lettura fuori dal blocco")
    with open(path, "rb") as source:
        source.seek(offset)
        data = source.read(length)
    return {"data": base64.b64encode(data).decode("ascii"), "read_bytes": len(data)}


def write_block(config, db, allocation_id, offset, encoded):
    row, path = active_allocation_path(config, db, allocation_id)
    if not isinstance(offset, int) or offset < 0:
        raise ValueError("offset deve essere un intero non negativo")
    try:
        data = base64.b64decode(encoded, validate=True)
    except Exception as error:
        raise ValueError("data non e base64 valida") from error
    if offset + len(data) > row["allocated_bytes"]:
        raise ValueError("scrittura fuori dal blocco")
    with open(path, "r+b") as target:
        target.seek(offset)
        target.write(data)
        target.flush()
        os.fsync(target.fileno())
    return {"written_bytes": len(data)}


def start_nbd(config):
    command = [
        "nbdkit",
        "--exit-with-parent",
        "--foreground",
        "--ipaddr",
        config["nbd_host"],
        "--port",
        str(config["nbd_port"]),
        "file",
        "dir=" + config["storage_root"],
    ]
    return subprocess.Popen(
        command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True
    )


def release(config, db, allocation_id):
    row = db.execute(
        "SELECT * FROM allocations WHERE allocation_id = ?", (allocation_id,)
    ).fetchone()
    if not row:
        raise ValueError("allocazione inesistente")
    if row["state"] != "released":
        db.execute(
            "UPDATE allocations SET state = 'released', updated_at = ? "
            "WHERE allocation_id = ?",
            (now(), allocation_id),
        )
        db.commit()
        path = (Path(config["storage_root"]) / row["path"]).resolve()
        if path.parent != Path(config["storage_root"]):
            raise RuntimeError("percorso allocazione fuori dalla radice")
        path.unlink(missing_ok=True)
    return status(config, db, allocation_id)


def dispatch(config, db, method, params):
    if method == "hello":
        return {"protocol": "mirror-control/1", "node_id": config["node_id"]}
    if method == "info":
        return descriptor(config, db)
    if method == "quote":
        return make_quote(config, db, params.get("requested_bytes"))
    if method == "alloc":
        return allocate(
            config, db, params.get("quote_id"), params.get("idempotency_key")
        )
    if method == "status":
        return status(config, db, params.get("allocation_id"))
    if method == "read":
        return read_block(
            config, db, params.get("allocation_id"),
            params.get("offset", 0), params.get("length", BLOCK_BYTES),
        )
    if method == "write":
        return write_block(
            config, db, params.get("allocation_id"),
            params.get("offset", 0), params.get("data"),
        )
    if method == "release":
        return release(config, db, params.get("allocation_id"))
    raise ValueError("metodo sconosciuto")


async def serve_connection(reader, writer, config, db):
    authenticated = False
    try:
        while True:
            line = await reader.readline()
            if not line:
                break
            if len(line) > MAX_MESSAGE_BYTES:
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
                        str(params.get("token", "")), str(config["auth_token"])
                    )
                    if not authenticated:
                        raise PermissionError("autenticazione fallita")
                    result = {"authenticated": True}
                elif method == "hello":
                    result = dispatch(config, db, method, params)
                elif not authenticated:
                    raise PermissionError("autenticazione richiesta")
                else:
                    result = dispatch(config, db, method, params)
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
            payload = (json.dumps(response, separators=(",", ":")) + "\n").encode()
            writer.write(payload)
            await writer.drain()
    finally:
        writer.close()
        await writer.wait_closed()


async def main_async(args):
    config = load_config(args.config)
    config.setdefault("node_id", "mirror-local-v0")
    root = Path(config["storage_root"])
    root.mkdir(parents=True, exist_ok=True)
    db = open_database(args.database)
    cleanup_interrupted(db, root)

    nbd = start_nbd(config)
    await asyncio.sleep(0.1)
    if nbd.poll() is not None:
        error = nbd.stderr.read().strip()
        raise RuntimeError("impossibile avviare NBD: " + error)

    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(args.certificate, args.private_key)
    try:
        server = await asyncio.start_server(
            lambda reader, writer: serve_connection(reader, writer, config, db),
            config["host"],
            config["port"],
            ssl=tls,
            limit=MAX_MESSAGE_BYTES + 1,
        )
        addresses = ", ".join(str(sock.getsockname()) for sock in server.sockets)
        print("mirror-storage-v0 in ascolto su", addresses)
        async with server:
            await server.serve_forever()
    finally:
        nbd.terminate()
        try:
            nbd.wait(timeout=2)
        except subprocess.TimeoutExpired:
            nbd.kill()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("--database", required=True)
    parser.add_argument("--certificate", required=True)
    parser.add_argument("--private-key", required=True)
    args = parser.parse_args()
    asyncio.run(main_async(args))


if __name__ == "__main__":
    main()
