"""Точка входа FastAPI. Запуск: uvicorn app.main:app --host 0.0.0.0 --port 8000"""
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException
from starlette.types import Scope
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .db import Base, SessionLocal, engine, get_db, migrate
from .errors import BankError
from .integration.factory import get_provider
from .agent.router import router as agent_router
from .mock_bank.documents import router as documents_router
from .mock_bank.router import router as bank_router
from .models import AuditEvent
from .schemas import AuditEventOut
from .seed import seed
from .services.dictation import router as dictation_router
from .services.tax import DISCLAIMER
from .services.tax_config import TAX_CONFIG


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(engine)
    migrate()
    settings = get_settings()
    # В API-режиме банковские данные не копируются в локальную БД:
    # она остаётся хранилищем черновиков, OTP и аудита.
    if settings.data_source.strip().lower() == "zip":
        with SessionLocal() as db:
            seed(db)
    get_provider(settings)
    yield


class ExpoWebFiles(StaticFiles):
    async def get_response(self, path: str, scope: Scope):
        try:
            return await super().get_response(path, scope)
        except HTTPException as error:
            if (
                error.status_code != 404
                or path.split("/", 1)[0] in {"api", "bank"}
                or Path(path).suffix
                or not any(name == b"accept" and b"text/html" in value for name, value in scope["headers"])
            ):
                raise
            return await super().get_response("index.html", scope)


def create_app(web_dist: Path | None = None) -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="RISK — AI-агент бизнес-банка ИП", version="0.1.0", lifespan=lifespan)

    origins = settings.cors_origin_list
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials="*" not in origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def request_id(request: Request, call_next):
        """Имитация X-Request-ID банка: сквозной ID виден в ответе и в логах."""
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex
        request.state.request_id = rid
        response = await call_next(request)
        response.headers["X-Request-ID"] = rid
        return response

    @app.exception_handler(BankError)
    async def bank_error_handler(_: Request, exc: BankError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"error": exc.to_dict()})

    @app.exception_handler(RequestValidationError)
    async def validation_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={"error": {"code": "validation_failed", "message": "Некорректные параметры запроса",
                               "details": {"errors": jsonable_encoder(exc.errors())}}},
        )

    app.include_router(bank_router)
    app.include_router(documents_router)
    app.include_router(agent_router)
    app.include_router(dictation_router)

    @app.get("/api/health", tags=["meta"])
    def health() -> dict:
        return {"status": "ok", "llm_configured": settings.llm_configured}

    @app.get("/api/meta", tags=["meta"])
    def meta(db: Session = Depends(get_db)) -> dict:
        last_sync = db.scalar(
            select(AuditEvent.ts).where(AuditEvent.action == "seed.loaded")
            .order_by(AuditEvent.id.desc()).limit(1)
        )
        return {
            "owner_name": settings.owner_name,
            "owner_client_id": settings.owner_client_id,
            "currency": "BYN",
            "otp_channels": settings.configured_otp_channels,
            "disclaimer": DISCLAIMER,
            "tax": {"regime": TAX_CONFIG.regime, "regime_title": TAX_CONFIG.regime_title,
                    "rate_percent": str((TAX_CONFIG.rate * 100).normalize()), "period": TAX_CONFIG.period},
            "llm_configured": settings.llm_configured,
            "data_source": settings.data_source.strip().lower(),
            "bank_api_configured": bool(settings.bank_api_base_url.strip()),
            "last_sync_at": last_sync.isoformat() if last_sync else None,
        }

    @app.post("/api/admin/bank-sync", tags=["meta"])
    def bank_sync() -> dict:
        """Проверка источника данных. В API-режиме данные не кэшируются."""
        provider = get_provider(settings)
        provider.get_client(settings.owner_client_id)
        return {"data_source": settings.data_source.strip().lower(),
                "provider": type(provider).__name__, "status": "ok"}

    @app.get("/api/audit", response_model=list[AuditEventOut], tags=["audit"])
    def audit_log(
        limit: int = Query(100, ge=1, le=500),
        requests_only: bool = False,
        db: Session = Depends(get_db),
    ) -> list[AuditEvent]:
        statement = select(AuditEvent)
        if requests_only:
            statement = statement.where(
                AuditEvent.action == "agent.request",
                ~AuditEvent.summary.startswith("[Событие интерфейса]"),
            )
        return list(db.scalars(statement.order_by(AuditEvent.id.desc()).limit(limit)))

    # Веб-сборка Expo может раздаваться тем же backend: тогда в app/.env
    # указывается EXPO_PUBLIC_API_URL=same-origin и CORS не нужен. Монтируем
    # после API-маршрутов, чтобы "/" не перехватывал /api и /bank.
    web_dist = web_dist if web_dist is not None else Path(__file__).resolve().parents[2] / "app" / "dist"
    if (web_dist / "index.html").is_file():
        app.mount("/", ExpoWebFiles(directory=web_dist, html=True), name="web")

    return app


app = create_app()
