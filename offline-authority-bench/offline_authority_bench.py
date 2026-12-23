#!/usr/bin/env python3

import hashlib
import json
import os
import socket
import socketserver
import sqlite3
import tempfile
import threading

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


ORIGINAL_RECEIPT_DOMAIN = "web-os/original-receipt/v1"
CURRENT_OBSERVATION_DOMAIN = "web-os/current-observation/v1"


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")


def test_key(byte):
    return Ed25519PrivateKey.from_private_bytes(bytes([byte]) * 32)


def sign_proof(domain, key_id, body, private_key):
    unsigned = {"domain": domain, "key_id": key_id, "body": body}
    return {**unsigned, "signature": private_key.sign(canonical(unsigned)).hex()}


def verify_proof(proof, expected_domain, public_keys, challenge=None):
    if proof["domain"] != expected_domain:
        return False
    if challenge is not None and proof["body"].get("challenge") != challenge:
        return False
    unsigned = {"domain": proof["domain"], "key_id": proof["key_id"], "body": proof["body"]}
    try:
        public_keys[proof["key_id"]].verify(bytes.fromhex(proof["signature"]), canonical(unsigned))
    except (InvalidSignature, KeyError, ValueError):
        return False
    return True


def digest(title):
    return hashlib.sha256(title.encode("utf-8")).hexdigest()


class Service:
    def __init__(self):
        self.title = "Titolo iniziale"
        self.version = 7
        self.authority_epoch = 12
        self.revoked = set()
        self.seen = set()

    def reconcile(self, mutation):
        before_version = self.version
        before_digest = digest(self.title)

        if not mutation["signature_valid"]:
            cause = "tampered"
        elif mutation["capability_id"] in self.revoked:
            cause = "revoked"
        elif mutation["mutation_id"] in self.seen:
            cause = "replay"
        elif mutation["issued_epoch"] != self.authority_epoch:
            cause = "stale-authority"
        else:
            self.title = mutation["title"]
            self.version += 1
            self.seen.add(mutation["mutation_id"])
            cause = "accepted"

        return {
            "scenario_id": mutation["scenario_id"],
            "object_id": "doc-1",
            "base_version": before_version,
            "capability_id": mutation["capability_id"],
            "issued_epoch": mutation["issued_epoch"],
            "observed_epoch": self.authority_epoch,
            "mutation_id": mutation["mutation_id"],
            "sequence": mutation["sequence"],
            "ui_before": "candidate",
            "ui_after": "applied" if cause == "accepted" else "rejected: " + cause,
            "result": cause,
            "post_version": self.version,
            "post_digest": digest(self.title),
            "unchanged": self.version == before_version and digest(self.title) == before_digest,
        }


class PersistentService:
    def __init__(self, path, receipt_key=None):
        self.db = sqlite3.connect(path, isolation_level=None)
        self.receipt_key = receipt_key or test_key(1)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS object_state "
            "(id TEXT PRIMARY KEY, title TEXT NOT NULL, version INTEGER NOT NULL, epoch INTEGER NOT NULL)"
        )
        self.db.execute(
            "INSERT OR IGNORE INTO object_state VALUES ('doc-1', 'Titolo iniziale', 7, 12)"
        )
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS seen "
            "(mutation_id TEXT PRIMARY KEY, result TEXT NOT NULL, "
            "post_version INTEGER NOT NULL, post_digest TEXT NOT NULL)"
        )
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS signed_receipts "
            "(mutation_id TEXT PRIMARY KEY, receipt_json TEXT NOT NULL)"
        )
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS observation_counter "
            "(id INTEGER PRIMARY KEY CHECK (id = 1), value INTEGER NOT NULL)"
        )
        self.db.execute("INSERT OR IGNORE INTO observation_counter VALUES (1, 0)")
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS observation_challenge "
            "(challenge TEXT PRIMARY KEY, service_id TEXT NOT NULL, object_id TEXT NOT NULL, "
            "principal_id TEXT NOT NULL, capability_id TEXT NOT NULL, issued_epoch INTEGER NOT NULL, "
            "observation_sequence INTEGER NOT NULL, used INTEGER NOT NULL DEFAULT 0)"
        )
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS revoked_capability "
            "(capability_id TEXT PRIMARY KEY)"
        )

    def close(self):
        self.db.close()

    def reconcile(self, mutation):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            title, version, epoch = self.db.execute(
                "SELECT title, version, epoch FROM object_state WHERE id = 'doc-1'"
            ).fetchone()
            prior = self.db.execute(
                "SELECT seen.result, seen.post_version, seen.post_digest, signed_receipts.receipt_json "
                "FROM seen LEFT JOIN signed_receipts USING (mutation_id) WHERE seen.mutation_id = ?",
                (mutation["mutation_id"],),
            ).fetchone()

            if prior:
                result = "replay"
                original_version = prior[1]
                original_digest = prior[2]
                original_receipt_json = prior[3]
            elif mutation["issued_epoch"] != epoch:
                result = "stale-authority"
                original_version = None
                original_digest = None
                original_receipt_json = None
            else:
                result = "accepted"
                title = mutation["title"]
                version += 1
                self.db.execute(
                    "UPDATE object_state SET title = ?, version = ? WHERE id = 'doc-1'",
                    (title, version),
                )
                self.db.execute(
                    "INSERT INTO seen VALUES (?, ?, ?, ?)",
                    (mutation["mutation_id"], result, version, digest(title)),
                )
                original_version = version
                original_digest = digest(title)
                receipt = sign_proof(
                    ORIGINAL_RECEIPT_DOMAIN,
                    "receipt-key-1",
                    {
                        "mutation_id": mutation["mutation_id"],
                        "intent_digest": hashlib.sha256(canonical({
                            "object_id": "doc-1",
                            "title": mutation["title"],
                        })).hexdigest(),
                        "post_version": version,
                        "post_digest": original_digest,
                        "commit_time": "2026-12-18T03:30:00Z",
                    },
                    self.receipt_key,
                )
                original_receipt_json = canonical(receipt).decode("utf-8")
                self.db.execute(
                    "INSERT INTO signed_receipts VALUES (?, ?)",
                    (mutation["mutation_id"], original_receipt_json),
                )
            self.db.execute("COMMIT")
        except Exception:
            self.db.execute("ROLLBACK")
            raise

        return {
            "result": result,
            "original_post_version": original_version,
            "original_post_digest": original_digest,
            "original_receipt_json": original_receipt_json,
            "current_version": version,
            "current_digest": digest(title),
        }

    def issue_observation_challenge(
        self, principal_id, capability_id, issued_epoch, object_id="doc-1"
    ):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            sequence = self.db.execute(
                "SELECT value FROM observation_counter WHERE id = 1"
            ).fetchone()[0] + 1
            self.db.execute(
                "UPDATE observation_counter SET value = ? WHERE id = 1", (sequence,)
            )
            fields = {
                "service_id": "document-service",
                "object_id": object_id,
                "principal_id": principal_id,
                "capability_id": capability_id,
                "issued_epoch": issued_epoch,
                "observation_sequence": sequence,
            }
            challenge = hashlib.sha256(canonical(fields)).hexdigest()
            self.db.execute(
                "INSERT INTO observation_challenge "
                "(challenge, service_id, object_id, principal_id, capability_id, issued_epoch, "
                "observation_sequence) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (challenge, *fields.values()),
            )
            self.db.execute("COMMIT")
        except Exception:
            self.db.execute("ROLLBACK")
            raise
        return challenge

    def revoke_capability(self, capability_id):
        self.db.execute(
            "INSERT OR IGNORE INTO revoked_capability VALUES (?)", (capability_id,)
        )

    def current_observation(
        self, challenge, principal_id, capability_id, issued_epoch, private_key, key_id,
        object_id="doc-1"
    ):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            challenge_row = self.db.execute(
                "SELECT service_id, object_id, principal_id, capability_id, issued_epoch, "
                "observation_sequence, used FROM observation_challenge WHERE challenge = ?",
                (challenge,),
            ).fetchone()
            expected = (
                "document-service", object_id, principal_id, capability_id, issued_epoch
            )
            if challenge_row is None or challenge_row[:5] != expected:
                raise ValueError("challenge binding mismatch")
            if challenge_row[6]:
                raise ValueError("challenge already consumed")
            title, version, epoch = self.db.execute(
                "SELECT title, version, epoch FROM object_state WHERE id = ?", (object_id,)
            ).fetchone()
            revoked = self.db.execute(
                "SELECT 1 FROM revoked_capability WHERE capability_id = ?", (capability_id,)
            ).fetchone()
            if revoked or issued_epoch != epoch:
                raise PermissionError("current read authority is revoked or stale")
            proof = sign_proof(
                CURRENT_OBSERVATION_DOMAIN,
                key_id,
                {
                    "service_id": "document-service",
                    "object_id": object_id,
                    "principal_id": principal_id,
                    "capability_id": capability_id,
                    "scope": "read-current",
                    "decision": "allowed",
                    "current_version": version,
                    "current_digest": digest(title),
                    "observed_epoch": epoch,
                    "observation_sequence": challenge_row[5],
                    "observed_time": "2026-12-18T06:31:00Z",
                    "challenge": challenge,
                },
                private_key,
            )
            self.db.execute(
                "UPDATE observation_challenge SET used = 1 WHERE challenge = ?", (challenge,)
            )
            self.db.execute("COMMIT")
        except Exception:
            self.db.execute("ROLLBACK")
            raise
        return proof


def concurrent_request(writer_id, lineage_id, mutation_id, title, base_version=7):
    return {
        "service_id": "document-service",
        "object_id": "doc-1",
        "writer_id": writer_id,
        "delegation_lineage_id": lineage_id,
        "mutation_id": mutation_id,
        "base_version": base_version,
        "operation": "set-title",
        "title": title,
    }


def request_key(request):
    return tuple(request[name] for name in (
        "service_id", "object_id", "writer_id", "delegation_lineage_id", "mutation_id"
    ))


def request_intent_digest(request):
    return hashlib.sha256(canonical({
        "service_id": request["service_id"],
        "object_id": request["object_id"],
        "base_version": request["base_version"],
        "operation": request["operation"],
        "title": request["title"],
    })).hexdigest()


def open_concurrent_db(path):
    db = sqlite3.connect(path, isolation_level=None, timeout=0)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute(
        "CREATE TABLE IF NOT EXISTS concurrent_object "
        "(id TEXT PRIMARY KEY, title TEXT NOT NULL, version INTEGER NOT NULL)"
    )
    db.execute(
        "INSERT OR IGNORE INTO concurrent_object VALUES ('doc-1', 'Titolo iniziale', 7)"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS concurrent_seen "
        "(service_id TEXT NOT NULL, object_id TEXT NOT NULL, writer_id TEXT NOT NULL, "
        "lineage_id TEXT NOT NULL, mutation_id TEXT NOT NULL, intent_digest TEXT NOT NULL, "
        "receipt_json TEXT NOT NULL, PRIMARY KEY "
        "(service_id, object_id, writer_id, lineage_id, mutation_id))"
    )
    return db


def concurrent_snapshot(db, request):
    prior = db.execute(
        "SELECT intent_digest, receipt_json FROM concurrent_seen WHERE "
        "service_id = ? AND object_id = ? AND writer_id = ? AND lineage_id = ? "
        "AND mutation_id = ?",
        request_key(request),
    ).fetchone()
    version = db.execute(
        "SELECT version FROM concurrent_object WHERE id = ?", (request["object_id"],)
    ).fetchone()[0]
    return prior, version


def concurrent_commit_snapshot(db, request, snapshot, receipt_key):
    prior, version = snapshot
    intent_digest = request_intent_digest(request)
    if prior:
        if prior[0] == intent_digest:
            db.execute("COMMIT")
            return {"result": "replay", "control": "idempotency-key", "receipt": prior[1]}
        db.execute("COMMIT")
        return {"result": "intent-digest-conflict", "control": "intent-digest", "receipt": None}
    if request["base_version"] != version:
        db.execute("COMMIT")
        return {"result": "base-version-conflict", "control": "base-version", "receipt": None}

    next_version = version + 1
    receipt = sign_proof(
        ORIGINAL_RECEIPT_DOMAIN,
        "receipt-key-1",
        {
            "service_id": request["service_id"],
            "object_id": request["object_id"],
            "writer_id": request["writer_id"],
            "delegation_lineage_id": request["delegation_lineage_id"],
            "mutation_id": request["mutation_id"],
            "intent_digest": intent_digest,
            "post_version": next_version,
            "post_digest": digest(request["title"]),
            "commit_time": "2026-12-18T09:30:00Z",
        },
        receipt_key,
    )
    receipt_json = canonical(receipt).decode("utf-8")
    changed = db.execute(
        "UPDATE concurrent_object SET title = ?, version = ? WHERE id = ? AND version = ?",
        (request["title"], next_version, request["object_id"], version),
    ).rowcount
    if changed != 1:
        db.execute("ROLLBACK")
        return {"result": "base-version-conflict", "control": "compare-and-swap", "receipt": None}
    db.execute(
        "INSERT INTO concurrent_seen VALUES (?, ?, ?, ?, ?, ?, ?)",
        (*request_key(request), intent_digest, receipt_json),
    )
    db.execute("COMMIT")
    return {"result": "accepted", "control": "atomic-commit", "receipt": receipt_json}


def concurrent_apply(db, request, receipt_key):
    db.execute("BEGIN IMMEDIATE")
    try:
        return concurrent_commit_snapshot(db, request, concurrent_snapshot(db, request), receipt_key)
    except Exception:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise


def run_concurrent_matrix():
    receipt_key = test_key(1)
    matrix = []

    with tempfile.TemporaryDirectory() as directory:
        path = os.path.join(directory, "same-key.sqlite")
        first = open_concurrent_db(path)
        second = open_concurrent_db(path)
        request = concurrent_request("writer-a", "lineage-a", "mutation-a", "Titolo A")
        first.execute("BEGIN DEFERRED")
        second.execute("BEGIN DEFERRED")
        first_snapshot = concurrent_snapshot(first, request)
        second_snapshot = concurrent_snapshot(second, request)
        accepted = concurrent_commit_snapshot(first, request, first_snapshot, receipt_key)
        try:
            concurrent_commit_snapshot(second, request, second_snapshot, receipt_key)
            raise AssertionError("lo snapshot concorrente obsoleto ha committato")
        except sqlite3.OperationalError:
            second.execute("ROLLBACK")
        replay = concurrent_apply(second, request, receipt_key)
        first.close()
        second.close()
        assert accepted["result"] == "accepted"
        assert replay["result"] == "replay"
        assert replay["receipt"] == accepted["receipt"]
        matrix.append({
            "case": "same-key-same-digest",
            "schedule": "both-looked-up-before-first-commit",
            "result": replay["result"],
            "control": replay["control"],
            "busy_retry": True,
            "receipt_inherited": True,
        })

    with tempfile.TemporaryDirectory() as directory:
        path = os.path.join(directory, "different-intent.sqlite")
        db = open_concurrent_db(path)
        winner_request = concurrent_request(
            "writer-a", "lineage-a", "mutation-a", "Titolo A"
        )
        loser_request = concurrent_request(
            "writer-a", "lineage-a", "mutation-a", "Titolo B"
        )
        winner = concurrent_apply(db, winner_request, receipt_key)
        conflict = concurrent_apply(db, loser_request, receipt_key)
        db.close()
        assert winner["result"] == "accepted"
        assert conflict == {
            "result": "intent-digest-conflict", "control": "intent-digest", "receipt": None
        }
        matrix.append({
            "case": "same-key-different-digest",
            "schedule": "winner-committed-response-held",
            **conflict,
            "receipt_inherited": False,
        })

    for case, changed_identity in (
        ("different-writer-same-mutation", {"writer_id": "writer-b"}),
        ("different-lineage-same-mutation", {"delegation_lineage_id": "lineage-b"}),
    ):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, case + ".sqlite")
            db = open_concurrent_db(path)
            winner_request = concurrent_request(
                "writer-a", "lineage-a", "mutation-a", "Titolo A"
            )
            loser_request = dict(winner_request)
            loser_request.update(changed_identity)
            winner = concurrent_apply(db, winner_request, receipt_key)
            conflict = concurrent_apply(db, loser_request, receipt_key)
            db.close()
            assert winner["result"] == "accepted"
            assert conflict == {
                "result": "base-version-conflict", "control": "base-version", "receipt": None
            }
            matrix.append({
                "case": case,
                "schedule": "winner-committed-response-held",
                **conflict,
                "receipt_inherited": False,
            })

    with tempfile.TemporaryDirectory() as directory:
        path = os.path.join(directory, "distinct-key-stale-snapshot.sqlite")
        winner_db = open_concurrent_db(path)
        loser_db = open_concurrent_db(path)
        winner_request = concurrent_request(
            "writer-a", "lineage-a", "mutation-a", "Titolo A"
        )
        loser_request = concurrent_request(
            "writer-b", "lineage-b", "mutation-b", "Titolo B"
        )
        loser_db.execute("BEGIN DEFERRED")
        loser_snapshot = concurrent_snapshot(loser_db, loser_request)
        winner = concurrent_apply(winner_db, winner_request, receipt_key)
        try:
            concurrent_commit_snapshot(loser_db, loser_request, loser_snapshot, receipt_key)
            raise AssertionError("lo snapshot indipendente obsoleto ha committato")
        except sqlite3.OperationalError:
            loser_db.execute("ROLLBACK")
        conflict = concurrent_apply(loser_db, loser_request, receipt_key)
        winner_db.close()
        loser_db.close()
        assert winner["result"] == "accepted"
        assert conflict["result"] == "base-version-conflict"
        matrix.append({
            "case": "different-key-same-base-version",
            "schedule": "loser-looked-up-before-winner-commit",
            **conflict,
            "busy_retry": True,
            "receipt_inherited": False,
        })

    return matrix


class ReconcileHandler(socketserver.StreamRequestHandler):
    def handle(self):
        request = json.loads(self.rfile.readline())
        service = PersistentService(self.server.db_path)
        receipt = service.reconcile(request)
        service.close()
        if not request.get("drop_response"):
            self.wfile.write(json.dumps(receipt).encode("utf-8") + b"\n")


def exchange_once(path, request):
    server = socketserver.TCPServer(("127.0.0.1", 0), ReconcileHandler)
    server.db_path = path
    thread = threading.Thread(target=server.handle_request)
    thread.start()
    try:
        with socket.create_connection(server.server_address, timeout=2) as connection:
            connection.sendall(json.dumps(request).encode("utf-8") + b"\n")
            reply = connection.makefile("rb").readline()
    finally:
        thread.join(timeout=2)
        server.server_close()
    return json.loads(reply) if reply else None


def mutation(scenario, mutation_id="m-1", signature_valid=True):
    return {
        "scenario_id": scenario,
        "capability_id": "cap-9",
        "issued_epoch": 12,
        "mutation_id": mutation_id,
        "sequence": 1,
        "signature_valid": signature_valid,
        "title": "Titolo offline",
    }


def run():
    receipts = []

    revoked = Service()
    revoked.authority_epoch = 13
    revoked.revoked.add("cap-9")
    receipt = revoked.reconcile(mutation("revoked"))
    assert receipt["result"] == "revoked"
    assert receipt["post_version"] == 7 and receipt["unchanged"]
    receipts.append(receipt)

    stale = Service()
    stale.authority_epoch = 13
    receipt = stale.reconcile(mutation("stale-authority"))
    assert receipt["result"] == "stale-authority"
    assert receipt["post_version"] == 7 and receipt["unchanged"]
    receipts.append(receipt)

    tampered = Service()
    receipt = tampered.reconcile(mutation("tampered", signature_valid=False))
    assert receipt["result"] == "tampered"
    assert receipt["post_version"] == 7 and receipt["unchanged"]
    receipts.append(receipt)

    replay = Service()
    first = replay.reconcile(mutation("replay", mutation_id="m-ok"))
    second = replay.reconcile(mutation("replay", mutation_id="m-ok"))
    assert first["result"] == "accepted" and first["post_version"] == 8
    assert second["result"] == "replay"
    assert second["post_version"] == 8 and second["unchanged"]
    receipts.extend((first, second))

    with tempfile.TemporaryDirectory() as directory:
        path = os.path.join(directory, "authority.sqlite")
        persistent = PersistentService(path)
        lost_response = persistent.reconcile(mutation("response-lost", mutation_id="m-lost"))
        assert lost_response["result"] == "accepted" and lost_response["current_version"] == 8
        persistent.close()

        persistent = PersistentService(path)
        retry = persistent.reconcile(mutation("response-lost", mutation_id="m-lost"))
        persistent.close()
        assert retry["result"] == "replay" and retry["current_version"] == 8
        assert retry["original_post_digest"] == lost_response["original_post_digest"]
        receipts.append({"scenario_id": "response-lost-after-restart", **retry})

    with tempfile.TemporaryDirectory() as directory:
        path = os.path.join(directory, "transport.sqlite")
        request = mutation("transport-response-lost", mutation_id="m-wire")
        request["drop_response"] = True
        assert exchange_once(path, request) is None

        request["drop_response"] = False
        retry = exchange_once(path, request)
        assert retry["result"] == "replay" and retry["current_version"] == 8
        receipts.append({"scenario_id": "transport-response-lost", **retry})

    with tempfile.TemporaryDirectory() as directory:
        path = os.path.join(directory, "renewal.sqlite")
        persistent = PersistentService(path)
        original = persistent.reconcile(mutation("before-renewal", mutation_id="m-old"))
        later_mutation = mutation("later-mutation", mutation_id="m-new")
        later_mutation["title"] = "Titolo successivo"
        later = persistent.reconcile(later_mutation)
        persistent.db.execute("UPDATE object_state SET epoch = 13 WHERE id = 'doc-1'")
        renewed_retry = mutation("retry-after-renewal", mutation_id="m-old")
        renewed_retry["issued_epoch"] = 13
        retry = persistent.reconcile(renewed_retry)
        persistent.close()

        assert original["original_post_version"] == 8
        assert later["current_version"] == 9
        assert retry["result"] == "replay"
        assert retry["original_post_version"] == 8
        assert retry["original_post_digest"] == original["original_post_digest"]
        assert retry["current_version"] == 9
        assert retry["current_digest"] == later["current_digest"]
        assert retry["current_digest"] != retry["original_post_digest"]
        receipts.append({"scenario_id": "retry-after-renewal", **retry})

    with tempfile.TemporaryDirectory() as directory:
        path = os.path.join(directory, "signed-proofs.sqlite")
        receipt_key = test_key(1)
        current_key_1 = test_key(2)
        current_key_2 = test_key(3)
        public_keys = {
            "receipt-key-1": receipt_key.public_key(),
            "current-key-1": current_key_1.public_key(),
            "current-key-2": current_key_2.public_key(),
        }
        persistent = PersistentService(path, receipt_key=receipt_key)
        original = persistent.reconcile(mutation("signed-original", mutation_id="m-signed-old"))
        original_json = original["original_receipt_json"]
        original_proof = json.loads(original_json)
        assert verify_proof(original_proof, ORIGINAL_RECEIPT_DOMAIN, public_keys)
        challenge_before_rotation = persistent.issue_observation_challenge(
            "principal-zeno", "cap-9", 12
        )
        observation_before_rotation = persistent.current_observation(
            challenge_before_rotation, "principal-zeno", "cap-9", 12,
            current_key_1, "current-key-1"
        )
        assert verify_proof(
            observation_before_rotation,
            CURRENT_OBSERVATION_DOMAIN,
            public_keys,
            challenge=challenge_before_rotation,
        )
        revocation_window_challenge = persistent.issue_observation_challenge(
            "principal-zeno", "cap-window", 12
        )
        persistent.revoke_capability("cap-window")
        try:
            persistent.current_observation(
                revocation_window_challenge, "principal-zeno", "cap-window", 12,
                current_key_1, "current-key-1"
            )
            raise AssertionError("la revoca fra emissione e consumo non e' stata osservata")
        except PermissionError:
            pass
        assert persistent.reconcile(
            mutation("receipt-after-window-revocation", mutation_id="m-signed-old")
        )["original_receipt_json"] == original_json

        later_mutation = mutation("signed-later", mutation_id="m-signed-new")
        later_mutation["title"] = "Titolo firmato successivo"
        persistent.reconcile(later_mutation)
        persistent.db.execute("UPDATE object_state SET epoch = 13 WHERE id = 'doc-1'")
        persistent.revoke_capability("cap-9")
        retry_request = mutation("signed-retry", mutation_id="m-signed-old")
        retry_request["issued_epoch"] = 13
        retry = persistent.reconcile(retry_request)
        assert retry["original_receipt_json"] == original_json

        revoked_challenge = persistent.issue_observation_challenge(
            "principal-zeno", "cap-9", 12
        )
        try:
            persistent.current_observation(
                revoked_challenge, "principal-zeno", "cap-9", 12,
                current_key_2, "current-key-2"
            )
            raise AssertionError("una capability revocata ha prodotto una osservazione")
        except PermissionError:
            pass
        assert retry["original_receipt_json"] == original_json

        challenge = persistent.issue_observation_challenge(
            "principal-zeno", "cap-10", 13
        )
        for changed_binding in (
            {"principal_id": "principal-fiona"},
            {"object_id": "doc-2"},
            {"capability_id": "cap-11"},
        ):
            arguments = {
                "challenge": challenge,
                "principal_id": "principal-zeno",
                "capability_id": "cap-10",
                "issued_epoch": 13,
                "private_key": current_key_2,
                "key_id": "current-key-2",
            }
            arguments.update(changed_binding)
            try:
                persistent.current_observation(**arguments)
                raise AssertionError("una challenge ha cambiato identita' o oggetto")
            except ValueError:
                pass
        observation = persistent.current_observation(
            challenge, "principal-zeno", "cap-10", 13,
            current_key_2, "current-key-2"
        )
        assert verify_proof(
            observation, CURRENT_OBSERVATION_DOMAIN, public_keys, challenge=challenge
        )
        assert observation_before_rotation["key_id"] != observation["key_id"]
        assert observation_before_rotation["body"]["current_version"] == 8
        assert observation["body"]["current_version"] == 9
        assert observation["body"]["principal_id"] == "principal-zeno"
        assert observation["body"]["capability_id"] == "cap-10"
        assert not verify_proof(observation, ORIGINAL_RECEIPT_DOMAIN, public_keys)
        assert not verify_proof(original_proof, CURRENT_OBSERVATION_DOMAIN, public_keys)
        assert not verify_proof(
            observation, CURRENT_OBSERVATION_DOMAIN, public_keys, challenge="different-challenge"
        )
        tampered_observation = json.loads(json.dumps(observation))
        tampered_observation["body"]["current_version"] = 8
        assert not verify_proof(
            tampered_observation, CURRENT_OBSERVATION_DOMAIN, public_keys, challenge=challenge
        )
        after_observation = mutation("after-observation", mutation_id="m-after-observation")
        after_observation["issued_epoch"] = 13
        after_observation["title"] = "Titolo dopo la fotografia"
        persistent.reconcile(after_observation)
        try:
            persistent.current_observation(
                challenge, "principal-zeno", "cap-10", 13,
                current_key_2, "current-key-2"
            )
            raise AssertionError("una challenge consumata e' stata riusata")
        except ValueError:
            pass
        persistent.close()
        receipts.append({
            "scenario_id": "signed-history-and-fresh-observation",
            "original_domain": original_proof["domain"],
            "original_key_id": original_proof["key_id"],
            "current_domain": observation["domain"],
            "current_key_id": observation["key_id"],
            "challenge": observation["body"]["challenge"],
            "role_substitution_rejected": True,
            "stale_challenge_rejected": True,
            "consumed_challenge_rejected": True,
            "revoked_capability_rejected": True,
            "revocation_between_issue_and_consume_rejected": True,
            "binding_substitution_rejected": True,
            "original_receipt_unchanged_after_rotation": True,
        })

    concurrent_matrix = run_concurrent_matrix()
    assert len(concurrent_matrix) == 5
    receipts.append({
        "scenario_id": "deterministic-concurrent-interleavings",
        "matrix": concurrent_matrix,
    })

    print(json.dumps(receipts, indent=2, sort_keys=True))


if __name__ == "__main__":
    run()
