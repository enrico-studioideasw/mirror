#!/usr/bin/env python3
"""Prima web-shell MIRROR: pagina locale e comandi strutturati."""

import argparse
import base64
import json
import socket
import sqlite3
import ssl
import time
import urllib.error
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.cookies import SimpleCookie
from urllib.parse import urlsplit

from mirrorctl import rpc
from portal_db import (
    MICRO_M, authenticate, balance as portal_balance, charge as portal_charge, create_session,
    delete_session, register, session_user, transactions as portal_transactions,
)
from mirror_codex import ask_codex, remember_console_event


MIB = 1024 * 1024


PAGE = """<!doctype html>
<html lang="it">
<meta charset="utf-8">
<title>MIRROR shell</title>
<style>
html, body { height:100%; margin:0 }
body { box-sizing:border-box; background:#101318; color:#d8e0e8; font:16px monospace; padding:1rem }
#out { height:calc(100% - 3em); overflow-y:auto; white-space:pre-wrap }
form { display:flex; gap:.6rem }
input { flex:1; background:transparent; color:inherit; border:0; outline:0; padding:0; font:inherit }
#login { max-width:32rem; margin:4rem auto }
#login input { display:block; width:100%; border-bottom:1px solid #53606d; margin:1rem 0; padding:.4rem }
#login button { font:inherit; margin-right:.6rem }
</style>
<div id="login">
  <div>MIRROR login</div>
  <input id="username" placeholder="username" autocomplete="username">
  <input id="password" type="password" placeholder="password" autocomplete="current-password">
  <button id="loginButton">Entra</button><button id="registerButton">Registrati</button>
  <div id="loginError"></div>
</div>
<div id="shell" hidden>
  <div id="out">Digita help.</div>
  <form id="form"><span>&gt;</span><input id="cmd" autocomplete="off"></form>
</div>
<script>
const form = document.getElementById('form');
const cmd = document.getElementById('cmd');
const out = document.getElementById('out');
const login = document.getElementById('login');
const shell = document.getElementById('shell');
async function api(path, body) {
  const response = await fetch(path, {
    method: body ? 'POST' : 'GET',
    headers: body ? {'Content-Type':'application/json'} : {},
    body: body ? JSON.stringify(body) : undefined
  });
  const result = await response.json();
  if (!result.ok) throw new Error(result.error);
  return result.result;
}
function enterShell(user) {
  login.hidden = true;
  shell.hidden = false;
  out.textContent = `MIRROR — ${user.username} — digita help.\n`;
  scrollBottom();
  cmd.focus();
}
function scrollBottom() {
  const move = () => {
    out.scrollTop = out.scrollHeight;
    form.scrollIntoView({block:'end'});
  };
  requestAnimationFrame(move);
  setTimeout(move, 0);
}
async function authenticateAt(path) {
  try {
    const user = await api(path, {username:username.value, password:password.value});
    password.value = '';
    enterShell(user);
  } catch (error) { loginError.textContent = error.message; }
}
loginButton.onclick = () => authenticateAt('/api/login');
registerButton.onclick = () => authenticateAt('/api/register');
api('/api/session').then(enterShell).catch(() => {});
form.onsubmit = async event => {
  event.preventDefault();
  const command = cmd.value.trim();
  if (!command) return;
  out.textContent += `\n> ${command}\n`;
  scrollBottom();
  cmd.value = '';
  try {
    const result = await api('/api/command', {command});
    out.textContent += JSON.stringify(result, null, 2) + '\\n';
  } catch (error) { out.textContent += `ERRORE: ${error.message}\n`; }
  scrollBottom();
};
</script>
</html>
"""


def catalog_list(config):
    context = ssl.create_default_context(cafile=config["catalog_ca"])
    with socket.create_connection(
        (config["catalog_host"], config["catalog_port"])
    ) as raw:
        with context.wrap_socket(raw, server_hostname=config["catalog_host"]) as secure:
            stream = secure.makefile("rwb")
            rpc(stream, 1, "auth", {"token": config["catalog_token"]})
            return rpc(stream, 2, "list")


def parse_amount(value):
    units = {"K": 1024, "M": 1024 ** 2, "G": 1024 ** 3}
    text = value.upper()
    multiplier = units.get(text[-1], 1)
    number = text[:-1] if multiplier != 1 else text
    amount = int(number) * multiplier
    if amount <= 0:
        raise ValueError("dimensione non positiva")
    return amount


def resource_call(config, resource, method, params=None):
    connector = resource["connector"]
    if connector.get("protocol") == "mirror-agent-http/0":
        request = urllib.request.Request(
            "http://{}:{}/rpc".format(connector["host"], connector["port"]),
            data=json.dumps({"method": method, "params": params or {}}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                result = json.loads(response.read())
        except urllib.error.HTTPError as error:
            result = json.loads(error.read())
        if not result.get("ok"):
            raise RuntimeError(result.get("error", "errore agente"))
        return result["result"]
    token = config["resource_tokens"].get(resource["resource_id"])
    if not token:
        raise PermissionError("credenziale locale mancante per " + resource["resource_id"])
    context = ssl.create_default_context(cafile=config["catalog_ca"])
    with socket.create_connection((connector["host"], connector["port"])) as raw:
        with context.wrap_socket(raw, server_hostname=config["catalog_host"]) as secure:
            stream = secure.makefile("rwb")
            rpc(stream, 1, "auth", {"token": token})
            return rpc(stream, 2, method, params)


def open_state(config):
    db = sqlite3.connect(config["state"])
    db.row_factory = sqlite3.Row
    db.execute(
        "CREATE TABLE IF NOT EXISTS allocations ("
        "allocation_id TEXT PRIMARY KEY, resource_id TEXT NOT NULL, "
        "kind TEXT NOT NULL, payload TEXT NOT NULL)"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS announced_nodes ("
        "node_id TEXT PRIMARY KEY, payload TEXT NOT NULL, updated_at INTEGER NOT NULL)"
    )
    return db


def remember(config, resource_id, kind, result):
    with open_state(config) as db:
        db.execute(
            "INSERT OR REPLACE INTO allocations VALUES (?, ?, ?, ?)",
            (result["allocation_id"], resource_id, kind, json.dumps(result)),
        )


def known_allocations(config):
    with open_state(config) as db:
        rows = db.execute(
            "SELECT allocation_id, resource_id, kind, payload FROM allocations "
            "ORDER BY rowid"
        ).fetchall()
    return [
        {
            "allocation_id": row["allocation_id"],
            "resource_id": row["resource_id"],
            "kind": row["kind"],
            "details": json.loads(row["payload"]),
        }
        for row in rows
    ]


def remember_node(config, descriptor):
    node_id = descriptor.get("node_id")
    resources = descriptor.get("resources")
    if not isinstance(node_id, str) or not node_id:
        raise ValueError("node_id mancante")
    if not isinstance(resources, list):
        raise ValueError("resources deve essere una lista")
    with open_state(config) as db:
        db.execute(
            "INSERT OR REPLACE INTO announced_nodes VALUES (?, ?, ?)",
            (node_id, json.dumps(descriptor), int(time.time())),
        )
    return {"accepted": True, "node_id": node_id}


def announced_resources(config):
    with open_state(config) as db:
        rows = db.execute(
            "SELECT node_id, payload, updated_at FROM announced_nodes ORDER BY node_id"
        ).fetchall()
    results = []
    current_time = int(time.time())
    stale_seconds = config.get("agent_stale_seconds", 90)
    for row in rows:
        descriptor = json.loads(row["payload"])
        for resource in descriptor["resources"]:
            item = dict(resource)
            item["node_id"] = row["node_id"]
            item["source"] = "agent"
            item["catalog_status"] = (
                "online"
                if current_time - row["updated_at"] <= stale_seconds
                else "stale"
            )
            item["observed_at"] = row["updated_at"]
            results.append(item)
    return results


def select_resource(resources, kind):
    candidates = sorted(
        resources,
        key=lambda item: (
            item.get("catalog_status") != "online",
            not (item.get("source") == "agent" and item.get("visibility") == "private"),
        ),
    )
    for resource in candidates:
        properties = resource.get("properties", {})
        if kind == "block" and (
            resource.get("type") == "block"
            and resource.get("catalog_status") == "online"
            and resource.get("allocatable", True)
        ):
            return resource
        if kind == "vcpu" and (
            resource.get("type") in ("compute", "vcpu")
            and resource.get("catalog_status") == "online"
            and resource.get("allocatable", True)
        ):
            return resource
    raise RuntimeError("nessuna risorsa " + kind + " disponibile")


def block_candidates(resources):
    return [
        resource for resource in sorted(
            resources,
            key=lambda item: (
                item.get("catalog_status") != "online",
                not (item.get("source") == "agent" and item.get("visibility") == "private"),
            ),
        )
        if resource.get("type") == "block"
        and resource.get("catalog_status") == "online"
        and resource.get("allocatable", True)
    ]


def failure_domain(resource):
    return resource.get("failure_domain") or resource.get("node_id") or \
        resource["resource_id"].split("/", 1)[0]


def allocation_targets(allocation):
    replicas = allocation["details"].get("replicas")
    if replicas:
        return replicas
    return [{
        "allocation_id": allocation["allocation_id"],
        "resource_id": allocation["resource_id"],
    }]


def billing_record(resource, allocated_bytes):
    tariff = resource.get("tariff", {})
    return {
        "allocated_bytes": allocated_bytes,
        "price_um_per_mib_second": tariff.get("price_um_per_mib_second", 0),
    }


def usage_charge(details):
    billing = details.get("billing")
    if not billing:
        return 0
    seconds = max(1, int(time.time()) - billing["started_at"])
    total = 0
    for item in billing["resources"]:
        rate = item["price_um_per_mib_second"]
        if rate:
            numerator = item["allocated_bytes"] * seconds * rate
            total += max(1, (numerator + MIB - 1) // MIB)
    return total


def execute(
    command, config, list_resources=catalog_list, call_resource=resource_call,
    user=None,
):
    if command.startswith("."):
        if not user:
            raise PermissionError("login richiesto")
        console_context = None
        if all(key in config for key in (
            "catalog_ca", "catalog_host", "catalog_port", "catalog_token",
            "state",
        )):
            try:
                resources = list_resources(config)
                resources["resources"].extend(announced_resources(config))
                console_context = {"resources": resources}
            except Exception as error:
                console_context = {"resources_error": str(error)}
        if command.strip().lower() == ".safem":
            return ask_codex(
                "", config, user, safem=True,
                console_context=console_context,
            )
        return ask_codex(
            command[1:], config, user,
            console_context=console_context,
        )
    words = command.split()
    if not words:
        raise ValueError("comando vuoto")
    if words == ["help"]:
        return {
            "commands": {
                "help": "mostra i comandi disponibili",
                "resources": "elenca le risorse pubblicate dal catalogo",
                "alloc block DIMENSIONE": "alloca un blocco",
                "alloc_safe block DIMENSIONE": "alloca due repliche su nodi distinti",
                "alloc vcpu NUMERO": "prenota slot di esecuzione",
                "allocations": "mostra le allocazioni conosciute",
                "release ID": "rilascia un'allocazione",
                "write ID TESTO": "scrive testo all'inizio di un blocco",
                "read ID [BYTE]": "legge l'inizio di un blocco",
                "run ID [ARGOMENTI]": "esegue come Python il programma nel blocco",
                "balance": "mostra il saldo in M",
                "transactions": "mostra gli ultimi movimenti",
                ".FRASE": "parla con l'assistente MIRROR",
                ".safem": "risveglia manualmente SAFEM",
            }
        }
    if words == ["resources"]:
        result = list_resources(config)
        result["resources"].extend(announced_resources(config))
        return result
    if words == ["balance"]:
        if not user:
            raise PermissionError("login richiesto")
        amount = portal_balance(config["portal_db"], user["user_id"])
        return {"balance_um": amount, "balance_M": amount / MICRO_M}
    if words == ["transactions"]:
        if not user:
            raise PermissionError("login richiesto")
        return {
            "transactions": portal_transactions(
                config["portal_db"], user["user_id"]
            )
        }
    if words == ["allocations"]:
        return {"allocations": known_allocations(config)}
    if len(words) == 3 and words[0] == "alloc" and words[1] in (
        "block", "vcpu"
    ):
        kind = words[1]
        resources = list_resources(config)["resources"]
        resources.extend(announced_resources(config))
        resource = select_resource(resources, kind)
        if kind == "vcpu":
            result = call_resource(
                config, resource, "alloc", {"slots": int(words[2])}
            )
        else:
            quote = call_resource(
                config, resource, "quote", {"requested_bytes": parse_amount(words[2])}
            )
            result = call_resource(
                config,
                resource,
                "alloc",
                {"quote_id": quote["quote_id"], "idempotency_key": str(uuid.uuid4())},
            )
            if user:
                result["billing"] = {
                    "user_id": user["user_id"],
                    "started_at": int(time.time()),
                    "resources": [billing_record(resource, result["allocated_bytes"])],
                }
        remember(config, resource["resource_id"], kind, result)
        return result
    if len(words) == 3 and words[:2] == ["alloc_safe", "block"]:
        resources = list_resources(config)["resources"]
        resources.extend(announced_resources(config))
        selected = []
        domains = set()
        for resource in block_candidates(resources):
            domain = failure_domain(resource)
            if domain not in domains:
                selected.append(resource)
                domains.add(domain)
            if len(selected) == 2:
                break
        if len(selected) != 2:
            raise RuntimeError("servono due blocchi su nodi distinti")
        requested_bytes = parse_amount(words[2])
        replicas = []
        try:
            for resource in selected:
                quote = call_resource(
                    config, resource, "quote", {"requested_bytes": requested_bytes}
                )
                result = call_resource(
                    config, resource, "alloc",
                    {"quote_id": quote["quote_id"], "idempotency_key": str(uuid.uuid4())},
                )
                replicas.append({
                    "allocation_id": result["allocation_id"],
                    "resource_id": resource["resource_id"],
                    "failure_domain": failure_domain(resource),
                    "allocated_bytes": result["allocated_bytes"],
                    "price_um_per_mib_second": resource.get("tariff", {}).get(
                        "price_um_per_mib_second", 0
                    ),
                })
        except Exception:
            for replica in replicas:
                resource = next(
                    item for item in resources
                    if item["resource_id"] == replica["resource_id"]
                )
                try:
                    call_resource(
                        config, resource, "release",
                        {"allocation_id": replica["allocation_id"]},
                    )
                except Exception:
                    pass
            raise
        result = {
            "allocation_id": str(uuid.uuid4()),
            "allocated_bytes": requested_bytes,
            "state": "healthy",
            "replicas": replicas,
        }
        if user:
            result["billing"] = {
                "user_id": user["user_id"],
                "started_at": int(time.time()),
                "resources": [{
                    "allocated_bytes": item["allocated_bytes"],
                    "price_um_per_mib_second": item["price_um_per_mib_second"],
                } for item in replicas],
            }
        remember(config, "logical", "safe_block", result)
        return result
    if len(words) == 2 and words[0] == "release":
        matches = [
            item for item in known_allocations(config)
            if item["allocation_id"] == words[1]
        ]
        if not matches:
            raise ValueError("allocazione sconosciuta")
        billing = matches[0]["details"].get("billing")
        if billing and (not user or billing["user_id"] != user["user_id"]):
            raise PermissionError("allocazione appartenente a un altro utente")
        resources = list_resources(config)["resources"]
        resources.extend(announced_resources(config))
        released = []
        for target in allocation_targets(matches[0]):
            resource = next(
                item for item in resources
                if item["resource_id"] == target["resource_id"]
            )
            released.append(call_resource(
                config, resource, "release",
                {"allocation_id": target["allocation_id"]},
            ))
        result = {"allocation_id": words[1], "state": "released", "replicas": released}
        charge_um = usage_charge(matches[0]["details"])
        if charge_um:
            portal_charge(
                config["portal_db"], billing["user_id"], charge_um, words[1]
            )
        result["charge_um"] = charge_um
        result["charge_M"] = charge_um / MICRO_M
        with open_state(config) as db:
            db.execute("DELETE FROM allocations WHERE allocation_id = ?", (words[1],))
        return result
    if len(words) >= 2 and words[0] in ("read", "write"):
        matches = [
            item for item in known_allocations(config)
            if item["allocation_id"] == words[1]
        ]
        if not matches:
            raise ValueError("allocazione sconosciuta")
        resources = list_resources(config)["resources"]
        resources.extend(announced_resources(config))
        if words[0] == "write":
            parts = command.split(None, 2)
            if len(parts) != 3:
                raise ValueError("serve il testo da scrivere")
            results = []
            for target in allocation_targets(matches[0]):
                resource = next(
                    item for item in resources
                    if item["resource_id"] == target["resource_id"]
                )
                results.append(call_resource(
                    config, resource, "write",
                    {
                        "allocation_id": target["allocation_id"],
                        "offset": 0,
                        "data": base64.b64encode(parts[2].encode("utf-8")).decode("ascii"),
                    },
                ))
            return {"allocation_id": words[1], "replicas": results}
        length = int(words[2]) if len(words) == 3 else 4096
        last_error = None
        for target in allocation_targets(matches[0]):
            resource = next(
                item for item in resources
                if item["resource_id"] == target["resource_id"]
            )
            try:
                result = call_resource(
                    config, resource, "read",
                    {"allocation_id": target["allocation_id"], "offset": 0, "length": length},
                )
                break
            except Exception as error:
                last_error = error
        else:
            raise last_error
        result["text"] = base64.b64decode(result["data"]).decode("utf-8", "replace")
        return result
    if len(words) >= 2 and words[0] == "run":
        matches = [
            item for item in known_allocations(config)
            if item["allocation_id"] == words[1]
        ]
        if not matches:
            raise ValueError("allocazione sconosciuta")
        resources = list_resources(config)["resources"]
        resources.extend(announced_resources(config))
        last_error = None
        for target in allocation_targets(matches[0]):
            resource = next(
                item for item in resources
                if item["resource_id"] == target["resource_id"]
            )
            try:
                return call_resource(
                    config, resource, "run",
                    {"allocation_id": target["allocation_id"], "args": words[2:], "timeout": 60},
                )
            except Exception as error:
                last_error = error
        raise last_error
    raise ValueError("comando sconosciuto: " + words[0])


def make_handler(config):
    class Handler(BaseHTTPRequestHandler):
        def send_json(self, status, response, cookie=None):
            payload = json.dumps(response).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            if cookie:
                self.send_header("Set-Cookie", cookie)
            self.end_headers()
            self.wfile.write(payload)

        def current_user(self):
            cookie = SimpleCookie(self.headers.get("Cookie", ""))
            value = cookie.get("mirror_session")
            return session_user(
                config["portal_db"], value.value if value else None
            )

        def do_GET(self):
            path = urlsplit(self.path).path
            if path == "/api/session":
                user = self.current_user()
                if user:
                    self.send_json(200, {"ok": True, "result": user})
                else:
                    self.send_json(401, {"ok": False, "error": "login richiesto"})
                return
            if path != "/":
                self.send_error(404)
                return
            payload = PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_POST(self):
            path = urlsplit(self.path).path
            if path not in (
                "/api/command", "/api/login", "/api/register", "/api/logout",
                "/mirror/announce",
            ):
                self.send_error(404)
                return
            cookie = None
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length > 65536:
                    raise ValueError("richiesta troppo grande")
                request = json.loads(self.rfile.read(length))
                if path == "/mirror/announce":
                    result = remember_node(config, request)
                elif path in ("/api/login", "/api/register"):
                    if path == "/api/register":
                        user = register(
                            config["portal_db"], request.get("username"),
                            request.get("password"),
                        )
                    else:
                        user = authenticate(
                            config["portal_db"], request.get("username"),
                            request.get("password"),
                        )
                        if not user:
                            raise PermissionError("credenziali errate")
                    session_id = create_session(config["portal_db"], user["user_id"])
                    result = {"user_id": user["user_id"], "username": user["username"]}
                    cookie = (
                        "mirror_session=" + session_id
                        + "; Path=/; HttpOnly; SameSite=Strict; Max-Age=86400"
                    )
                elif path == "/api/logout":
                    session_cookie = SimpleCookie(
                        self.headers.get("Cookie", "")
                    ).get("mirror_session")
                    if session_cookie:
                        delete_session(config["portal_db"], session_cookie.value)
                    result = {"logged_out": True}
                    cookie = "mirror_session=; Path=/; HttpOnly; Max-Age=0"
                else:
                    user = self.current_user()
                    if not user:
                        raise PermissionError("login richiesto")
                    command = request.get("command", "")
                    try:
                        result = execute(command, config, user=user)
                    except Exception as error:
                        if not command.startswith("."):
                            remember_console_event(
                                config, user["user_id"], command,
                                "errore", {"error": str(error)},
                            )
                        raise
                    if not command.startswith("."):
                        remember_console_event(
                            config, user["user_id"], command,
                            "riuscito", result,
                        )
                response = {"ok": True, "result": result}
                status = 200
            except Exception as error:
                response = {"ok": False, "error": str(error)}
                status = 400
            self.send_json(status, response, cookie)

        def log_message(self, _format, *_args):
            pass

    return Handler


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--catalog-host", default="127.0.0.1")
    parser.add_argument("--catalog-port", type=int, default=7443)
    parser.add_argument("--catalog-ca", required=True)
    parser.add_argument("--catalog-token", required=True)
    parser.add_argument("--node-config", required=True)
    parser.add_argument("--state", required=True)
    parser.add_argument("--portal-db-config", required=True)
    args = parser.parse_args()
    config = vars(args)
    with open(args.portal_db_config, encoding="utf-8") as source:
        config["portal_db"] = json.load(source)
    with open(args.node_config, encoding="utf-8") as source:
        node = json.load(source)
    config["resource_tokens"] = {
        item["resource_id"]: item["auth_token"]
        for item in node.get("resources", []) + node.get("compute", [])
        if item.get("enabled", False)
    }
    server = ThreadingHTTPServer((args.host, args.port), make_handler(config))
    print("MIRROR web-shell su http://{}:{}/".format(args.host, args.port))
    server.serve_forever()


if __name__ == "__main__":
    main()
