from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import settings

connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
if settings.database_url.startswith("sqlite"):
    engine = create_engine(settings.database_url, connect_args=connect_args)
else:  # PostgreSQL & co: a pool per worker process, dead connections are detected and replaced
    engine = create_engine(settings.database_url, pool_size=settings.db_pool_size, max_overflow=settings.db_max_overflow,
                           pool_pre_ping=True, pool_recycle=1800)

if settings.database_url.startswith("sqlite"):

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=10000")
        cursor.close()


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def migrate() -> list[str]:
    """Create missing tables and add missing columns to existing ones.

    Lets an installed database keep its data when a new version adds fields
    (only additive changes — columns are never dropped or retyped).
    """
    if engine.dialect.name != "postgresql":
        return _migrate()
    # Several worker processes start at the same time: let exactly one run the migration.
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as lock:
        lock.execute(text("SELECT pg_advisory_lock(7305000)"))
        try:
            return _migrate()
        finally:
            lock.execute(text("SELECT pg_advisory_unlock(7305000)"))


def _migrate() -> list[str]:
    Base.metadata.create_all(bind=engine)
    added: list[str] = []
    inspector = inspect(engine)
    for table in Base.metadata.sorted_tables:
        existing = {col["name"] for col in inspector.get_columns(table.name)}
        for column in table.columns:
            if column.name in existing:
                continue
            ddl_type = column.type.compile(engine.dialect)
            with engine.begin() as conn:
                conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {ddl_type}'))
                default = None
                if column.default is not None:
                    default = column.default.arg(None) if callable(column.default.arg) else column.default.arg
                if default is not None:
                    conn.execute(table.update().where(column.is_(None)).values({column.name: default}))
            added.append(f"{table.name}.{column.name}")
    return added
