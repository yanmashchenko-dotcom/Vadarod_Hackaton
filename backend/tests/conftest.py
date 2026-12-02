"""Общие фикстуры: временная БД с seed и фиксированной датой «сегодня»."""
import os
import tempfile

_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["DEMO_TODAY"] = "2026-12-02"
os.environ["ANTHROPIC_API_KEY"] = ""

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import seed  # noqa: E402


@pytest.fixture()
def db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    session = SessionLocal()
    seed(session)
    yield session
    session.close()


@pytest.fixture()
def client(db):
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def otp_sender(monkeypatch):
    """Перехватывает отправку кода: код доступен только тесту, не API и не LLM."""
    from app.services import notify

    sent = {}

    def fake_send(settings, code, payment_id, channels=None):
        sent.update(code=code, payment_id=payment_id)
        return [{"channel": "telegram", "recipient": "t***4321", "status": "sent"}]

    monkeypatch.setattr(notify, "send_code", fake_send)
    return sent
