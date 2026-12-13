from app.db.url import asyncpg_url


def test_local_url_is_unchanged() -> None:
    url, args = asyncpg_url("postgresql+asyncpg://trait:trait@localhost:5433/traitclash")
    assert url == "postgresql+asyncpg://trait:trait@localhost:5433/traitclash"
    assert args == {}


def test_neon_direct_url_as_pasted() -> None:
    url, args = asyncpg_url(
        "postgresql://u:p@ep-cool-1.eu-central-1.aws.neon.tech/neondb"
        "?sslmode=require&channel_binding=require"
    )
    assert url == "postgresql+asyncpg://u:p@ep-cool-1.eu-central-1.aws.neon.tech/neondb"
    assert args == {"ssl": "require"}


def test_neon_pooler_disables_statement_caches() -> None:
    url, args = asyncpg_url(
        "postgresql://u:p@ep-cool-1-pooler.eu-central-1.aws.neon.tech/neondb?sslmode=require"
    )
    assert url.endswith("/neondb?prepared_statement_cache_size=0")
    assert args == {"ssl": "require", "statement_cache_size": 0}


def test_postgres_scheme_alias_and_special_password() -> None:
    url, _ = asyncpg_url("postgres://u:p%40ss@host:5432/db")
    assert url == "postgresql+asyncpg://u:p%40ss@host:5432/db"


def test_sslmode_disable_means_no_ssl() -> None:
    _, args = asyncpg_url("postgresql://u:p@host/db?sslmode=disable")
    assert args == {}
