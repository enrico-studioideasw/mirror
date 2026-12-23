#!/usr/bin/env python3
"""Albero SQL minimale della conoscenza comune e privata MIRROR."""

import json
import re

from portal_db import connect


MEMORY_LINE = re.compile(r"^__MIRROR_REMEMBER__:\s*(\{.*\})\s*$")
DEFAULT_GLOBAL = {
    "identita": "L'identita delimita utente, dati e autorizzazioni.",
    "blocco": "Un blocco e' stato indirizzabile con capacita', persistenza e costo dichiarati.",
    "vcpu": "Una vCPU e' una quota misurabile di capacita' di esecuzione.",
    "servizio": "Un servizio e' una funzione pubblicata con contratto e costo.",
    "M": "M e' credito interno di contabilizzazione; non e' una criptovaluta.",
    "SAFEM": "SAFEM risveglia l'assistente soltanto per un passo concreto gia autorizzato.",
}


def initialize(config):
    db = connect(config)
    try:
        with db.cursor() as cursor:
            cursor.execute(
                "SELECT node_id FROM knowledge_roots "
                "WHERE owner_user_id IS NULL ORDER BY root_id LIMIT 1"
            )
            row = cursor.fetchone()
            if row:
                db.commit()
                return row["node_id"]
            cursor.execute(
                "INSERT INTO knowledge_nodes (body) VALUES (%s)",
                ("Conoscenza comune MIRROR",),
            )
            root_id = cursor.lastrowid
            cursor.execute(
                "INSERT INTO knowledge_roots (owner_user_id, node_id) "
                "VALUES (NULL, %s)", (root_id,),
            )
            for reason, body in DEFAULT_GLOBAL.items():
                cursor.execute(
                    "INSERT INTO knowledge_nodes (body) VALUES (%s)", (body,),
                )
                cursor.execute(
                    "INSERT INTO knowledge_edges "
                    "(parent_node_id, reason, child_node_id) VALUES (%s, %s, %s)",
                    (root_id, reason, cursor.lastrowid),
                )
        db.commit()
        return root_id
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _user_root(cursor, user_id, global_root):
    cursor.execute(
        "SELECT node_id FROM knowledge_roots WHERE owner_user_id = %s",
        (user_id,),
    )
    row = cursor.fetchone()
    if row:
        return row["node_id"]
    cursor.execute(
        "INSERT INTO knowledge_nodes (owner_user_id, base_node_id, body) "
        "VALUES (%s, %s, %s)",
        (user_id, global_root, "Conoscenza privata dell'utente"),
    )
    root_id = cursor.lastrowid
    cursor.execute(
        "INSERT INTO knowledge_roots (owner_user_id, node_id) VALUES (%s, %s)",
        (user_id, root_id),
    )
    return root_id


def _node(cursor, node_id, user_id):
    cursor.execute(
        "SELECT node_id, owner_user_id, base_node_id, body "
        "FROM knowledge_nodes WHERE node_id = %s AND "
        "(owner_user_id IS NULL OR owner_user_id = %s)",
        (node_id, user_id),
    )
    row = cursor.fetchone()
    if not row:
        raise PermissionError("nodo di conoscenza non accessibile")
    return row


def _edges(cursor, node_id):
    cursor.execute(
        "SELECT reason, child_node_id FROM knowledge_edges "
        "WHERE parent_node_id = %s ORDER BY reason", (node_id,),
    )
    return {row["reason"]: row["child_node_id"] for row in cursor.fetchall()}


def _effective_edges(cursor, node):
    inherited = {}
    if node["base_node_id"] is not None:
        inherited = _edges(cursor, node["base_node_id"])
    inherited.update(_edges(cursor, node["node_id"]))
    return inherited


def render(config, user_id, max_depth=8, max_nodes=100):
    global_root = initialize(config)
    db = connect(config)
    try:
        with db.cursor() as cursor:
            root_id = _user_root(cursor, user_id, global_root)
            db.commit()
            lines = []
            seen = set()

            def visit(node_id, path, depth):
                if depth > max_depth or len(seen) >= max_nodes or node_id in seen:
                    return
                seen.add(node_id)
                node = _node(cursor, node_id, user_id)
                if path:
                    lines.append("{}: {}".format(" -> ".join(path), node["body"]))
                for reason, child_id in _effective_edges(cursor, node).items():
                    visit(child_id, path + [reason], depth + 1)

            visit(root_id, [], 0)
        return "\n".join(lines)
    finally:
        db.close()


def remember(config, user_id, path, body):
    if not isinstance(path, list) or not 1 <= len(path) <= 8:
        raise ValueError("percorso conoscenza non valido")
    if not isinstance(body, str) or not body.strip() or len(body) > 10000:
        raise ValueError("testo conoscenza non valido")
    reasons = []
    for reason in path:
        if not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 190:
            raise ValueError("motivo conoscenza non valido")
        reasons.append(reason.strip())
    global_root = initialize(config)
    db = connect(config)
    try:
        with db.cursor() as cursor:
            current_id = _user_root(cursor, user_id, global_root)
            for reason in reasons:
                current = _node(cursor, current_id, user_id)
                private_edges = _edges(cursor, current_id)
                if reason in private_edges:
                    current_id = private_edges[reason]
                    continue
                base_child = None
                if current["base_node_id"] is not None:
                    base_child = _edges(cursor, current["base_node_id"]).get(reason)
                base_body = ""
                if base_child is not None:
                    base_body = _node(cursor, base_child, user_id)["body"]
                cursor.execute(
                    "INSERT INTO knowledge_nodes "
                    "(owner_user_id, base_node_id, body) VALUES (%s, %s, %s)",
                    (user_id, base_child, base_body),
                )
                child_id = cursor.lastrowid
                cursor.execute(
                    "INSERT INTO knowledge_edges "
                    "(parent_node_id, reason, child_node_id) VALUES (%s, %s, %s)",
                    (current_id, reason, child_id),
                )
                current_id = child_id
            cursor.execute(
                "UPDATE knowledge_nodes SET body = %s "
                "WHERE node_id = %s AND owner_user_id = %s",
                (body.strip(), current_id, user_id),
            )
            if cursor.rowcount != 1:
                raise PermissionError("aggiornamento conoscenza non autorizzato")
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def extract_updates(answer):
    visible = []
    updates = []
    for line in answer.splitlines():
        match = MEMORY_LINE.match(line.strip())
        if not match:
            visible.append(line)
            continue
        item = json.loads(match.group(1))
        updates.append((item.get("path"), item.get("text")))
        if len(updates) > 4:
            raise ValueError("troppi aggiornamenti di conoscenza")
    return "\n".join(visible).strip(), updates
