# API de Gerenciamento de Servidores

API REST em Python 3.14 e FastAPI para cadastrar, consultar, atualizar e excluir servidores por hostname e IP. Inclui um console web e documentação interativa pelo Swagger UI.

O **Grafana Alloy** envia métricas, logs e traces do serviço `api-servidores` ao **Grafana Cloud**. O Docker Compose também mantém uma stack local para desenvolvimento.

**Dashboard API FastAPI - Observabilidade** · UID `alpxmr` · Requer acesso à instância do projeto.

[Teste de indisponibilidade, retry e reinício do Alloy](resiliencia-alloy.md)

[Plano de rollback, fluxo local e validação do retorno](rollback.md)

## Como executar

### 1. Configurar o acesso ao Grafana Cloud

Com Docker e Docker Compose instalados, crie um arquivo `.env` na raiz do projeto, ao lado de [docker-compose.yml](../docker-compose.yml). Preencha as seis variáveis com os dados de conexão da sua instância.

```dotenv
GRAFANA_CLOUD_OTLP_ENDPOINT=<url-base-do-gateway-otlp>
GRAFANA_CLOUD_OTLP_USERNAME=<usuario-otlp>
GRAFANA_CLOUD_OTLP_TOKEN=<token-de-escrita-de-logs-e-traces>

GRAFANA_CLOUD_PROMETHEUS_URL=<url-completa-de-remote-write>
GRAFANA_CLOUD_PROMETHEUS_USERNAME=<usuario-prometheus>
GRAFANA_CLOUD_PROMETHEUS_TOKEN=<token-de-escrita-de-metricas>
```

- Use a URL base do gateway OTLP/HTTP com o caminho `/otlp` quando fornecido. O Alloy acrescenta `/v1/logs` e `/v1/traces` automaticamente.
- Para o Prometheus, copie a URL completa de Remote Write, incluindo `/api/prom/push`.
- Use os IDs de ingestão e as permissões de escrita de cada serviço. Guarde as credenciais no `.env`, que o projeto exclui do Git e da imagem Docker.

### 2. Subir o ambiente

```bash
docker compose up -d --build
docker compose ps
```

Abra o [console web](http://localhost:8000) ou o [Swagger UI](http://localhost:8000/docs). Após alterar o código da aplicação, repita o comando de build.

| Serviço local | Endereço | Uso |
|---|---|---|
| FastAPI | [localhost:8000](http://localhost:8000) | Console e API REST |
| Grafana Alloy | [localhost:12345](http://localhost:12345) | Estado dos componentes de coleta e exportação |
| Grafana | [localhost:3000](http://localhost:3000) | Consulta aos datasources locais |
| Prometheus | [localhost:9090](http://localhost:9090) | Consulta de métricas |
| Loki | `http://localhost:3100` | API de logs |
| Tempo | `http://localhost:3200` | API de traces |

Para acompanhar os logs, execute `docker compose logs -f api alloy`. Para encerrar o ambiente, use `docker compose down`.

### 3. Conferir a chegada dos dados

```bash
curl -i http://localhost:8000/servidores
curl -i http://localhost:8000/servidores/1
curl -s http://localhost:8000/metrics
```

Repita as duas primeiras chamadas após 15 segundos e aguarde mais uma coleta. Assim, o Alloy pode observar o aumento dos contadores entre coletas. Copie o valor de `X-Trace-ID` de uma resposta para localizar a mesma requisição no Tempo e no Loki.

No **Explore** do Grafana Cloud, selecione os últimos 15 minutos e execute a consulta de cada datasource.

| Sinal | UID na instância do projeto | Consulta |
|---|---|---|
| Métricas · PromQL | `grafanacloud-prom` | `up{job="fastapi",service_name="api-servidores"}` |
| Logs · LogQL | `grafanacloud-logs` | `{service_name="api-servidores"}` |
| Traces · TraceQL | `grafanacloud-traces` | `{ resource.service.name = "api-servidores" }` |

O valor `up=1` indica que a última coleta de métricas foi bem-sucedida. Se os dados não aparecerem, confira os componentes na [interface do Alloy](http://localhost:12345) e procure erros de conexão ou autenticação com `docker compose logs --tail=100 alloy`.

## Arquitetura de observabilidade

O [Docker Compose](../docker-compose.yml) configura o destino da telemetria da API. O arquivo [config.alloy](../monitoring/alloy/config.alloy) define a coleta e o encaminhamento dos dados.

| Sinal | Caminho até o Grafana Cloud | Caminho local |
|---|---|---|
| Métricas | O Alloy lê `api:8000/metrics` a cada 15 segundos e envia as amostras ao Prometheus via Remote Write. | O Prometheus local coleta o mesmo endpoint de forma independente. |
| Logs | A API envia lotes por OTLP/HTTP para `http://alloy:4318/v1/logs`. O Alloy encaminha os registros ao Loki pelo gateway OTLP. | O Alloy envia uma cópia ao Loki local. Os logs também aparecem no container da API. |
| Traces | A API envia spans por OTLP/HTTP para `http://alloy:4318/v1/traces`. O Alloy os encaminha ao Tempo pelo gateway OTLP. | O Alloy envia uma cópia ao Tempo local. |

O endereço `alloy:4318` pertence à rede interna do Compose. A porta `localhost:4318` está publicada pelo Tempo local. Enviar dados diretamente a essa porta contorna o Alloy.

O Alloy acrescenta o label `service_name="api-servidores"` às métricas enviadas ao Cloud. No [Prometheus local](../monitoring/prometheus/prometheus.yml), consulte `up{job="fastapi"}`. O [Tempo local](../monitoring/tempo/tempo.yaml) também gera métricas de spans e do mapa de serviços para o Prometheus local.

O [provisionamento do Grafana local](../monitoring/grafana/provisioning/datasources/datasources.yml) configura Prometheus, Loki e Tempo. O dashboard do projeto fica no Grafana Cloud e não é instalado pelo Compose.

### Instrumentação

- **[Métricas](../app/core/metrics.py)** — `api_requests_total` conta requisições por método, rota e código HTTP. O histograma `api_request_duration_seconds` mede a duração por método e rota e inclui o `trace_id` como exemplar quando disponível. A métrica `api_requests_in_progress` mostra quantas requisições estão em andamento.
- **[Logs](../app/core/logging_config.py)** — o [middleware](../app/main.py) registra método, rota, status, duração, `request_id` e `trace_id`. As respostas incluem `X-Request-ID` e, quando há um trace válido, `X-Trace-ID`.
- **[Traces](../app/core/tracing.py)** — o OpenTelemetry instrumenta as requisições HTTP. As operações de busca e escrita criam spans adicionais. A rota `/metrics` fica fora do rastreamento e das métricas HTTP da aplicação.

### Como interpretar o dashboard

O dashboard da API abre com as últimas 24 horas e reúne cinco seções.

| Seção | O que observar |
|---|---|
| Visão geral | Estado da coleta, requisições por segundo, percentual de respostas 5xx e requisições em andamento |
| Requisições HTTP | Taxas por rota, método e código HTTP |
| Performance | Latência média e P95 por rota, em segundos |
| Infraestrutura | CPU, memória residente e virtual, descritores de arquivo e coletas de lixo do Python |
| Logs e traces | Eventos ERROR e WARN e tabela de traces recentes |

RPS e percentual de respostas 5xx usam uma janela móvel de 15 minutos. Sem tráfego, o percentual fica em `No data`. Com tráfego e sem erros 5xx, aparece `0%`. A latência média e o P95 usam janelas de 5 minutos e excluem `unmatched` e as antigas rotas `/teste-*`.

Para localizar requisições bem-sucedidas, use a consulta LogQL do Explore. O painel de logs do dashboard exibe apenas avisos e erros.

## Endpoints

| Método | Rota | Descrição |
|---|---|---|
| GET | `/` | Abre o console web |
| GET | `/servidores` | Lista os servidores |
| GET | `/servidores/{servidor_id}` | Busca um servidor pelo ID |
| POST | `/servidores` | Cria um servidor e retorna `201` |
| PUT | `/servidores/{servidor_id}` | Atualiza hostname e IP |
| DELETE | `/servidores/{servidor_id}` | Remove um servidor e retorna `204` |
| GET | `/metrics` | Expõe métricas em OpenMetrics |

### Corpo de POST e PUT

```json
{
  "hostname": "server03",
  "ip": "192.168.1.12"
}
```

O [modelo de entrada](../app/models/servidor.py) valida o tamanho dos campos. O hostname deve ter de 3 a 50 caracteres e o IP, de 7 a 15. As [rotas de busca, atualização e exclusão](../app/routes/servidores.py) retornam `404` quando o ID não existe.

**Os dados ficam em memória.** Ao reiniciar a API, a lista volta aos dois servidores iniciais.
