import sqlite3

from fastapi import Request


def get_conn(request: Request) -> sqlite3.Connection:
    return request.app.state.db
