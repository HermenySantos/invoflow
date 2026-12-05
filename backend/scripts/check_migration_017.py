"""Migration 017 keeps the best duplicate and unhides those rows on downgrade.

Refuses sqlite. Alembic's env.py reads DATABASE_URL, so the check runs in a
child process pointed at the database it creates.
"""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker


BACKEND = Path(__file__).resolve().parents[1]
BEFORE = "016_deleted_accounts"
HEAD = "017_user_storage_key"


def _admin_url():
    url = os.environ.get("DATABASE_URL", "")
    if not url.startswith("postgres"):
        raise SystemExit("DATABASE_URL must be a Postgres URL")
    return make_url(url)


def _recreate(name: str) -> str:
    admin = _admin_url().set(database="postgres")
    engine = create_engine(admin, isolation_level="AUTOCOMMIT")
    with engine.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    engine.dispose()
    return _admin_url().set(database=name).render_as_string(hide_password=False)


def _drop(name: str) -> None:
    admin = _admin_url().set(database="postgres")
    engine = create_engine(admin, isolation_level="AUTOCOMMIT")
    with engine.connect() as conn:
        conn.execute(
            text(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE datname = :name AND pid <> pg_backend_pid()"
            ),
            {"name": name},
        )
        conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    engine.dispose()


def _alembic(url: str, revision: str) -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", url)
    if revision.startswith("-"):
        command.downgrade(cfg, revision[1:])
    else:
        command.upgrade(cfg, revision)


def _child() -> None:
    os.chdir(BACKEND)
    sys.path.insert(0, str(BACKEND))
    url = os.environ["DATABASE_URL"]
    _alembic(url, BEFORE)

    from app.models.document import Document
    from app.models.efatura import EfaturaLink
    from app.models.user import User

    engine = create_engine(url)
    db = sessionmaker(bind=engine)()
    user = User(clerk_id="mig017", email="mig017@example.com")
    db.add(user)
    db.commit()

    old = datetime(2026, 1, 1)
    new = old + timedelta(days=10)
    linked_key = f"{user.clerk_id}/linked.jpg"
    reviewed_key = f"{user.clerk_id}/reviewed.jpg"
    recent_key = f"{user.clerk_id}/recent.jpg"
    shared = f"efatura/{user.id}/doc:1:FT:ft a/5"

    def add(doc_id: str, key: str, status: str, when: datetime) -> Document:
        document = Document(
            id=doc_id,
            user_id=user.id,
            status=status,
            storage_key=key,
            original_filename="recibo.jpg",
            mime_type="image/jpeg",
            created_at=when,
            updated_at=when,
        )
        db.add(document)
        return document

    # A linked row beats an older reviewed row. A reviewed row beats a newer
    # unread one. With neither, the later update wins. e-Fatura keys are shared.
    oldest_reviewed = "11111111-1111-4111-8111-111111111111"
    linked = "22222222-2222-4222-8222-222222222222"
    reviewed = "33333333-3333-4333-8333-333333333333"
    newer_unread = "44444444-4444-4444-8444-444444444444"
    older_unread = "55555555-5555-4555-8555-555555555555"
    newer_pending = "66666666-6666-4666-8666-666666666666"
    efatura_a = "77777777-7777-4777-8777-777777777777"
    efatura_b = "88888888-8888-4888-8888-888888888888"
    hidden = {oldest_reviewed, newer_unread, older_unread}
    kept = {linked, reviewed, newer_pending, efatura_a, efatura_b}

    add(oldest_reviewed, linked_key, "ready", old)
    add(linked, linked_key, "processing", new)
    add(reviewed, reviewed_key, "accountant_review", old)
    add(newer_unread, reviewed_key, "processing", new)
    add(older_unread, recent_key, "processing", old)
    add(newer_pending, recent_key, "needs_review", new)
    add(efatura_a, shared, "needs_review", old)
    add(efatura_b, shared, "needs_review", new)
    db.add(
        EfaturaLink(
            user_id=user.id,
            source_key="doc:1",
            role="purchase",
            outcome="created",
            document_id=linked,
            fiscal_status="normal",
            payload_json="{}",
        )
    )
    db.commit()
    db.close()
    engine.dispose()

    _alembic(url, "head")
    engine = create_engine(url)
    with engine.connect() as conn:
        version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
        assert version == HEAD, version
        live = {
            row[0]
            for row in conn.execute(
                text("SELECT id FROM documents WHERE deleted_at IS NULL")
            )
        }
        gone = {
            row[0]
            for row in conn.execute(
                text("SELECT id FROM documents WHERE deleted_at IS NOT NULL")
            )
        }
        recorded = {
            row[0]
            for row in conn.execute(
                text("SELECT document_id FROM migration_017_hidden_documents")
            )
        }
        assert live == kept, live
        assert gone == hidden, gone
        assert recorded == hidden, recorded
        efatura_live = conn.execute(
            text(
                "SELECT count(*) FROM documents "
                "WHERE storage_key LIKE 'efatura/%' AND deleted_at IS NULL"
            )
        ).scalar()
        assert efatura_live == 2, efatura_live
    engine.dispose()

    _alembic(url, f"-{BEFORE}")
    engine = create_engine(url)
    with engine.connect() as conn:
        version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
        assert version == BEFORE, version
        still_hidden = conn.execute(
            text("SELECT count(*) FROM documents WHERE deleted_at IS NOT NULL")
        ).scalar()
        assert still_hidden == 0, still_hidden
        table = conn.execute(
            text(
                "SELECT count(*) FROM information_schema.tables "
                "WHERE table_name = 'migration_017_hidden_documents'"
            )
        ).scalar()
        assert table == 0, table
        index = conn.execute(
            text(
                "SELECT count(*) FROM pg_indexes "
                "WHERE indexname = 'uq_documents_user_storage_key'"
            )
        ).scalar()
        assert index == 0, index
    engine.dispose()
    print("migration 017 passed")


def main() -> None:
    if "--child" in sys.argv:
        _child()
        return
    name = f"mig017_{uuid.uuid4().hex[:8]}"
    try:
        url = _recreate(name)
        env = os.environ.copy()
        env["DATABASE_URL"] = url
        completed = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--child"],
            cwd=BACKEND,
            env=env,
            check=False,
        )
        if completed.returncode != 0:
            raise SystemExit(completed.returncode)
    finally:
        _drop(name)


if __name__ == "__main__":
    main()
