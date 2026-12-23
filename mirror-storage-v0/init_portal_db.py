#!/usr/bin/env python3
"""Crea database e credenziali locali per il portale MIRROR."""

import argparse
import json
import os
import secrets
from pathlib import Path

import pymysql


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--schema", required=True)
    parser.add_argument("--config", required=True)
    args = parser.parse_args()
    config_path = Path(args.config).resolve()
    if config_path.exists():
        raise RuntimeError("configurazione gia esistente: " + str(config_path))
    password = secrets.token_urlsafe(32)
    root = pymysql.connect(
        unix_socket="/run/mysqld/mysqld.sock", user="root", autocommit=True
    )
    try:
        with root.cursor() as cursor:
            cursor.execute(
                "CREATE DATABASE IF NOT EXISTS mirror_portal "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
            cursor.execute(
                "CREATE USER IF NOT EXISTS 'mirror_portal'@'localhost' "
                "IDENTIFIED BY %s",
                (password,),
            )
            cursor.execute(
                "ALTER USER 'mirror_portal'@'localhost' IDENTIFIED BY %s",
                (password,),
            )
            cursor.execute(
                "GRANT ALL PRIVILEGES ON mirror_portal.* "
                "TO 'mirror_portal'@'localhost'"
            )
    finally:
        root.close()
    schema = Path(args.schema).read_text(encoding="utf-8")
    database = pymysql.connect(
        unix_socket="/run/mysqld/mysqld.sock",
        user="mirror_portal", password=password,
        database="mirror_portal", autocommit=True,
    )
    try:
        with database.cursor() as cursor:
            for statement in schema.split(";"):
                if statement.strip():
                    cursor.execute(statement)
    finally:
        database.close()
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(
        json.dumps(
            {
                "unix_socket": "/run/mysqld/mysqld.sock",
                "user": "mirror_portal", "password": password,
                "database": "mirror_portal",
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    os.chmod(config_path, 0o600)
    print("Database MIRROR inizializzato")


if __name__ == "__main__":
    main()
