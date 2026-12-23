#!/usr/bin/env python3
"""Catalogo MIRROR V0, separato dai connettori delle risorse."""

import argparse
import asyncio
import hmac
import json
import socket
import ssl
from pathlib import Path


MAX_MESSAGE_BYTES = 1024 * 1024


def load_config(path):
    config_path = Path(path).resolve()
    with open(config_path, encoding="utf-8") as source:
        config = json.load(source)
    required = ("node_id", "auth_token", "resources")
    missing = [key for key in required if key not in config]
    if missing:
        raise ValueError("configurazione incompleta: " + ", ".join(missing))
    config.setdefault("host", "127.0.0.1")
    config.setdefault("port", 7443)
    for resource in config["resources"]:
        connector = resource["connector"]
        ca_path = Path(connector["ca"])
        if not ca_path.is_absolute():
            connector["ca"] = str(config_path.parent / ca_path)
    return config


def connector_rpc(resource, method, params=None):
    connector = resource["connector"]
    context = ssl.create_default_context(cafile=connector["ca"])
    server_name = connector.get("server_name", connector["host"])
    with socket.create_connection((connector["host"], connector["port"])) as raw:
        with context.wrap_socket(raw, server_hostname=server_name) as secure:
            stream = secure.makefile("rwb")
            requests = (
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "auth",
                    "params": {"token": connector["token"]},
                },
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": method,
                    "params": params or {},
                },
            )
            for request in requests:
                stream.write((json.dumps(request) + "\n").encode())
                stream.flush()
                response = json.loads(stream.readline())
                if "error" in response:
                    raise RuntimeError(response["error"]["message"])
            return response["result"]


def public_descriptor(resource, live_info):
    if live_info["resource_id"] != resource["resource_id"]:
        raise RuntimeError("resource_id diverso fra catalogo e connettore")
    result = dict(live_info)
    connector = resource["connector"]
    result["connector"] = {
        "host": resource.get("public_host", connector["host"]),
        "port": resource.get("public_port", connector["port"]),
        "protocol": "mirror-control/1",
    }
    return result


def find_resource(config, resource_id):
    for resource in config["resources"]:
        if resource["resource_id"] == resource_id:
            return resource
    raise ValueError("risorsa inesistente o non visibile")


async def describe(config, resource_id):
    resource = find_resource(config, resource_id)
    live_info = await asyncio.to_thread(connector_rpc, resource, "info")
    return public_descriptor(resource, live_info)


async def dispatch(config, method, params):
    if method == "hello":
        return {"protocol": "mirror-control/1", "node_id": config["node_id"]}
    if method == "list":
        results = []
        for resource in config["resources"]:
            try:
                item = await describe(config, resource["resource_id"])
                item["catalog_status"] = "online"
            except Exception as error:
                item = {
                    "resource_id": resource["resource_id"],
                    "catalog_status": "unreachable",
                    "error": str(error),
                }
            results.append(item)
        return {"resources": results}
    if method == "describe":
        return await describe(config, params.get("resource_id"))
    raise ValueError("metodo sconosciuto")


async def serve_connection(reader, writer, config):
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
                        str(params.get("token", "")), str(config["auth_token"])
                    )
                    if not authenticated:
                        raise PermissionError("autenticazione fallita")
                    result = {"authenticated": True}
                elif method == "hello":
                    result = await dispatch(config, method, params)
                elif not authenticated:
                    raise PermissionError("autenticazione richiesta")
                else:
                    result = await dispatch(config, method, params)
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
    config = load_config(args.config)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(args.certificate, args.private_key)
    server = await asyncio.start_server(
        lambda reader, writer: serve_connection(reader, writer, config),
        config["host"],
        config["port"],
        ssl=tls,
        limit=MAX_MESSAGE_BYTES + 1,
    )
    addresses = ", ".join(str(sock.getsockname()) for sock in server.sockets)
    print("mirrord-v0 in ascolto su", addresses)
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
