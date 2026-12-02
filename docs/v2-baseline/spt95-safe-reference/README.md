# SPT-95 `safe/` — referência sanitizada

Fonte somente leitura: `~/dev/projects/Sinali.worktrees/_e2e-local-tools/spt95/safe/` em 2026-12-01. Esta cópia contém **16 arquivos de referência não executáveis** (`*.reference`), preservando a lógica dos guards e testes sem copiar configuração operacional. Os originais e a execução vigente da OD2 não foram alterados.

Sanitização aplicada: caminhos absolutos viraram `__LOCAL_PATH_OMITTED__`; nomes de bancos, usuário e owner da missão viraram exemplos; o nome do container foi omitido; o subcaso A7 que consultava o servidor real foi removido da cópia. `pw.sh`, `allowed-databases.txt`, logs, resultados brutos e outros estados locais não foram importados. Arquivos terminam em `.reference`, não são scripts prontos para executar e não receberam permissão executável.

| Mecanismo | Referências | Contraprova determinística existente |
| --- | --- | --- |
| Ambiente e ownership de banco | `guard.sh`, `owner-check.sh`, `create-db.sh`, `provision.sh` | Banco ausente da allowlist ou com owner errado defere; falha de criação impede comentário, autorização e migração. |
| Rede e processo | `strict-net-guard.js`, `shims/*`, `run-with-switch.sh` | Porta compartilhada/hostname é recusada antes da conexão; grupo de processos deve esvaziar antes de restaurar switch. |
| Wrappers e escrita | `admin-psql.sh`, `switch.sh`, `write-report.sh` | `psql` rejeita host, porta e banco divergentes; relatório preserva texto literal sem substituição de comando. |
| Provas | `test.sh`, `test-guarantees.sh` | Injeções `GUARD_UNDER_TEST`, `RUNNER_UNDER_TEST` e `SAFE_STAGED` permitem testar candidatos em sandboxes descartáveis. |

Os arquivos locais `test-results-final.txt` e `test-guarantees-results.txt` relatam, respectivamente, **56 PASS/0 FAIL** e **39 PASS/0 FAIL**. São resultados históricos, não repetidos nesta transferência. `test-guarantees.sh` também continha o subcaso A7 de leitura do servidor; ele foi omitido desta referência e não pode ser contado como reproduzido aqui.

## Contraprovas por mutação

O diretório `safe/` contém os testes e pontos de injeção, mas **não contém um script ou resultado de execução de mutações**. A matriz abaixo registra como esses testes podem desafiar cada guarda em cópia descartável; todas as mutações estão **NOT RUN** nesta missão.

| Mutação proposta em cópia | Probe existente | Falha esperada |
| --- | --- | --- |
| Remover a comparação de owner ou allowlist de `guard.sh` | `test-guarantees.sh` parte A, via `SAFE_STAGED` | Banco não autorizado passa; teste deve falhar. |
| Permitir porta compartilhada em `strict-net-guard.js` | `test.sh` parte 4, via `GUARD_UNDER_TEST` | Conexão proibida é observada ou decisão de porta muda; teste deve falhar. |
| Autorizar `psql` com `-h`, `-p` ou outro banco | `test.sh` parte 5 | Argumento proibido chega ao stub; teste deve falhar. |
| Continuar provisionamento após falha de criação | `test-guarantees.sh` parte B | Comentário, allowlist ou migração é acionado; teste deve falhar. |
| Restaurar switch antes de encerrar descendentes | `test-guarantees.sh` parte C, via `RUNNER_UNDER_TEST` | Descendente ainda vivo reabilita switch ou restauração precoce é detectada. |

Essas referências não devem ser usadas como fixture operacional de Jarvis. Para reaproveitar o desenho, reconstrua um teste isolado com alvos descartáveis, revise cada porta e contrato e obtenha autorização própria para qualquer interação com Sinali.
