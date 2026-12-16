# Plano de rollback do OTel FastAPI Lab

**Versão 1.1 · 15/12/2026 · Ambiente local**<br>
Objetivo: preservar a operação da API e retornar ao último caminho de telemetria funcional. A mudança de rota foi ensaiada em réplicas Docker. Os gatilhos abaixo são critérios operacionais propostos para o laboratório. Não representam um SLA nem acionam comandos automaticamente. O teste técnico não equivale ao aceite formal do cliente.

## 1. Decidir o que reverter

A pessoa de plantão registra a mudança, horário e fuso, impacto, último dado válido, versão da imagem e evidências. O responsável pela mudança autoriza a execução e a equipe da aplicação valida os cadastros. Suspenda novas publicações e identifique qual componente mudou.

| Gatilho observável após uma alteração | Resposta |
|---|---|
| Duas falhas consecutivas de GET /servidores, com 15 s entre elas, ou reinícios contínuos da API | Interrompa a implantação. Se houve mudança de imagem ou aplicação, use a versão anterior verificada. Mudar apenas o OTLP não corrige uma regressão no código. |
| Falha de configuração do Alloy ou falta de prontidão por 2 min, com Loki, Tempo e Prometheus locais disponíveis | Restaure a configuração funcional conhecida. Se o Alloy continuar indisponível, use o envio direto da seção 3. |
| Duas requisições de leitura com IDs distintos sem logs ou traces locais após 5 min | Confirme serviço, janela, IDs e saúde dos destinos. Com falha confirmada no Alloy e destinos locais saudáveis, aplique a seção 3. Sem os destinos, corrija o armazenamento e escale. |
| Apenas o Cloud apresenta 503, fila crescente ou ausência de dados e os sinais locais continuam chegando | Mantenha a API e o Alloy. Use as fontes locais, monitore a fila e recupere o destino. Reiniciar com envios pendentes pode descartar dados. Para 401/403, revise a credencial correspondente. |
| Regra em Error por duas avaliações de 1 min após a mudança, limite divergente ou roteamento incorreto | Restaure somente a configuração afetada. Para destinatário indevido, interrompa imediatamente a divulgação pela regra afetada conforme o processo do ambiente. Não aguarde novas avaliações. |

Um 404 isolado, uma regra legitimamente em Alerting ou um painel de P95 vazio sem tráfego não justificam rollback por si sós. Caso a falha ou seu vínculo com a mudança não esteja claro, preserve os dados, interrompa a mudança e escale.

## 2. Preparar o retorno

Execute na raiz de projeto-fastapi, com o mesmo projeto Compose da instalação. Se a instalação usa -p, repita o mesmo nome em todos os comandos. Preserve os volumes, a configuração anterior conhecida, os JSON de regras, o digest da imagem anterior e as referências às credenciais válidas em local protegido. Não copie tokens para o chamado.

```bash
docker compose ps
docker compose logs --since=10m --tail=100 api alloy
docker inspect api --format '{{.Image}}'
docker image inspect api-servidores:latest --format '{{.Id}}'
curl -fsS http://localhost:3100/ready
curl -fsS http://localhost:3200/ready
curl -fsS http://localhost:9090/-/ready
```

Para alterar só o destino OTLP, os dois IDs de imagem devem coincidir. Se divergirem, não prossiga com latest. Confirme e fixe a imagem aprovada. Tanto a ida como a volta recriam a API, causam uma breve interrupção e reinicializam a lista em memória. Suspenda as escritas e salve o estado antes de **cada** troca.

```bash
umask 077
registro=$(mktemp -d)
curl -fsS http://localhost:8000/servidores -o "$registro/antes.json"
python3 -m json.tool "$registro/antes.json"
```

Prossiga apenas com os dois registros iniciais inalterados ou com descarte explicitamente autorizado. O JSON é evidência para comparação. Não existe importação automática que preserve os IDs. Se houver cadastro a preservar ou a leitura falhar sem cópia confiável, interrompa e escale. Não execute `docker compose down -v`, não apague o WAL, não use o comando de exclusão de alertas para redirecionar a API.

## 3. Retornar ao fluxo local direto

**Caminho habitual** — API → Alloy → Loki e Tempo locais e Grafana Cloud. O Prometheus local coleta a API de forma independente.<br>
**Contingência** — API → Loki local em http://loki:3100/otlp/v1/logs e API → Tempo em http://tempo:4318/v1/traces. O SDK completa /v1/traces. O arquivo adicional [compose.local.yaml](../monitoring/rollback/compose.local.yaml) só substitui dois destinos da API.

```bash
local_api() {
  docker compose -f docker-compose.yml -f monitoring/rollback/compose.local.yaml "$@"
}
local_api config --quiet
local_api up -d --no-build --pull never --no-deps --force-recreate api
```

Se a validação falhar, não execute o segundo comando. A sobreposição é explícita. Use local_api para novas operações de Compose sobre a API enquanto durar a contingência. Uma chamada com apenas o arquivo base pode desfazer a troca. Não é necessário parar um Alloy saudável. Se ele estiver parado, os alertas de métricas no Cloud podem ficar sem dados. Os novos logs e traces enviados diretamente permanecem locais. Mantenha acompanhamento manual pelo Grafana local e comunique essa redução de cobertura.

**Se houver regressão de versão**, selecione o artefato anterior pelo digest verificado, restaure os arquivos compatíveis e valide com `docker compose config --quiet`. Recrie apenas o serviço alterado com `docker compose up -d --no-build --pull never --no-deps --force-recreate NOME_DO_SERVICO`, depois de conferir a configuração efetiva e a imagem local. Para Alloy com fila, aguarde a entrega e preserve alloy_data. Sem artefato conhecido ou com risco de perda não autorizado, interrompa e escale. O ensaio desta entrega não validou downgrade de binário.

## 4. Validar após cada troca

```bash
curl -fsS -D "$registro/cabecalhos" http://localhost:8000/servidores -o "$registro/depois.json"
cmp "$registro/antes.json" "$registro/depois.json"
grep -Ei '^HTTP/|^x-(request|trace)-id:' "$registro/cabecalhos"
curl -fsS http://localhost:8000/metrics | grep '^api_requests_total'
```

- Confirme HTTP 200, lista íntegra e novos X-Request-ID e X-Trace-ID. Divergência de cadastro exige manter as escritas suspensas e acionar o responsável.
- No Explore local (http://localhost:3000/explore), consulte `up{job="fastapi",instance="api:8000"}[1m]` em modo instantâneo. Exija duas amostras reais consecutivas de valor 1, posteriores à troca e espaçadas em cerca de 15 s. Confira o aumento de api_requests_total após repetir a chamada. Diferencie hora de avaliação de hora da amostra.
- No Loki local, procure `{service_name="api-servidores"} |= "ID_DO_TRACE" |= "ID_DA_REQUISICAO"` substituindo os IDs. No Tempo, procure o X-Trace-ID completo e confira o serviço. Use uma janela que contenha a chamada.
- Reavalie durante 5 min, comparando erros, latência e perdas com o período anterior. Se algum critério falhar, mantenha o incidente aberto. Se a troca piorar o serviço e a origem ainda estiver funcional, reverta apenas a última manobra. Não alterne repetidamente entre rotas.

## 5. Retomar o fluxo pelo Alloy

Quando a causa estiver corrigida, valide o coletor, os componentes e a saída remota. Se o Alloy estava parado, inicie-o com `docker compose start alloy` e aguarde a prontidão. Confirme estabilidade do destino e da fila por 5 min. Repita a proteção da seção 2 antes de recriar a API.

```bash
curl -fsS http://localhost:12345/-/ready
docker compose -f docker-compose.yml config --quiet
docker compose -f docker-compose.yml up -d --no-build --pull never --no-deps --force-recreate api
```

Repita a seção 4. No Cloud, confirme duas novas coletas com `up{job="fastapi",service_name="api-servidores"}`, novos logs e traces correlacionados e a saúde das quatro regras. O envio direto local não faz retroenvio de logs e traces ao Cloud. Registre a lacuna. Libere escritas e encerre após a equipe confirmar a operação esperada, sem regressões. Se falhar, retorne à última rota funcional, mantenha a cobertura local e escale.

## 6. Reverter alertas separadamente

Na pasta monitoring/alerting, com GRAFANA_TOKEN de conta de serviço, restaure os arquivos conhecidos da última versão funcional antes de executar:

```bash
python3 alerting.py apply --dry-run
# Prossiga apenas se a lista de mudanças corresponder à alteração autorizada.
python3 alerting.py apply
sleep 65
python3 alerting.py validate
```

Mantenha os mesmos UIDs. O script recusa sobrescrever um contato divergente. Nesse caso, interrompa, reconcilie o contato autorizado no Grafana e repita a simulação. Confirme as quatro avaliações saudáveis durante dois ciclos, o destinatário e a árvore global preservada. Não force o estado Normal em um incidente verdadeiro. Um teste de disparo com e-mail requer autorização e confirmação de recebimento.

**Desativação integral**, somente se autorizada e com monitoramento alternativo: rode `python3 alerting.py rollback --dry-run` e confira primeiro o plano. O comando sem --dry-run remove quatro regras, o contato exclusivo e a pasta se vazia. O script confere propriedade e referências antes da primeira exclusão. A API não é transacional. Em erro parcial, pare, releia o inventário e reconcilie com apply --dry-run antes de reaplicar. Confira a ausência dos UIDs retirados e a preservação das demais pastas, contatos e política global. Para reinstalar, siga o procedimento de aplicação e validação acima. Ao finalizar, execute `unset GRAFANA_TOKEN`.

O backup de 369 definições anteriores à limpeza não é uma cópia das quatro regras do projeto. A recuperação desse inventário é uma ação separada e não foi ensaiada. Consulte [alertas.md](alertas.md).

## 7. Resultado do ensaio e registro da decisão

Em 15/12/2026, a execução [otel-rollback-a96ffa1ab6](../monitoring/rollback/otel-rollback-a96ffa1ab6.json) usou réplicas da API, do Alloy, do Prometheus, do Loki e do Tempo em rede Docker interna. Um servidor de teste aceitou os envios externos. A instalação ativa, as credenciais do projeto e o Grafana Cloud ficaram fora do ensaio de troca de rota.

| Etapa | API e cadastro | Prometheus local | Loki e Tempo locais | Destino OTLP simulado |
|---|---|---|---|---|
| Via Alloy | 200 e dois registros iniciais íntegros | Dois valores 1 com intervalo de 15 s | Correlação confirmada | Log e trace presentes |
| Direto com Alloy parado | 200 e dois registros iniciais íntegros | Dois valores 1 com intervalo de 15 s | Correlação confirmada | Nenhum envio para o trace testado |
| Via Alloy restaurado | 200 e dois registros iniciais íntegros | Dois valores 1 com intervalo de 15 s | Correlação confirmada | Log e trace presentes |

Na simulação dos alertas, o inventário lido pelo MCP indicou quatro regras saudáveis, um contato dedicado e uma pasta sem outros recursos. O plano previu seis exclusões sem executar nenhuma operação de escrita real. Os 13 testes unitários passaram, incluindo cinco cenários de reversão com a API simulada. A simulação testou o retorno a um limite anterior, a desativação e reinstalação, a idempotência, a preservação de pasta com outro recurso e a recusa de remoção de regra alheia ou contato compartilhado.

Para reproduzir em um host com os contêineres de referência em execução, use os comandos a partir da raiz do projeto. O ensaio inspeciona os IDs das imagens locais e remove apenas os contêineres, a rede e os volumes temporários que criou. Não aplica a sobreposição à instalação ativa.

```bash
python3 monitoring/rollback/verify.py
python3 -m unittest discover -s monitoring/alerting/tests -v
```

A evidência comprova a troca e o retorno em laboratório. Não cobre observação contínua de 5 min, migração de dados alterados, indisponibilidade zero, downgrade de binário, restauração do inventário antigo nem exclusão e reinstalação reais no Cloud.

No chamado de mudança, registre responsável, autorização, versão de origem e destino, gatilho, hora de início, hora da retomada, requisição e trace de prova, últimas duas coletas, comparação de cadastros, lacunas conhecidas, decisão de encerrar ou escalar e aceite de quem opera a aplicação.
