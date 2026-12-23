#!/usr/bin/env python3
"""Identità e ledger del primo portale MIRROR su MariaDB."""

import argparse
import hashlib
import hmac
import json
import os
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pymysql


MICRO_M = 1_000_000
TRIAL_CREDIT_M = 1000


def load_config(path):
    with open(path, encoding="utf-8") as source:
        return json.load(source)


def connect(config):
    arguments = dict(
        user=config["user"],
        password=config["password"],
        database=config["database"],
        charset="utf8mb4",
        autocommit=False,
        cursorclass=pymysql.cursors.DictCursor,
    )
    if config.get("unix_socket"):
        arguments["unix_socket"] = config["unix_socket"]
    else:
        arguments["host"] = config.get("host", "127.0.0.1")
        arguments["port"] = config.get("port", 3306)
    return pymysql.connect(**arguments)


def password_digest(password, salt):
    if not isinstance(password, str) or len(password) < 8:
        raise ValueError("la password deve contenere almeno 8 caratteri")
    return hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=2 ** 14, r=8, p=1, dklen=64
    )


def register(config, username, password):
    if not isinstance(username, str) or not 3 <= len(username) <= 190:
        raise ValueError("username non valido")
    salt = secrets.token_bytes(32)
    digest = password_digest(password, salt)
    db = connect(config)
    try:
        with db.cursor() as cursor:
            cursor.execute("SELECT user_id FROM users WHERE username = %s", (username,))
            if cursor.fetchone():
                raise ValueError("username gia registrato")
            cursor.execute(
                "INSERT INTO users (username, password_salt, password_hash) "
                "VALUES (%s, %s, %s)",
                (username, salt, digest),
            )
            user_id = cursor.lastrowid
            credit = TRIAL_CREDIT_M * MICRO_M
            cursor.execute(
                "INSERT INTO accounts (user_id, balance_um) VALUES (%s, %s)",
                (user_id, credit),
            )
            cursor.execute(
                "INSERT INTO ledger (user_id, amount_um, reason, reference_id) "
                "VALUES (%s, %s, 'trial_credit', 'initial')",
                (user_id, credit),
            )
        db.commit()
        return {"user_id": user_id, "username": username, "balance_um": credit}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def authenticate(config, username, password):
    db = connect(config)
    try:
        with db.cursor() as cursor:
            cursor.execute(
                "SELECT user_id, username, password_salt, password_hash "
                "FROM users WHERE username = %s",
                (username,),
            )
            row = cursor.fetchone()
        if not row:
            return None
        digest = password_digest(password, row["password_salt"])
        if not hmac.compare_digest(digest, row["password_hash"]):
            return None
        return {"user_id": row["user_id"], "username": row["username"]}
    finally:
        db.close()


def balance(config, user_id):
    db = connect(config)
    try:
        with db.cursor() as cursor:
            cursor.execute(
                "SELECT balance_um FROM accounts WHERE user_id = %s", (user_id,)
            )
            row = cursor.fetchone()
        if not row:
            raise ValueError("conto inesistente")
        return row["balance_um"]
    finally:
        db.close()


def charge(config, user_id, amount_um, reference_id, reason="resource_usage"):
    if not isinstance(amount_um, int) or amount_um < 0:
        raise ValueError("importo non valido")
    if reason not in ("resource_usage", "codex_usage"):
        raise ValueError("causale non valida")
    db = connect(config)
    try:
        with db.cursor() as cursor:
            cursor.execute(
                "SELECT amount_um FROM ledger WHERE user_id = %s "
                "AND reason = %s AND reference_id = %s",
                (user_id, reason, reference_id),
            )
            existing = cursor.fetchone()
            if existing:
                return -existing["amount_um"]
            cursor.execute(
                "SELECT balance_um FROM accounts WHERE user_id = %s FOR UPDATE",
                (user_id,),
            )
            account = cursor.fetchone()
            if not account:
                raise ValueError("conto inesistente")
            if account["balance_um"] < amount_um:
                raise RuntimeError("credito insufficiente")
            cursor.execute(
                "UPDATE accounts SET balance_um = balance_um - %s WHERE user_id = %s",
                (amount_um, user_id),
            )
            cursor.execute(
                "INSERT INTO ledger (user_id, amount_um, reason, reference_id) "
                "VALUES (%s, %s, %s, %s)",
                (user_id, -amount_um, reason, reference_id),
            )
        db.commit()
        return amount_um
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def create_session(config, user_id, hours=24):
    session_id = secrets.token_hex(32)
    expires_at = datetime.now(timezone.utc) + timedelta(hours=hours)
    db = connect(config)
    try:
        with db.cursor() as cursor:
            cursor.execute(
                "INSERT INTO sessions (session_id, user_id, expires_at) "
                "VALUES (%s, %s, %s)",
                (session_id, user_id, expires_at.replace(tzinfo=None)),
            )
        db.commit()
        return session_id
    finally:
        db.close()


def session_user(config, session_id):
    if not session_id:
        return None
    db = connect(config)
    try:
        with db.cursor() as cursor:
            cursor.execute(
                "SELECT u.user_id, u.username FROM sessions s "
                "JOIN users u ON u.user_id = s.user_id "
                "WHERE s.session_id = %s AND s.expires_at > CURRENT_TIMESTAMP(6)",
                (session_id,),
            )
            return cursor.fetchone()
    finally:
        db.close()


def delete_session(config, session_id):
    db = connect(config)
    try:
        with db.cursor() as cursor:
            cursor.execute("DELETE FROM sessions WHERE session_id = %s", (session_id,))
        db.commit()
    finally:
        db.close()


def transactions(config, user_id, limit=50):
    db = connect(config)
    try:
        with db.cursor() as cursor:
            cursor.execute(
                "SELECT entry_id, amount_um, reason, reference_id, created_at "
                "FROM ledger WHERE user_id = %s ORDER BY entry_id DESC LIMIT %s",
                (user_id, limit),
            )
            rows = cursor.fetchall()
        for row in rows:
            row["created_at"] = row["created_at"].isoformat()
        return rows
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    subparsers = parser.add_subparsers(dest="command", required=True)
    register_parser = subparsers.add_parser("register")
    register_parser.add_argument("username")
    register_parser.add_argument("password")
    auth_parser = subparsers.add_parser("auth")
    auth_parser.add_argument("username")
    auth_parser.add_argument("password")
    args = parser.parse_args()
    config = load_config(args.config)
    if args.command == "register":
        result = register(config, args.username, args.password)
    else:
        result = authenticate(config, args.username, args.password)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
