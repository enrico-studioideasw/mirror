#!/usr/bin/env python3
"""Distribuisce i rami radice di perft sui worker vCPU MIRROR."""

import argparse
import base64
import json
import queue
import socket
import ssl
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import chess

from mirrorctl import rpc


def agent_call(worker, method, params):
    request = urllib.request.Request(
        "http://{}:{}/rpc".format(worker["host"], worker["port"]),
        data=json.dumps({"method": method, "params": params}).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=70) as response:
            result = json.loads(response.read())
    except urllib.error.HTTPError as error:
        result = json.loads(error.read())
    if not result.get("ok"):
        raise RuntimeError(result.get("error", "errore agente"))
    return result["result"]


def run_agent_branch(worker, source, depth, line):
    encoded = base64.b64encode(source.encode("utf-8")).decode("ascii")
    quote = agent_call(worker, "quote", {"requested_bytes": len(source.encode("utf-8"))})
    allocation = agent_call(worker, "alloc", {"quote_id": quote["quote_id"]})
    try:
        agent_call(worker, "write", {
            "allocation_id": allocation["allocation_id"], "offset": 0,
            "data": encoded,
        })
        return agent_call(worker, "run", {
            "allocation_id": allocation["allocation_id"],
            "args": [str(depth), "--line", line], "timeout": 60,
        })
    finally:
        agent_call(worker, "release", {"allocation_id": allocation["allocation_id"]})


def run_branch(worker, source, depth, line, ca):
    if worker.get("protocol") == "mirror-agent-http/0":
        result = run_agent_branch(worker, source, depth, line)
    else:
        result = run_tls_branch(worker, source, depth, line, ca)
    if result["state"] != "finished" or result["exit_code"] != 0:
        raise RuntimeError(worker["name"] + ": " + result.get("stderr", "errore"))
    payload = json.loads(result["stdout"])
    payload["worker"] = worker["name"]
    payload["rpc_elapsed_seconds"] = result["elapsed_seconds"]
    return payload


def run_tls_branch(worker, source, depth, line, ca):
    context = ssl.create_default_context(cafile=ca)
    with socket.create_connection((worker["host"], worker["port"]), timeout=10) as raw:
        with context.wrap_socket(raw, server_hostname="127.0.0.1") as secure:
            secure.settimeout(70)
            stream = secure.makefile("rwb")
            rpc(stream, 1, "auth", {"token": worker["auth_token"]})
            result = rpc(stream, 2, "run", {
                "source": source,
                "args": [str(depth), "--line", line],
                "timeout": 60,
            })
    return result


def root_lines(plies):
    board = chess.Board()
    lines = []

    def expand(line, remaining):
        if remaining == 0:
            lines.append(",".join(line))
            return
        for move in list(board.legal_moves):
            board.push(move)
            expand(line + [move.uci()], remaining - 1)
            board.pop()

    expand([], plies)
    return lines


def distribute(workers, source, depth, ca, split_plies):
    pending = queue.Queue()
    for line in root_lines(split_plies):
        pending.put(line)
    results = []
    errors = []
    lock = threading.Lock()

    def consume(worker):
        while True:
            try:
                line = pending.get_nowait()
            except queue.Empty:
                return
            try:
                result = run_branch(worker, source, depth, line, ca)
                with lock:
                    results.append(result)
            except Exception as error:
                with lock:
                    errors.append({"worker": worker["name"], "line": line, "error": str(error)})
            finally:
                pending.task_done()

    threads = []
    for worker in workers:
        for _slot in range(worker["slots"]):
            thread = threading.Thread(target=consume, args=(worker,))
            thread.start()
            threads.append(thread)
    for thread in threads:
        thread.join()
    if errors:
        raise RuntimeError(json.dumps(errors))
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("depth", type=int)
    parser.add_argument("--workers", default="deploy/perft-workers.json")
    parser.add_argument("--job", default="mirror_perft.py")
    parser.add_argument("--ca", default="/var/lib/mirror-lab-cluster1/cert.pem")
    parser.add_argument("--split-plies", type=int, default=1, choices=(1, 2))
    args = parser.parse_args()
    with open(args.workers, encoding="utf-8") as source_file:
        workers = json.load(source_file)
    source = Path(args.job).read_text(encoding="utf-8")
    started = time.monotonic()
    results = distribute(workers, source, args.depth, args.ca, args.split_plies)
    by_worker = {}
    for result in results:
        item = by_worker.setdefault(result["worker"], {"branches": 0, "nodes": 0})
        item["branches"] += 1
        item["nodes"] += result["nodes"]
    print(json.dumps({
        "depth": args.depth,
        "split_plies": args.split_plies,
        "nodes": sum(item["nodes"] for item in results),
        "branches": len(results),
        "wall_seconds": round(time.monotonic() - started, 6),
        "workers": by_worker,
    }, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
