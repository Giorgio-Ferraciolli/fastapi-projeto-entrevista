import logging
import time
import uuid
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from prometheus_client import REGISTRY
# Formato OpenMetrics: necessário para expor exemplars (ligação métrica -> trace)
from prometheus_client.openmetrics.exposition import (
    CONTENT_TYPE_LATEST,
    generate_latest,
)
from starlette.responses import Response

from app.core.logging_config import configurar_logging
from app.core.metrics import (
    REQUEST_COUNT,
    REQUEST_IN_PROGRESS,
    REQUEST_LATENCY,
)
from app.core.tracing import configurar_tracing, obter_trace_id
from app.routes.servidores import router as servidores_router

# Configura o formato e nível dos logs antes de qualquer uso
configurar_logging()

logger = logging.getLogger("api")

# Instância principal da aplicação com metadados exibidos no /docs
app = FastAPI(
    title="API de Gerenciamento de Servidores",
    description="API para gerenciamento de infraestrutura",
    version="1.0.0",
)


# Middleware que gera logs e métricas de cada requisição
@app.middleware("http")
async def monitorar_requisicoes(request: Request, call_next):
    # Não monitora o próprio endpoint de métricas
    if request.url.path == "/metrics":
        return await call_next(request)

    request_id = str(uuid.uuid4())
    # Trace criado pelo OpenTelemetry para esta requisição
    trace_id = obter_trace_id()
    inicio = time.perf_counter()
    status_code = 500  # Valor padrão caso ocorra exceção

    REQUEST_IN_PROGRESS.inc()

    try:
        response = await call_next(request)
        status_code = response.status_code
        # Devolve os IDs ao cliente para facilitar rastreio nos logs e no Tempo
        response.headers["X-Request-ID"] = request_id
        if trace_id:
            response.headers["X-Trace-ID"] = trace_id
        return response

    except Exception:
        # Loga o erro com stack trace e repassa a exceção
        logger.exception(
            "Erro durante a requisicao | request_id=%s | trace_id=%s",
            request_id,
            trace_id,
        )
        raise

    finally:
        # Executa sempre, com sucesso ou erro
        duracao = time.perf_counter() - inicio

        # Usa o template da rota (ex: /servidores/{servidor_id}) para
        # não criar um label diferente para cada ID
        route = request.scope.get("route")
        route_path = route.path if route else "unmatched"

        REQUEST_COUNT.labels(
            method=request.method,
            route=route_path,
            status_code=str(status_code),
        ).inc()

        # O exemplar anexa o trace_id à observação do histograma,
        # permitindo pular do gráfico de latência direto para o trace
        REQUEST_LATENCY.labels(
            method=request.method,
            route=route_path,
        ).observe(duracao, exemplar={"trace_id": trace_id} if trace_id else None)

        REQUEST_IN_PROGRESS.dec()

        log_message = (
            f"{request.method} {route_path} | status={status_code} | "
            f"duracao={duracao:.4f}s | request_id={request_id} | trace_id={trace_id}"
        )

        if status_code >= 500:
            logger.error(log_message)
        elif status_code >= 400:
            logger.warning(log_message)
        else:
            logger.info(log_message)


# Expõe as métricas no formato OpenMetrics (oculto do /docs)
@app.get("/metrics", include_in_schema=False)
def metricas():
    return Response(
        content=generate_latest(REGISTRY),
        media_type=CONTENT_TYPE_LATEST,
    )


# Serve o frontend na raiz (oculto do /docs)
STATIC_DIR = Path(__file__).parent / "static"


@app.get("/", include_in_schema=False)
def frontend():
    return FileResponse(STATIC_DIR / "index.html")


# Registra as rotas de servidores
app.include_router(servidores_router)

# Ativa os traces (precisa vir depois da criação do app e das rotas)
configurar_tracing(app)
