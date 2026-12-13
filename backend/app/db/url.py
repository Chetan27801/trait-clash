"""Turn the Postgres URL a host gives you into what SQLAlchemy + asyncpg need.

Hosts (Neon, Render, Heroku...) hand out libpq-style URLs such as
    postgresql://user:pw@ep-x.eu-central-1.aws.neon.tech/db?sslmode=require&channel_binding=require
asyncpg doesn't understand `sslmode` or `channel_binding` as URL parameters, and
SQLAlchemy needs the `+asyncpg` driver. This module translates once, for both the
app engine and Alembic, so the env var can be pasted exactly as the host shows it.
"""

from typing import Any

from sqlalchemy.engine import make_url

_SSL_MODES = {"require", "verify-ca", "verify-full"}


def asyncpg_url(raw: str) -> tuple[str, dict[str, Any]]:
    """Return (sqlalchemy_url, connect_args) for create_async_engine."""
    url = make_url(raw)
    if url.drivername in ("postgres", "postgresql", "postgresql+psycopg2"):
        url = url.set(drivername="postgresql+asyncpg")

    query = dict(url.query)
    connect_args: dict[str, Any] = {}

    sslmode = query.pop("sslmode", None)
    query.pop("channel_binding", None)  # libpq-only; asyncpg negotiates SCRAM itself
    if isinstance(sslmode, str) and sslmode in _SSL_MODES:
        connect_args["ssl"] = "require"

    if url.host and "-pooler." in url.host:
        # Neon's pooled endpoint is PgBouncer in transaction mode, which can't keep
        # prepared statements between transactions: turn both caches off.
        connect_args["statement_cache_size"] = 0
        query["prepared_statement_cache_size"] = "0"

    url = url.set(query=query)
    return url.render_as_string(hide_password=False), connect_args
