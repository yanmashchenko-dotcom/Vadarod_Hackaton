"""Точка входа FastAPI. Запуск: uvicorn app.main:app --host 0.0.0.0 --port 8000"""
import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .db import Base, SessionLocal, engine, get_db, migrate
from .errors import BankError
from .agent.router import router as agent_router
from .mock_bank.documents import router as documents_router
from .mock_bank.router import router as bank_router
from .models import AuditEvent
from .schemas import AuditEventOut
from .seed import seed
from .services.tax import DISCLAIMER
from .services.tax_config import TAX_CONFIG


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(engine)
    migrate()
    with SessionLocal() as db:
        seed(db)
    yield


def create_app() -> FastAPI:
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

    @app.get("/api/health", tags=["meta"])
    def health() -> dict:
        return {"status": "ok", "llm_configured": settings.llm_configured}

    @app.get("/api/meta", tags=["meta"])
    def meta() -> dict:
        return {
            "owner_name": settings.owner_name,
            "owner_client_id": settings.owner_client_id,
            "currency": "BYN",
            "otp_channels": settings.configured_otp_channels,
            "disclaimer": DISCLAIMER,
            "tax": {"regime": TAX_CONFIG.regime, "regime_title": TAX_CONFIG.regime_title,
                    "rate_percent": str((TAX_CONFIG.rate * 100).normalize()), "period": TAX_CONFIG.period},
            "llm_configured": settings.llm_configured,
        }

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

    return app


app = create_app()
