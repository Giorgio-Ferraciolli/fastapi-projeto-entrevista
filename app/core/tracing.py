from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor


# Identifica a aplicação nos traces e nos logs
# ("service.name" no Tempo, label "service_name" no Loki)
RESOURCE = Resource.create(
    {
        "service.name": "api-servidores",
        "service.version": "1.0.0",
        "deployment.environment": "local",
    }
)


# Configura o OpenTelemetry e instrumenta o app FastAPI
def configurar_tracing(app: FastAPI):
    provider = TracerProvider(resource=RESOURCE)

    # Envia os spans em lote via OTLP/HTTP.
    # Destino padrão: http://localhost:4318/v1/traces (Tempo no docker-compose).
    # Pode ser alterado com a variável OTEL_EXPORTER_OTLP_ENDPOINT.
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))

    trace.set_tracer_provider(provider)

    # Cria automaticamente um span para cada requisição HTTP.
    # Ignora o /metrics para não poluir o Tempo com os scrapes do Prometheus
    # e remove os spans internos "http send/receive" do ASGI.
    FastAPIInstrumentor.instrument_app(
        app,
        excluded_urls="metrics",
        exclude_spans=["receive", "send"],
    )


# Retorna o trace_id da requisição atual (hex) ou None se não houver span
def obter_trace_id():
    contexto = trace.get_current_span().get_span_context()
    if not contexto.is_valid:
        return None
    return format(contexto.trace_id, "032x")
