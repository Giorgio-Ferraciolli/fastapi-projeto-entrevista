import logging
import os

from opentelemetry._logs import set_logger_provider
from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter
from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor

from app.core.tracing import RESOURCE


# Define nível INFO e formato padrão dos logs da aplicação
def configurar_logging():
    # Continua escrevendo no stdout (docker logs)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Também envia os logs ao Loki via OTLP/HTTP, em lote.
    # Cada registro leva trace_id/span_id da requisição atual, o que permite
    # pular do log para o trace no Grafana (e do trace para os logs).
    # O endpoint vem de OTEL_EXPORTER_OTLP_LOGS_ENDPOINT; o padrão aponta
    # para o Loki local, já que o OTEL_EXPORTER_OTLP_ENDPOINT geral é o Tempo,
    # que não aceita logs.
    endpoint = os.getenv(
        "OTEL_EXPORTER_OTLP_LOGS_ENDPOINT",
        "http://localhost:3100/otlp/v1/logs",
    )
    provider = LoggerProvider(resource=RESOURCE)
    provider.add_log_record_processor(
        BatchLogRecordProcessor(OTLPLogExporter(endpoint=endpoint))
    )
    set_logger_provider(provider)

    logging.getLogger().addHandler(
        LoggingHandler(level=logging.INFO, logger_provider=provider)
    )
