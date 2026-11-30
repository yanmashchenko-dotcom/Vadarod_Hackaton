"""Точка входа FastAPI. Запуск: uvicorn app.main:app --host 0.0.0.0 --port 8000"""
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .db import Base, SessionLocal, engine, get_db
from .errors import BankError
from .agent.router import router as agent_router
from .mock_bank.router import router as bank_router
from .models import AuditEvent
from .schemas import AuditEventOut
from .seed import seed
from .services.tax import DISCLAIMER
from .services.tax_config import TAX_CONFIG


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        seed(db)
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="Vadarod — AI-агент бизнес-банка ИП", version="0.1.0", lifespan=lifespan)

    origins = settings.cors_origin_list
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials="*" not in origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )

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
    app.include_router(agent_router)

    @app.get("/api/health", tags=["meta"])
    def health() -> dict:
        return {"status": "ok", "llm_configured": bool(settings.anthropic_api_key)}

    @app.get("/api/meta", tags=["meta"])
    def meta() -> dict:
        return {
            "owner_name": settings.owner_name,
            "currency": "BYN",
            "disclaimer": DISCLAIMER,
            "tax": {"regime": TAX_CONFIG.regime, "regime_title": TAX_CONFIG.regime_title,
                    "rate_percent": str((TAX_CONFIG.rate * 100).normalize()), "period": TAX_CONFIG.period},
            "llm_configured": bool(settings.anthropic_api_key),
        }

    @app.get("/api/audit", response_model=list[AuditEventOut], tags=["audit"])
    def audit_log(limit: int = Query(100, ge=1, le=500), db: Session = Depends(get_db)) -> list[AuditEvent]:
        return list(db.scalars(select(AuditEvent).order_by(AuditEvent.id.desc()).limit(limit)))

    return app


app = create_app()
