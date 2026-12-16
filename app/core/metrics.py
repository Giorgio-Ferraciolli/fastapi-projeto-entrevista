from prometheus_client import Counter, Gauge, Histogram

# Total de requisições por método, rota e status
REQUEST_COUNT = Counter(
    "api_requests_total",
    "Total de requisicoes HTTP",
    ["method", "route", "status_code"],
)

# Distribuição do tempo de resposta por método e rota
REQUEST_LATENCY = Histogram(
    "api_request_duration_seconds",
    "Tempo de resposta das requisicoes HTTP",
    ["method", "route"],
)

# Quantidade de requisições sendo processadas no momento
REQUEST_IN_PROGRESS = Gauge(
    "api_requests_in_progress",
    "Requisicoes HTTP em andamento",
)
