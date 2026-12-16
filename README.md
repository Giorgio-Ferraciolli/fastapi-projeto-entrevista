# FastAPI | Observabilidade de servidores

Laboratório de cadastro de servidores com FastAPI, OpenTelemetry e Grafana. A API guarda os registros em memória. Ao reiniciar o processo, os cadastros voltam aos dados iniciais.

O Grafana Alloy envia métricas, logs e traces ao Grafana Cloud. Para consulta local, o Prometheus coleta métricas da API e o Alloy também encaminha logs ao Loki e traces ao Tempo.

## Executar com Docker Compose

1. Copie `.env.example` para `.env` e preencha as seis variáveis conforme o [guia de configuração](docs/documentacao_projeto.md). Use tokens exclusivos de escrita para a ingestão.
2. Execute `docker compose config -q` e depois `docker compose up -d --build`.
3. Abra o [console da API](http://localhost:8000), a [documentação interativa](http://localhost:8000/docs) ou o [Grafana local](http://localhost:3000). Troque a senha administrativa no primeiro acesso.

O Compose publica as portas apenas em `127.0.0.1`. A API permite leitura e escrita sem autenticação. Use dados fictícios e mantenha o laboratório fora de redes públicas. O painel Cloud e os alertas exigem configuração separada.

## Validação local

Com Python 3.14, execute os comandos na raiz do projeto.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip check
.venv/bin/python -m unittest discover -s monitoring/alerting/tests
docker compose -f docker-compose.yml -f monitoring/rollback/compose.local.yaml config -q
```

Os testes de alertas simulam o Grafana. Eles não enviam e-mails. Mantenha o token de administração separado do arquivo de ingestão do Alloy.

## Operação

- [Arquitetura, endpoints e consultas](docs/documentacao_projeto.md)
- [Provisionamento de alertas e configuração do destinatário](monitoring/alerting/README.md)
- [Regras de alerta e diagnóstico](docs/alertas.md)
- [Testes de resiliência do Alloy](docs/resiliencia-alloy.md)
- [Plano de rollback e validação](docs/rollback.md)
