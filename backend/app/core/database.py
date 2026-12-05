from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

from app.core.config import get_settings

settings = get_settings()

connect_args = {}
engine_kwargs: dict = {"pool_pre_ping": True}

if settings.database_url.startswith("sqlite"):
    # SQLite-specific configuration
    connect_args = {"check_same_thread": False}
    # SQLite + QueuePool + pool_size is a common local-dev crash.
    engine_kwargs = {}
else:
    # A session left idle inside a transaction keeps its row locks. OCR closes
    # its session before reading the file, so a backlog does not pin one of
    # these 5 + 10 connections for the whole run.
    # No row-lock wait outlasts the e-Fatura pull's own 30 s wait; past it the
    # request is a 503 the user can retry.
    connect_args = {
        "options": "-c idle_in_transaction_session_timeout=300000 -c lock_timeout=30000"
    }
    engine_kwargs["pool_size"] = 5
    engine_kwargs["max_overflow"] = 10

engine = create_engine(
    settings.database_url,
    connect_args=connect_args,
    **engine_kwargs,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


def session_factory(request):
    """
    Sessions for work that outlives the request (background OCR), from the
    same source as get_db, so a test's dependency override applies too.
    """
    dependency = request.app.dependency_overrides.get(get_db, get_db)
    return lambda: next(dependency())


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def background_sessions(request):
    """Sessions for work after the response, from the same get_db the request used.

    The dependency generator is kept until close(), so the session stays usable
    and the connection is released when close() runs.
    """
    dependency = request.app.dependency_overrides.get(get_db, get_db)

    def open_session():
        generator = dependency()
        session = next(generator)

        def close() -> None:
            try:
                session.close()
            finally:
                generator.close()

        return session, close

    return open_session


def add_missing_nullable_columns(bind) -> list[str]:
    """Development helper: add nullable model columns an existing local table lacks.

    create_all() skips tables that already exist, so a local demo database made
    before a new column would otherwise fail on every query. Real databases are
    migrated with Alembic instead.
    """
    from sqlalchemy import inspect, text

    inspector = inspect(bind)
    added: list[str] = []
    with bind.begin() as connection:
        for table in Base.metadata.sorted_tables:
            if not inspector.has_table(table.name):
                continue
            existing = {column["name"] for column in inspector.get_columns(table.name)}
            # A unique identity column belongs to Alembic. Adding it here would
            # skip the index and make the later migration fail with DuplicateColumn.
            unique_names = {
                column.name
                for index in table.indexes
                if index.unique
                for column in index.columns
            }
            for column in table.columns:
                if column.name in existing or not column.nullable or column.name in unique_names:
                    continue
                column_type = column.type.compile(dialect=bind.dialect)
                connection.execute(text(f'ALTER TABLE {table.name} ADD COLUMN {column.name} {column_type}'))
                added.append(f"{table.name}.{column.name}")
    return added
