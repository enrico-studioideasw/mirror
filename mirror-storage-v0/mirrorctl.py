#!/usr/bin/env python3
"""CLI minimale per il connettore mirror-storage-v0."""

import argparse
import json
import socket
import ssl
import uuid


def rpc(stream, request_id, method, params=None):
    request = {
        "jsonrpc": "2.0",
        "id": request_id,
        "method": method,
        "params": params or {},
    }
    stream.write((json.dumps(request) + "\n").encode())
    stream.flush()
    response = json.loads(stream.readline())
    if "error" in response:
        raise RuntimeError(response["error"]["message"])
    return response["result"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=7444)
    parser.add_argument("--ca", required=True)
    parser.add_argument("--token", required=True)
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("list")
    describe_parser = subparsers.add_parser("describe")
    describe_parser.add_argument("resource_id")
    subparsers.add_parser("info")
    quote_parser = subparsers.add_parser("quote")
    quote_parser.add_argument("bytes", type=int)
    alloc_parser = subparsers.add_parser("alloc")
    alloc_parser.add_argument("quote_id")
    alloc_parser.add_argument("--key", default=None)
    status_parser = subparsers.add_parser("status")
    status_parser.add_argument("allocation_id")
    release_parser = subparsers.add_parser("release")
    release_parser.add_argument("allocation_id")
    run_parser = subparsers.add_parser("run")
    run_parser.add_argument("script")
    run_parser.add_argument("args", nargs="*")
    run_parser.add_argument("--timeout", type=int, default=None)
    args = parser.parse_args()

    context = ssl.create_default_context(cafile=args.ca)
    with socket.create_connection((args.host, args.port)) as raw:
        with context.wrap_socket(raw, server_hostname=args.host) as secure:
            stream = secure.makefile("rwb")
            rpc(stream, 1, "auth", {"token": args.token})
            if args.command in ("info", "list"):
                result = rpc(stream, 2, args.command)
            elif args.command == "describe":
                result = rpc(
                    stream, 2, "describe", {"resource_id": args.resource_id}
                )
            elif args.command == "quote":
                result = rpc(stream, 2, "quote", {"requested_bytes": args.bytes})
            elif args.command == "alloc":
                result = rpc(
                    stream,
                    2,
                    "alloc",
                    {
                        "quote_id": args.quote_id,
                        "idempotency_key": args.key or str(uuid.uuid4()),
                    },
                )
            elif args.command in ("status", "release"):
                result = rpc(
                    stream,
                    2,
                    args.command,
                    {"allocation_id": args.allocation_id},
                )
            else:
                with open(args.script, encoding="utf-8") as source:
                    params = {"source": source.read(), "args": args.args}
                if args.timeout is not None:
                    params["timeout"] = args.timeout
                result = rpc(stream, 2, "run", params)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
