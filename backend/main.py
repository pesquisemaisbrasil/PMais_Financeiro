import logging
import time
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

from api.access import router as access_router
from api.auth import RATE_LIMITED_DETAIL
from api.auth import router as auth_router
from api.bank_reports import router as bank_reports_router
from api.bank_statements import router as bank_statements_router
from api.batches import router as batches_router
from api.batches import shared as batches_shared_router
from api.browsers import router as browsers_router
from api.cash_flow import router as cash_flow_router
from api.connect_events import router as connect_events_router
from api.connect_review import router as connect_review_router
from api.dre import monthly_router
from api.dre import router as dre_router
from api.fiscal_documents import router as fiscal_documents_router
from api.health import router as health_router
from api.holidays import router as holidays_router
from api.incentives import router as incentives_router
from api.payables import router as payables_router
from api.payables import shared as payables_shared_router
from api.period_closings import router as period_closings_router
from api.project_receipts import router as project_receipts_router
from api.project_reports import router as project_reports_router
from api.project_result import router as project_result_router
from api.receivables import router as receivables_router
from api.records import router as records_router
from api.search import router as search_router
from api.tax_rates import router as tax_rates_router
from core.body_limit import EVENT_BODY_LIMIT, AuthBodyLimit
from core.config import CORS_ORIGINS, ENVIRONMENT
from core.dispatcher import lifespan
from core.limiter import limiter
from core.logging_config import setup_logging
from core.net import mask_ip

setup_logging()
access_logger = logging.getLogger("app.access")

is_production = ENVIRONMENT == "production"
app = FastAPI(
    lifespan=lifespan,
    docs_url=None if is_production else "/docs",
    redoc_url=None if is_production else "/redoc",
    openapi_url=None if is_production else "/openapi.json",
)


def _rate_limit_handler(request: Request, exc: RateLimitExceeded) -> Response:
    original = _rate_limit_exceeded_handler(request, exc)
    # mesma resposta do slowapi (cabeçalhos de espera), com a mensagem em pt-BR
    headers = {
        key: value
        for key, value in original.headers.items()
        if key.lower() == "retry-after" or key.lower().startswith("x-ratelimit")
    }
    return JSONResponse(status_code=429, content={"detail": RATE_LIMITED_DETAIL}, headers=headers)


app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_handler)  # type: ignore[arg-type]
app.add_middleware(SlowAPIMiddleware)
app.add_middleware(AuthBodyLimit)
app.add_middleware(AuthBodyLimit, limit=EVENT_BODY_LIMIT, prefix="/integrations/")

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    # a tela lê o nome do arquivo baixado (planilha de pagamento) do outro endereço
    expose_headers=["Content-Disposition"],
)


def _route_template(request: Request) -> str:
    """Caminho da rota com os parâmetros como `{nome}`: o caminho cru pode trazer
    dado pessoal, e 404 não tem rota."""
    route = request.scope.get("route")
    return getattr(route, "path", None) or "<sem rota>"


@app.middleware("http")
async def log_requests(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    start = time.monotonic()
    client_ip = mask_ip(request.client.host if request.client else None)
    try:
        response = await call_next(request)
    except Exception:
        access_logger.exception(
            "request",
            extra={
                "method": request.method,
                "path": _route_template(request),
                "status_code": 500,
                "duration_ms": round((time.monotonic() - start) * 1000, 2),
                "client_ip": client_ip,
            },
        )
        raise
    access_logger.info(
        "request",
        extra={
            "method": request.method,
            "path": _route_template(request),
            "status_code": response.status_code,
            "duration_ms": round((time.monotonic() - start) * 1000, 2),
            "client_ip": client_ip,
        },
    )
    return response


@app.middleware("http")
async def security_headers(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers.setdefault("Cache-Control", "no-store")
    if request.url.scheme == "https":
        response.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
    return response


app.include_router(health_router)
app.include_router(auth_router)
app.include_router(payables_router)
app.include_router(payables_shared_router)
app.include_router(receivables_router)
app.include_router(batches_router)
app.include_router(batches_shared_router)
app.include_router(records_router)
app.include_router(bank_statements_router)
app.include_router(bank_reports_router)
app.include_router(period_closings_router)
app.include_router(holidays_router)
app.include_router(tax_rates_router)
app.include_router(browsers_router)
app.include_router(access_router)
app.include_router(incentives_router)
app.include_router(project_reports_router)
app.include_router(cash_flow_router)
app.include_router(dre_router)
app.include_router(monthly_router)
app.include_router(project_receipts_router)
app.include_router(project_result_router)
app.include_router(fiscal_documents_router)
app.include_router(search_router)
app.include_router(connect_events_router)
app.include_router(connect_review_router)
