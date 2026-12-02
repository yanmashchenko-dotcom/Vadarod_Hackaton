"""Подключение к SQLite через SQLAlchemy 2.0."""
from collections.abc import Iterator

from sqlalchemy import create_engine, event, inspect
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import get_settings


class Base(DeclarativeBase):
    pass


def make_engine(url: str) -> Engine:
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    engine = create_engine(url, connect_args=connect_args)
    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _fk_on(dbapi_conn, _):  # pragma: no cover - инфраструктура
            dbapi_conn.execute("PRAGMA foreign_keys=ON")
    return engine


engine = make_engine(get_settings().database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def migrate() -> None:
    """Досыпает недостающие колонки в существующие таблицы SQLite.

    ``Base.metadata.create_all`` создаёт только отсутствующие таблицы и не
    меняет уже существующие. Если модель получила новое nullable-поле
    (например, ``payments.document_id``), старая SQLite-база иначе не откроется.
    """
    if engine.dialect.name != "sqlite":
        return
    # Регистрируем модели в metadata, если migrate() вызван вне app.main.
    from . import models  # noqa: F401

    inspector = inspect(engine)
    existing = set(inspector.get_table_names())
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if table.name not in existing:
                continue
            have = {col["name"] for col in inspector.get_columns(table.name)}
            for col in table.columns:
                if col.name in have:
                    continue
                if col.primary_key or not col.nullable:
                    raise RuntimeError(
                        f"Нельзя автоматически добавить обязательную колонку "
                        f"{table.name}.{col.name} — требуется миграция SQLite"
                    )
                col_type = col.type.compile(dialect=engine.dialect)
                conn.exec_driver_sql(
                    f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {col_type}'
                )


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
