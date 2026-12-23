#!/usr/bin/env python3

import argparse
import hashlib
import html
import json
import os
import socket
import sqlite3
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


SERVICE_ID = "document-service"
OBJECT_ID = "doc-1"
WRITER_ID = "admin-agent"
LINEAGE_ID = "local-v0"
RECEIPT_DOMAIN = "web-os/original-receipt/v1"


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")


def title_digest(title):
    return hashlib.sha256(title.encode("utf-8")).hexdigest()


def intent_digest(title, base_version):
    return hashlib.sha256(canonical({
        "service_id": SERVICE_ID,
        "object_id": OBJECT_ID,
        "base_version": base_version,
        "operation": "set-title",
        "title": title,
    })).hexdigest()


class AuthorityStore:
    def __init__(self, path):
        self.path = path
        self.key = self.load_or_create_key(path + ".ed25519")
        public = self.key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )
        self.key_id = "local-" + hashlib.sha256(public).hexdigest()[:16]
        db = self.connect()
        db.execute("PRAGMA journal_mode=WAL")
        db.execute(
            "CREATE TABLE IF NOT EXISTS object_state "
            "(id TEXT PRIMARY KEY, title TEXT NOT NULL, version INTEGER NOT NULL)"
        )
        db.execute(
            "INSERT OR IGNORE INTO object_state VALUES (?, 'Titolo iniziale', 7)",
            (OBJECT_ID,),
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS mutation_receipt "
            "(service_id TEXT NOT NULL, object_id TEXT NOT NULL, writer_id TEXT NOT NULL, "
            "lineage_id TEXT NOT NULL, mutation_id TEXT NOT NULL, intent_digest TEXT NOT NULL, "
            "receipt_json TEXT NOT NULL, PRIMARY KEY "
            "(service_id, object_id, writer_id, lineage_id, mutation_id))"
        )
        db.close()

    @staticmethod
    def load_or_create_key(path):
        if os.path.exists(path):
            with open(path, "rb") as source:
                return Ed25519PrivateKey.from_private_bytes(source.read())
        key = Ed25519PrivateKey.generate()
        raw = key.private_bytes(
            serialization.Encoding.Raw,
            serialization.PrivateFormat.Raw,
            serialization.NoEncryption(),
        )
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "wb") as destination:
            destination.write(raw)
        return key

    def connect(self):
        return sqlite3.connect(self.path, isolation_level=None, timeout=5)

    def state(self):
        db = self.connect()
        row = db.execute(
            "SELECT title, version FROM object_state WHERE id = ?", (OBJECT_ID,)
        ).fetchone()
        db.close()
        return {"title": row[0], "version": row[1]}

    def apply(self, mutation_id, title, base_version):
        db = self.connect()
        db.execute("BEGIN IMMEDIATE")
        try:
            key = (SERVICE_ID, OBJECT_ID, WRITER_ID, LINEAGE_ID, mutation_id)
            digest = intent_digest(title, base_version)
            prior = db.execute(
                "SELECT intent_digest, receipt_json FROM mutation_receipt WHERE "
                "service_id = ? AND object_id = ? AND writer_id = ? AND lineage_id = ? "
                "AND mutation_id = ?",
                key,
            ).fetchone()
            current_title, current_version = db.execute(
                "SELECT title, version FROM object_state WHERE id = ?", (OBJECT_ID,)
            ).fetchone()

            if prior and prior[0] == digest:
                result = self.result(
                    "replay", "idempotency-key", current_title, current_version,
                    json.loads(prior[1])
                )
            elif prior:
                result = self.result(
                    "intent-digest-conflict", "intent-digest", current_title, current_version
                )
            elif base_version != current_version:
                result = self.result(
                    "base-version-conflict", "base-version", current_title, current_version
                )
            else:
                next_version = current_version + 1
                body = {
                    "service_id": SERVICE_ID,
                    "object_id": OBJECT_ID,
                    "writer_id": WRITER_ID,
                    "delegation_lineage_id": LINEAGE_ID,
                    "mutation_id": mutation_id,
                    "intent_digest": digest,
                    "post_version": next_version,
                    "post_digest": title_digest(title),
                }
                unsigned = {"domain": RECEIPT_DOMAIN, "key_id": self.key_id, "body": body}
                receipt = {
                    **unsigned,
                    "signature": self.key.sign(canonical(unsigned)).hex(),
                }
                receipt_json = canonical(receipt).decode("utf-8")
                db.execute(
                    "UPDATE object_state SET title = ?, version = ? WHERE id = ?",
                    (title, next_version, OBJECT_ID),
                )
                db.execute(
                    "INSERT INTO mutation_receipt VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (*key, digest, receipt_json),
                )
                result = self.result("accepted", "atomic-commit", title, next_version, receipt)
            db.execute("COMMIT")
        except Exception:
            db.execute("ROLLBACK")
            raise
        finally:
            db.close()
        return result

    @staticmethod
    def result(code, control, title, version, receipt=None):
        labels = {
            "accepted": ("Applicata", "La modifica è stata salvata una volta."),
            "replay": ("Già applicata", "Il tentativo precedente era riuscito: nessun duplicato."),
            "intent-digest-conflict": (
                "Rifiutata: intento diverso",
                "Lo stesso identificatore è già legato a un contenuto differente.",
            ),
            "base-version-conflict": (
                "Rifiutata: versione superata",
                "L'oggetto è cambiato: rileggi lo stato prima di modificare.",
            ),
        }
        label, explanation = labels[code]
        return {
            "result": code,
            "label": label,
            "explanation": explanation,
            "control": control,
            "current_title": title,
            "current_version": version,
            "receipt": receipt,
        }


def page(state):
    return f"""<!doctype html>
<html lang="it"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>WEB_OS V0 — autorità locale</title>
<style>
body{{font:16px system-ui;max-width:760px;margin:3rem auto;padding:0 1rem;background:#11151b;color:#e8edf2}}
main{{background:#1b222c;padding:1.5rem;border-radius:12px}} label{{display:block;margin:1rem 0}}
input{{width:100%;box-sizing:border-box;padding:.65rem;background:#0e1217;color:#fff;border:1px solid #536274}}
button{{padding:.7rem 1rem;margin-right:.5rem}} #out{{margin-top:1.5rem;padding:1rem;background:#0e1217;white-space:pre-wrap}}
small{{color:#aab8c5}} details{{margin-top:1rem}} code{{word-break:break-all}}
</style></head><body><main><h1>Autorità locale V0</h1>
<p>Stato: versione <strong id="version">{state['version']}</strong>, titolo
<strong id="title">{html.escape(state['title'])}</strong>.</p>
<form id="mutation"><label>Mutation ID<input name="mutation_id" readonly required></label>
<label>Base version<input name="base_version" type="number" value="{state['version']}" required></label>
<label>Nuovo titolo<input name="title" value="Titolo dalla V0" required></label>
<label><input name="drop" type="checkbox" style="width:auto"> Simula risposta persa dopo il commit</label>
<button>Invia</button><button type="button" id="refresh">Rileggi stato</button></form>
<div id="out">Pronto. Per provare il replay, simula la risposta persa e reinvia gli stessi dati.</div>
<details id="technical"><summary>Ricevuta tecnica</summary><code id="receipt">Nessuna</code></details>
<p><small>Writer: {WRITER_ID}; lineage: {LINEAGE_ID}. Nodo autorevole singolo, SQLite locale.</small></p>
<script>
const form=document.querySelector('#mutation'), out=document.querySelector('#out');
const versionNode=document.querySelector('#version'), titleNode=document.querySelector('#title');
const receiptNode=document.querySelector('#receipt'), refreshButton=document.querySelector('#refresh');
const pendingKey='web-os-v0-pending-mutation';
const mutationId=form.elements.mutation_id, baseVersion=form.elements.base_version;
const pending=JSON.parse(sessionStorage.getItem(pendingKey)||'null');
if(pending){{mutationId.value=pending.mutation_id;baseVersion.value=pending.base_version;form.elements.title.value=pending.title;}}
else mutationId.value=crypto.randomUUID();
async function refreshState(){{const r=await fetch('/api/state');const s=await r.json();versionNode.textContent=s.version;titleNode.textContent=s.title;}}
refreshButton.onclick=refreshState;
form.onsubmit=async e=>{{e.preventDefault();try{{
 const intent={{mutation_id:mutationId.value,base_version:baseVersion.value,title:form.elements.title.value}};
 sessionStorage.setItem(pendingKey,JSON.stringify(intent));
 const r=await fetch('/api/mutate',{{method:'POST',body:new URLSearchParams(new FormData(form))}});
 if(!r.ok)throw new Error('esito HTTP non autoritativo');
 const x=await r.json();out.textContent=x.label+'\\n'+x.explanation+'\\nControllo: '+x.control;
 if(!['accepted','replay','intent-digest-conflict','base-version-conflict'].includes(x.result))throw new Error('esito sconosciuto');
 receiptNode.textContent=x.receipt?JSON.stringify(x.receipt,null,2):'Nessuna ricevuta restituita';
 sessionStorage.removeItem(pendingKey);await refreshState();
 baseVersion.value=versionNode.textContent;mutationId.value=crypto.randomUUID();
}}catch(error){{out.textContent='Risposta persa dopo l’invio. Lo stato può essere già cambiato: reinvia gli stessi dati per un retry sicuro.';}}}};
</script></main></body></html>"""


class Handler(BaseHTTPRequestHandler):
    store = None

    def log_message(self, format, *args):
        pass

    def send_bytes(self, status, content_type, payload):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        if self.path == "/api/state":
            payload = json.dumps(self.store.state()).encode("utf-8")
            self.send_bytes(200, "application/json", payload)
        elif self.path == "/":
            self.send_bytes(200, "text/html; charset=utf-8", page(self.store.state()).encode("utf-8"))
        else:
            self.send_error(404)

    def do_POST(self):
        if self.path != "/api/mutate":
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", "0"))
        fields = parse_qs(self.rfile.read(length).decode("utf-8"), keep_blank_values=True)
        result = self.store.apply(
            fields["mutation_id"][0], fields["title"][0], int(fields["base_version"][0])
        )
        if "drop" in fields:
            self.connection.shutdown(socket.SHUT_RDWR)
            self.connection.close()
            return
        payload = json.dumps(result, sort_keys=True).encode("utf-8")
        self.send_bytes(200, "application/json", payload)


def self_test():
    with tempfile.TemporaryDirectory() as directory:
        path = os.path.join(directory, "v0.sqlite")
        store = AuthorityStore(path)
        accepted = store.apply("demo-1", "Titolo dalla V0", 7)
        replay = store.apply("demo-1", "Titolo dalla V0", 7)
        intent_conflict = store.apply("demo-1", "Titolo diverso", 7)
        version_conflict = store.apply("demo-2", "Altro titolo", 7)
        restarted = AuthorityStore(path).apply("demo-1", "Titolo dalla V0", 7)
        assert accepted["result"] == "accepted"
        assert replay["result"] == restarted["result"] == "replay"
        assert replay["receipt"] == accepted["receipt"] == restarted["receipt"]
        assert intent_conflict["result"] == "intent-digest-conflict"
        assert intent_conflict["receipt"] is None
        assert version_conflict["result"] == "base-version-conflict"
        assert version_conflict["receipt"] is None
        print(json.dumps({
            "accepted": accepted["result"],
            "replay_after_restart": restarted["result"],
            "intent_conflict": intent_conflict["result"],
            "version_conflict": version_conflict["result"],
        }, indent=2, sort_keys=True))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--db", default="v0-authority.sqlite")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return
    Handler.store = AuthorityStore(args.db)
    server = ThreadingHTTPServer((args.bind, args.port), Handler)
    print("WEB_OS V0 su http://%s:%d" % server.server_address)
    server.serve_forever()


if __name__ == "__main__":
    main()
