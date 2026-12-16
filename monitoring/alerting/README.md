# Alertas da API de servidores

Execute na pasta `monitoring/alerting` com Python 3.9 ou superior. Não há pacotes adicionais. O arquivo `config.json` identifica a stack e a pasta. Revise também os UIDs e URLs nas regras antes de mudar de ambiente.

## Acesso

Na primeira configuração, copie `config.example.json` para `config.json` e `notifications/contact-point.example.json` para `notifications/contact-point.json`. Preencha a URL HTTPS da stack sem barra final, o namespace e o e-mail autorizado. Os dois arquivos locais ficam fora do Git. Os testes offline usam os exemplos quando não há configuração local. O script monta a URL do painel a partir do caminho nas regras.

Use um token de conta de serviço do Grafana da stack, com leitura de pasta, regras, políticas, receivers e consulta ao Prometheus. Para aplicar, permita criar pasta, criar o contact point e gerenciar regras. Para o teste real, inclua exclusão de regra e acesso ao histórico. Restrinja a conta à pasta quando possível. Os tokens de ingestão do Alloy não servem para provisionar alertas.

```bash
cd monitoring/alerting
python3 -m unittest discover -s tests
read -rsp 'Token do Grafana: ' GRAFANA_TOKEN
export GRAFANA_TOKEN
python3 alerting.py validate
python3 alerting.py apply --dry-run
python3 alerting.py apply
python3 alerting.py validate
python3 alerting.py lifecycle
unset GRAFANA_TOKEN
```

O comando `validate` só faz GET. Confere pasta, contact point, endereço, roteamento direto, execução PromQL e definição completa das quatro regras. Uma consulta válida com zero séries é exibida como tal. O comando apply configura o e-mail diretamente nas quatro regras. Apenas o teste lifecycle sem --notifications exige que o destino global empty esteja sem integrações e sem rotas. A comparação ignora parâmetros de apresentação adicionados pelo Grafana e normaliza minutos. Atualizações usam resourceVersion. Nenhum comando exclui regras alheias para reconciliar o inventário.

O teste `lifecycle` cria uma regra com UID único, intervalo de 30 s e espera de 1 min. Dura cerca de cinco minutos. Usa o relógio do Prometheus e exige relógio local sincronizado. O bloco finally remove a regra mesmo se o teste falhar. Após encerramento forçado, confira o UID impresso e o label test_id antes de remover manualmente apenas essa regra.

## Notificações

O contact point fastapi-observability-email usa o endereço configurado em `notifications/contact-point.json`. Os arquivos em `notifications/` definem o destinatário e o roteamento direto SimplifiedRouting. O script preserva a árvore global. Em caso de divergência no contact point existente, a automação interrompe a operação para evitar sobrescrita.

O comando `python3 alerting.py test-email --notifications` gera um disparo real com identificação única e recuperação. Pode enviar e-mails. O histórico de estados prova apenas o disparo. O script consulta o histórico de notificações e exige sucesso para firing e resolved. Procure pelo título com timestamp no e-mail do destinatário, inclusive no spam. Registre IDs e horários de cada mensagem. Sem esses registros, a entrega permanece não confirmada.

## Rollback

Consulte primeiro o [plano de rollback](../../docs/rollback.md). Trocar o caminho da telemetria não exige apagar alertas. Para desativar todo o conjunto, simule com `python3 alerting.py rollback --dry-run`. Com autorização explícita e monitoramento alternativo, use `python3 alerting.py rollback`. O script verifica a propriedade, as referências de uso do contato e o conteúdo da pasta antes da primeira remoção. Se o contato estiver compartilhado ou as referências não puderem ser verificadas, interrompe a operação. A sequência não é transacional. Se uma chamada falhar, revise o inventário antes de reaplicar. O script remove as regras conhecidas, depois o contact point dedicado e a pasta se estiver vazia. Não usa exclusão forçada. Para retornar a uma versão anterior dos thresholds, recupere os JSON daquela versão e execute apply e validate.

O rollback não restaura as regras antigas da organização. Consulte [a documentação operacional](../../docs/alertas.md) para o backup da limpeza inicial.
