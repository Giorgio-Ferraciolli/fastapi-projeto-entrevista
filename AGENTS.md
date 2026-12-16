# Guia de trabalho no projeto FastAPI

Estas orientações valem para todo o repositório. Use português do Brasil na documentação e siga os nomes já adotados no código. Execute os comandos a partir da raiz.

## Onde fazer alterações

- **API** — `app/main.py` registra as rotas, o middleware e os endpoints `/` e `/metrics`. As operações de cadastro ficam em `app/routes/servidores.py`, a validação em `app/models/servidor.py` e o console em `app/static/index.html`.
- **Telemetria** — `app/core/` configura métricas, logs e traces. O Prometheus local e o Alloy coletam `/metrics` de forma independente. O Alloy envia dados ao Grafana Cloud e encaminha logs ao Loki local e traces ao Tempo local. Confira os destinos em `monitoring/alloy/config.alloy`.
- **Alertas** — edite as regras em `monitoring/alerting/rules/`. Confira os limites, as janelas e o tratamento de dados ausentes em [Alertas operacionais](docs/alertas.md) e nos testes correspondentes.

## Cuidados ao modificar a API

- Preserve a correlação por `X-Request-ID` e, quando houver um trace válido, `X-Trace-ID`. Confira também as respostas de erro.
- Nas métricas, use o modelo da rota, como `/servidores/{servidor_id}`. IDs, IPs e hostnames como labels criam séries para cada valor. Mantenha `/metrics` fora da contagem de requisições da aplicação.
- Antes de renomear métricas, labels ou o serviço `api-servidores`, confira as consultas dos alertas, os painéis e os exemplos em [Documentação do projeto](docs/documentacao_projeto.md).
- A API não exige autenticação e mantém os cadastros em memória. Use dados fictícios em uma instância isolada para testar escrita. Reiniciar ou recriar a API restaura os dois registros iniciais.

## Como validar

Use Python 3.14. Se ainda não houver ambiente virtual, execute `python3 -m venv .venv` e `.venv/bin/python -m pip install -r requirements.txt`. Escolha as verificações conforme a alteração.

| Alteração | Verificação |
| --- | --- |
| Dependências | `.venv/bin/python -m pip check` |
| Rotas e modelos | Em uma instância de teste, confira criação (201), consulta e edição (200), exclusão (204), ID inexistente (404) e entrada inválida (422). |
| Métricas | Consulte `/servidores` e depois `/metrics`. Confirme o incremento de `api_requests_total` para a rota e o status esperados. |
| Alertas e rollback de regras | `.venv/bin/python -m unittest discover -s monitoring/alerting/tests -v` simula o Grafana e não envia e-mails. |
| Compose | `docker compose config -q` |
| Contingência local | `docker compose -f docker-compose.yml -f monitoring/rollback/compose.local.yaml config -q` |

Os comandos de Compose precisam do arquivo `.env`. Em uma cópia nova, use `.env.example` como modelo. Preserve qualquer configuração local existente. A opção `-q` valida a configuração sem imprimir os valores resolvidos.

## Segurança e operação

- Mantenha as portas publicadas em `127.0.0.1`. Não inclua tokens, e-mails pessoais ou backups em commits, logs ou exemplos. Revise `git diff --cached` antes de publicar.
- Mantenha `monitoring/alerting/config.json` e `monitoring/alerting/notifications/contact-point.json` locais. Atualize os arquivos `*.example.json` com valores fictícios quando o formato mudar.
- Separe o token de provisionamento dos alertas das credenciais de ingestão do Alloy. Os comandos reais de provisionamento podem alterar a stack e enviar e-mails. Confira o destino e o escopo autorizado no [guia de alertas](monitoring/alerting/README.md).
- Para simular falhas, siga o [ensaio isolado do Alloy](docs/resiliencia-alloy.md). Para retornar ao fluxo local, siga o [plano de rollback](docs/rollback.md). Preserve os volumes e a fila do Alloy. A troca do fluxo de telemetria não exige excluir alertas.

Ao concluir, informe o que mudou, quais verificações foram executadas e quais dependem de acesso externo ou de um ambiente em execução.
