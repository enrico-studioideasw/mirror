#!/usr/bin/env python3
"""Primo ponte minimale fra la web-shell MIRROR e Codex."""

import json
import os
import secrets
import shutil
import sqlite3
import subprocess
import tempfile
from datetime import datetime

from knowledge_db import extract_updates, remember as remember_knowledge, render
from portal_db import charge


DEFAULT_CODEX_RATES_UM = {
    "input": 700,
    "cached_input": 70,
    "cache_write_input": 900,
    "output": 3500,
}


def _open_state(config):
    db = sqlite3.connect(config["state"])
    db.row_factory = sqlite3.Row
    db.execute(
        "CREATE TABLE IF NOT EXISTS codex_threads ("
        "user_id INTEGER PRIMARY KEY, thread_id TEXT NOT NULL)"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS codex_console_events ("
        "event_id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "user_id INTEGER NOT NULL, occurred_at TEXT NOT NULL, "
        "command_text TEXT NOT NULL, outcome TEXT NOT NULL, "
        "result_summary TEXT NOT NULL, delivered INTEGER NOT NULL DEFAULT 0)"
    )
    return db


def remember_console_event(config, user_id, command, outcome, result):
    summary = json.dumps(result, ensure_ascii=False, default=str)
    with _open_state(config) as db:
        db.execute(
            "INSERT INTO codex_console_events "
            "(user_id, occurred_at, command_text, outcome, result_summary) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                user_id,
                datetime.now().astimezone().isoformat(timespec="seconds"),
                command,
                outcome,
                summary[:4000],
            ),
        )


def _pending_events(config, user_id):
    with _open_state(config) as db:
        return db.execute(
            "SELECT event_id, occurred_at, command_text, outcome, result_summary "
            "FROM codex_console_events WHERE user_id = ? AND delivered = 0 "
            "ORDER BY event_id", (user_id,),
        ).fetchall()


def _mark_delivered(config, event_ids):
    if not event_ids:
        return
    marks = ",".join("?" for _item in event_ids)
    with _open_state(config) as db:
        db.execute(
            "UPDATE codex_console_events SET delivered = 1 "
            "WHERE event_id IN (" + marks + ")", event_ids,
        )


def _workspace(config, user):
    root = config.get("codex_users_root") or os.path.join(
        os.path.dirname(os.path.abspath(config["state"])), "mirror-users"
    )
    workspace = os.path.join(root, str(user["user_id"]))
    if not os.path.isdir(workspace):
        seed = os.path.join(os.path.dirname(__file__), "codex_seed")
        os.makedirs(root, exist_ok=True)
        shutil.copytree(seed, workspace)
    source_link = os.path.join(workspace, "MIRROR")
    if not os.path.lexists(source_link):
        os.symlink(os.path.dirname(__file__), source_link,
                   target_is_directory=True)
    return workspace


def _thread_id(config, user_id):
    with _open_state(config) as db:
        row = db.execute(
            "SELECT thread_id FROM codex_threads WHERE user_id = ?", (user_id,)
        ).fetchone()
    return row["thread_id"] if row else None


def _remember_thread(config, user_id, thread_id):
    with _open_state(config) as db:
        db.execute(
            "INSERT OR REPLACE INTO codex_threads VALUES (?, ?)",
            (user_id, thread_id),
        )


def _started_thread(output):
    for line in output.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("type") == "thread.started":
            return event.get("thread_id")
    return None


def _codex_usage(output):
    usage = None
    for line in output.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("type") == "turn.completed":
            usage = event.get("usage")
    return usage


def _codex_charge_um(usage, config):
    if not usage:
        raise RuntimeError("Codex non ha restituito i contatori token")
    cached = max(0, int(usage.get("cached_input_tokens", 0)))
    cache_write = max(0, int(usage.get("cache_write_input_tokens", 0)))
    input_tokens = max(0, int(usage.get("input_tokens", 0)))
    uncached = max(0, input_tokens - cached - cache_write)
    output = max(0, int(usage.get("output_tokens", 0)))
    rates = {
        name: int(config.get("codex_{}_um_per_token".format(name), default))
        for name, default in DEFAULT_CODEX_RATES_UM.items()
    }
    amount = (
        uncached * rates["input"]
        + cached * rates["cached_input"]
        + cache_write * rates["cache_write_input"]
        + output * rates["output"]
    )
    return max(1, amount), rates


def ask_codex(message, config, user, runner=subprocess.run, safem=False,
              console_context=None):
    """Invia una frase al Codex personale e restituisce la risposta testuale."""
    text = message.strip()
    if not text and not safem:
        raise ValueError("serve una frase dopo il punto")
    workspace = _workspace(config, user)
    thread_id = _thread_id(config, user["user_id"])
    events = _pending_events(config, user["user_id"])
    knowledge = ""
    if events:
        lines = ["Dall'ultimo risveglio, per conoscenza:"]
        for event in events:
            lines.append(
                '- Alle {} l\'utente ha eseguito: "{}". Esito: {}. Risultato: {}'.format(
                    event["occurred_at"], event["command_text"],
                    event["outcome"], event["result_summary"],
                )
            )
        knowledge = "\n".join(lines) + "\n\n"
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    durable_knowledge = ""
    if config.get("portal_db"):
        tree = render(config["portal_db"], user["user_id"])
        durable_knowledge = (
            "Conoscenza SQL effettiva; i rami privati hanno gia precedenza "
            "sui globali:\n" + (tree or "(vuota)") + "\n\n"
            "Se emerge conoscenza durevole dell'utente, aggiungi in fondo una "
            "riga interna nel formato esatto "
            "__MIRROR_REMEMBER__: {\"path\":[\"motivo\"],\"text\":\"testo\"}. "
            "Non usarla per cronaca, dati temporanei o segreti. La riga non "
            "sara mostrata all'utente.\n\n"
        )
    live_context = ""
    if console_context is not None:
        live_context = (
            "Stato MIRROR corrente, letto direttamente dalla console. "
            "Usalo senza chiedere all'utente di eseguire il comando:\n"
            + json.dumps(console_context, ensure_ascii=False, default=str)
            + "\n\n"
        )
    if safem:
        prompt = (
            knowledge + durable_knowledge + live_context + "Alle " + now
            + " hai ricevuto un risveglio SAFEM. "
            "Non e' una richiesta dell'utente. Applica le regole SAFEM del tuo "
            "AGENTS.md e decidi se esiste un passo concreto da continuare."
        )
    else:
        prompt = "{}{}{}Alle {} l'utente {} ha scritto dalla console MIRROR:\n{}".format(
            knowledge, durable_knowledge, live_context, now,
            user["username"], text,
        )
    output_file = tempfile.NamedTemporaryFile(
        prefix="mirror-codex-", suffix=".txt", dir=workspace, delete=False
    )
    output_file.close()
    if thread_id:
        command = [
            "codex", "exec", "--sandbox", "read-only", "resume", "--json",
            "--skip-git-repo-check",
            "-m", config.get("codex_model", "gpt-5.6-luna"),
            "-o", output_file.name, thread_id, prompt,
        ]
    else:
        command = [
            "codex", "exec", "--json", "--color", "never",
            "--skip-git-repo-check", "--sandbox", "read-only",
            "-m", config.get("codex_model", "gpt-5.6-luna"),
            "-C", workspace, "-o", output_file.name, prompt,
        ]
    try:
        result = runner(
            command, cwd=workspace, capture_output=True, text=True,
            timeout=config.get("codex_timeout", 120),
        )
        if result.returncode:
            raise RuntimeError(result.stderr.strip() or "Codex non disponibile")
        with open(output_file.name, encoding="utf-8") as source:
            answer = source.read().strip()
        if not answer:
            raise RuntimeError("Codex non ha prodotto una risposta")
        usage = _codex_usage(result.stdout)
        answer, updates = extract_updates(answer)
        if updates and not config.get("portal_db"):
            raise RuntimeError("conoscenza SQL non configurata")
        for path, body in updates:
            remember_knowledge(
                config["portal_db"], user["user_id"], path, body,
            )
        if not answer:
            answer = "Memoria aggiornata."
        started = _started_thread(result.stdout)
        if started and not thread_id:
            _remember_thread(config, user["user_id"], started)
        billing = None
        if config.get("portal_db"):
            amount_um, rates = _codex_charge_um(usage, config)
            reference = "codex-" + secrets.token_hex(16)
            charge(
                config["portal_db"], user["user_id"], amount_um, reference,
                reason="codex_usage",
            )
            billing = {
                "reference_id": reference,
                "usage": usage,
                "rates_um_per_token": rates,
                "charged_um": amount_um,
                "charged_M": amount_um / 1000000,
            }
        _mark_delivered(config, [event["event_id"] for event in events])
        response = {"codex": answer}
        if billing:
            response["billing"] = billing
        return response
    finally:
        try:
            os.unlink(output_file.name)
        except FileNotFoundError:
            pass

