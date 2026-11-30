from datetime import datetime, timezone, timedelta
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from .config import settings

_engine = None
_factory = None


def engine():
    global _engine, _factory
    if _engine is None:
        _engine = create_async_engine(
            settings().database_url, pool_size=8, max_overflow=8, pool_pre_ping=True
        )
        _factory = async_sessionmaker(_engine, expire_on_commit=False)
    return _engine


def session():
    engine()
    return _factory()


async def maintain_partitions():
    # Run only as migration/maintenance role, never with API credentials.
    async with engine().begin() as conn:
        await conn.execute(text("SELECT pg_advisory_xact_lock(847291)"))
        now = datetime.now(timezone.utc).date()
        for offset in range(-30, 3):
            day = now + timedelta(days=offset)
            following = day + timedelta(days=1)
            name = f"logs_{day:%Y%m%d}"
            await conn.execute(
                text(
                    f"CREATE TABLE IF NOT EXISTS {name} PARTITION OF logs "
                    f"FOR VALUES FROM ('{day.isoformat()}') TO ('{following.isoformat()}')"
                )
            )
        rows = await conn.execute(
            text(
                "SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename ~ '^logs_[0-9]{8}$'"
            )
        )
        for (name,) in rows:
            day = datetime.strptime(name[5:], "%Y%m%d").date()
            if day < now - timedelta(days=30):
                await conn.execute(text(f"DROP TABLE {name}"))
        await conn.execute(text("DELETE FROM receipts WHERE created_at < NOW() - INTERVAL '31 days'"))
        await conn.execute(text("DELETE FROM outbox WHERE sent_at < NOW() - INTERVAL '2 days'"))
