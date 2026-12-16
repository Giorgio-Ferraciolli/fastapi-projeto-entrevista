# Falha de destino e reinício do Alloy

## Como reproduzir

Na raiz do projeto, com Docker disponível e os contêineres api e alloy em execução, use Python 3.9 ou superior.

```bash
python3 monitoring/alloy/tests/run.py
python3 monitoring/alloy/tests/run.py --drain
python3 monitoring/alloy/tests/summarize.py monitoring/alloy/tests/alloy-lab-*.json
```

Cada execução cria uma rede Docker interna, um volume e dois contêineres temporários com nomes exclusivos. O script usa os IDs das imagens locais e monta [config.alloy](../monitoring/alloy/config.alloy) somente para leitura. Não carrega o arquivo .env, não publica portas nem acessa o Grafana Cloud. O destino usa Python e os tipos protobuf da imagem da API. Não requer o aplicativo FastAPI para gerar tráfego. O script remove os recursos temporários ao terminar. Em caso de interrupção forçada, procure somente o prefixo único impresso no início.

O destino de laboratório responde 503 para remote_write e OTLP durante a falha. A coleta e as réplicas dos destinos locais de logs e traces permanecem disponíveis. A série probe_sequence incrementa a cada scrape. O receptor decodifica o bloco Snappy e lê os valores de Sample no protobuf do Prometheus. Para OTLP, correlaciona um log, um span e um ponto de métrica por etapa usando o mesmo marcador. Um HTTP 200 de entrada no Alloy não garante entrega ao destino.

1. Confirmar entrega de referência para os quatro caminhos.
2. Bloquear o destino por HTTP 503 até observar retries em todos os caminhos. Restaurar e aguardar o reenvio.
3. Repetir a falha até observar pelo menos duas coletas e duas tentativas recusadas de remote_write. Uma tentativa pode bloquear lotes seguintes do mesmo shard.
4. No modo padrão, reiniciar a réplica com o mesmo volume e restaurar o destino após a primeira coleta. Com `--drain`, restaurar o destino e aguardar o aceite de todos os marcadores antes de reiniciar.
5. Confirmar a entrega de dados novos e aguardar mais 65 segundos. O teste sinaliza falha para scrapes sem aceite com pelo menos 10 segundos de idade ou perda OTLP fora da janela de reinício. Com drenagem, nenhuma perda é aceita. Duplicações são reportadas separadamente.

## Limites da configuração

- [OTLP HTTP](https://grafana.com/docs/alloy/latest/reference/components/otelcol/otelcol.exporter.otlphttp/) usa fila em memória por padrão, com capacidade de 1.000 requisições em espera, 10 consumidores e sem armazenamento persistente configurado. O retry começa em torno de 5 s, cresce por fator 1,5 com variação aleatória e intervalo nominal máximo de 30 s. O limite padrão de tentativas por lote é 5 min de tempo decorrido. A fila pode saturar antes desse prazo. Um processo reiniciado perde o conteúdo em memória.
- [Prometheus remote_write](https://grafana.com/docs/alloy/latest/reference/components/prometheus/prometheus.remote_write/) usa WAL sob /var/lib/alloy/data. O Compose monta alloy_data nesse caminho. A documentação indica truncamento a cada 2 h e retenção mínima de 5 min e máxima de 8 h. Esses valores regulam limpeza e não garantem reenvio de cada amostra em qualquer tipo de reinício.
- O ensaio mede o aceite HTTP no destino sintético. Não avalia persistência interna do Grafana Cloud, erros permanentes de autenticação, fila cheia, disco cheio, falhas prolongadas, comportamento do SDK da API enquanto o Alloy está parado ou recuperação de dados nunca coletados. Os limites de tempo e capacidade acima são documentais, não foram esgotados no teste.

## Resultado de 15/12/2026

Alloy v1.22.0, revisão 3e1d273, com a imagem usada no projeto. Os relatórios registram o ID da imagem, hash da configuração, horários Unix, marcadores, códigos HTTP e mensagens do WAL. A coluna de perda considera amostras efetivamente coletadas ou aceitas pelo Alloy. O projeto não definiu tolerância numérica de perda.

| Cenário | Destino em 503 | Reinício | Resultado |
|---|---:|---:|---|
| Falha curta, duas execuções | 13,34 s e 14,43 s | Nenhum | Todas as sondas reenviadas, último aceite até 11,40 s após retorno |
| [Reinício durante a falha](../monitoring/alloy/tests/alloy-lab-0e6a91a6ba.json) | 59,27 s | 10,28 s | 7/10 coletas entregues e 3/4 marcadores por sinal OTLP. O teste terminou com código 1 |
| [Entrega confirmada antes do reinício](../monitoring/alloy/tests/alloy-lab-b9bccf51d4.json) | 29,30 s | 0,31 s | 10/10 coletas e 4/4 marcadores por sinal OTLP entregues. Código 0 |

Durante o reinício com falha, o Alloy registrou descarte de um log, um span e um ponto OTLP por interrupção do exportador no shutdown. As cópias locais de logs e traces foram aceitas nos dois testes. O remote_write concluiu a leitura do WAL em 19,56 s, mas os valores 3, 4 e 5 ficaram ausentes no destino até o fim da observação. O valor 3 havia sido coletado cerca de 1,5 s antes do segundo bloqueio e ainda estava pendente. O destino voltou a receber a partir do valor 6. O ensaio demonstra a lacuna, sem determinar se a causa foi encerramento forçado, política de replay ou outro mecanismo. Não houve aceites duplicados dos marcadores nos dois ensaios finais.

Em ambas as execuções, o maior intervalo entre scrapes foi de 30 s, equivalente a uma oportunidade de coleta perdida em relação aos 15 s habituais. O WAL não pode reconstruir uma medição que não ocorreu. A drenagem evitou perda dos itens coletados neste teste, mas não garante continuidade do scrape.

### Procedimento para manutenção planejada

1. Se houver erros 503 ou retries ativos, adie o reinício. Restabeleça o destino e confira o avanço do último timestamp enviado, os itens pendentes de remote_write e as filas dos exportadores OTLP em /metrics do Alloy. Confira também o aceite no destino, pois um lote pode estar em trânsito.
2. Reinicie apenas depois de confirmar a entrega. Preserve o volume de dados. Verifique /-/ready, as mensagens de replay do WAL, dropped_items e o primeiro scrape recebido após a subida.
3. Se não puder aguardar, registre a janela, compare o último ponto antes da falha com o primeiro após o retorno e trate a lacuna como possível perda. Para tolerar reinício sob falha, avalie fila OTLP persistente, tempo de encerramento e replay do remote_write em novo ensaio antes de mudar a configuração. Para coleta sem interrupções, avalie redundância com deduplicação.

A primeira rodada exploratória em tests/exploratory usava nomes de série variáveis e contava marcadores de obsolescência. Ela não serve para medir duplicações. Duas tentativas intermediárias expiraram por exigir que dois valores diferentes chegassem ao destino bloqueado. O teste final contabiliza a coleta mesmo quando o primeiro lote impede o envio do seguinte.
