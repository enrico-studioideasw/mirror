#!/usr/bin/env python3
"""Job perft deterministico per il banco distribuito MIRROR."""

import argparse
import json
import time

import chess


def count_nodes(board, depth):
    if depth == 0:
        return 1
    total = 0
    for move in board.legal_moves:
        board.push(move)
        total += count_nodes(board, depth - 1)
        board.pop()
    return total


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("depth", type=int)
    parser.add_argument("--fen", default=chess.STARTING_FEN)
    parser.add_argument("--move")
    parser.add_argument("--line")
    args = parser.parse_args()
    if args.depth < 0:
        raise ValueError("depth deve essere non negativa")
    board = chess.Board(args.fen)
    remaining = args.depth
    moves = []
    if args.line:
        moves = args.line.split(",")
    elif args.move:
        moves = [args.move]
    for move in moves:
        board.push_uci(move)
        remaining -= 1
        if remaining < 0:
            raise ValueError("depth incompatibile con la linea radice")
    started = time.monotonic()
    nodes = count_nodes(board, remaining)
    print(json.dumps({
        "line": moves,
        "depth": args.depth,
        "nodes": nodes,
        "elapsed_seconds": round(time.monotonic() - started, 6),
    }))


if __name__ == "__main__":
    main()
