# Alertas operacionais do api-servidores

O Alloy coleta o endpoint /metrics a cada 15 segundos e envia as séries ao Prometheus do Grafana Cloud. O Grafana consulta grafanacloud-prom a cada minuto, avalia a expressão matemática B sobre a consulta instantânea A e registra as transições no histórico. As regras ficam em **FastAPI - Observabilidade** e apontam para o dashboard `alpxmr`. A API v1beta1 usa um agendamento individual por regra. As quatro usam o mesmo intervalo.

## Regras

| UID | Condição sustentada | Espera | Justificativa |
|---|---|---|---|
| fastapi-api-down | up igual a 0 | 2 min | Evita disparar por um scrape isolado. O alvo pode estar inacessível mesmo com o processo ativo. |
| fastapi-http-5xx | Mais de 5% de 5xx em 15 min, com pelo menos 10 requisições e 2 erros estimados | 5 min | Reduz ruído com tráfego baixo. |
| fastapi-latency-p95 | P95 acima de 0,5 s em 15 min | 5 min | Destaca degradação persistente da cauda de latência. |
| fastapi-fds-usage | Descritores abertos acima de 80% do limite por processo | 5 min | Mantém margem para investigar crescimento antes da exaustão. |

Todos filtram job fastapi e service_name api-servidores. Os dois indicadores HTTP excluem unmatched e /teste-.*. O cálculo de erros usa increase, que extrapola amostras e pode devolver frações. A ausência de séries 5xx com tráfego válido equivale a zero erros. A proteção por volume pode ocultar falhas sob baixo tráfego. O P95 exige contagem positiva e usa histogram_quantile sobre os buckets agregados por le. Sem requisições, o resultado é vazio e a política Ok evita alertar. Essa opção também pode ocultar perda de telemetria HTTP.

A indisponibilidade é critical e as demais regras são warning. Os labels comuns são service=api-servidores, environment=local, team=observability e managed_by=codex. Cada regra tem summary, description e dashboard_url. Não há runbook publicado com URL estável.

## Estados e investigação

- Normal indica condição falsa. Pending exige persistência contínua. Alerting corresponde a firing na API Prometheus. A recuperação é direta, pois não há período de keep firing. Recovering só ocorre com espera adicional de recuperação.
- NoData em up ou nos descritores gera um evento separado de ausência de dados. Confira o último scrape, o Alloy, o envio remoto e os labels. A interrupção da máquina local pode remover toda a telemetria. Error indica falha de execução da consulta.
- Em caso de 5xx ou P95 alto, use o dashboard, filtre logs por rota e horário e correlacione o trace_id no Tempo. Em caso de saturação de descritores, investigue conexões, arquivos e limites do processo.
- Para divergências, rode validate e confira o JSON correspondente. HTTP 403 indica permissão insuficiente. Em conflito de versão, releia a configuração e revise a mudança antes de reaplicar.

## Notificações

O contact point fastapi-observability-email envia disparos e resoluções para o e-mail configurado localmente. As quatro regras usam SimplifiedRouting com agrupamento por service, environment e alertname, espera de 30 s, intervalo de 5 min e repetição de 4 h. A política global user-defined segue com destino empty e sem rotas filhas. O webhook grafana-insight-processor foi preservado.

## Limpeza inicial e rollback

Em 15/12/2026, após autorização, foram excluídas knowledge-graph (49 alertas e 306 cálculos) e frontend-observability-asserts (14 cálculos). A contagem anterior indicou zero dashboards, pastas filhas, variáveis e elementos de biblioteca em ambas. O Grafana retornou HTTP 200 para as duas exclusões e zero regras de ambos os tipos logo depois. A remoção interrompe esses cálculos e pode afetar o Knowledge Graph e o Frontend Observability. Controladores da stack podem recriá-los. A automação não repete essa limpeza.

O arquivo local privado `monitoring/alerting/backups/20261215.json` contém as pastas e as 369 definições anteriores, excluídas do Git. SHA-256 `305ff51673909b5e8587c37639a79d1d0e373b6d71205ba7616d4100e237c49b`. Para recuperação, confira a integridade, verifique se a integração de origem já reconciliou os recursos e priorize a restauração por essa integração. Para recursos não gerenciados, recrie pastas com os UIDs originais, depois recordingrules e alertrules via /apis, removendo metadados gerados pelo servidor. Não envie o backup inteiro como payload. A restauração das regras convertidas não foi ensaiada.

Para os gatilhos, a contingência local e a validação de retorno, consulte o [plano de rollback](rollback.md). Para desativação integral do conjunto de alertas, consulte o [procedimento de remoção](../monitoring/alerting/README.md#rollback). As definições da aplicação, do Docker Compose e do Alloy permanecem intactas.

## Evidências de 15/12/2026

As quatro PromQL executaram com HTTP 200. Foram observados up=1, descritores em 1,07421875% e P95 de 4,75 ms na coleta inicial. Na janela posterior sem tráfego suficiente, os vetores de erros e latência ficaram vazios. Os oito testes iniciais e os cinco testes adicionais de rollback passaram. O validador e a reaplicação foram exercitados localmente com respostas reais obtidas pelo MCP, sem token local e sem operações de escrita na segunda passagem.

A regra temporária `fastapi-test-1797347478` usou uma janela sintética de tempo, sem chamadas à aplicação. O [histórico exportado](../monitoring/alerting/tests/history-20261215.json) registra as transições abaixo. Horários de Brasília em 15/12/2026.

| Hora | De | Para | Valor A |
|---|---|---|---:|
| 12h13 | Normal | Pending | 1 |
| 12h14 | Pending | Alerting | 1 |
| 12h16 | Alerting | Normal | 0 |

A regra temporária foi removida após a recuperação. A consulta final encontrou apenas as quatro regras operacionais, saudáveis e em estado Normal, e zero regras de gravação. Esse primeiro teste ocorreu antes da ativação do e-mail.

### Teste do e-mail da conta

O endpoint de teste direto retornou 403. A regra temporária fastapi-test-1797348566 acionou o fluxo real. O [histórico de notificações](../monitoring/alerting/tests/email-20261215.json) registrou sucesso no envio de disparo às 12h31min02s e de resolução às 12h32min02s de Brasília em 15/12/2026. A regra foi removida após a recuperação.

O destinatário confirmou o recebimento da recuperação no Outlook. A captura mostra o assunto `[RESOLVED] FastAPI teste de e-mail 1797348566` e o horário de 12h32 em 15/12/2026, correspondentes ao evento de resolução no Grafana. Para o disparo (`firing`), há registro de envio bem-sucedido no Grafana, sem confirmação separada de recebimento.
