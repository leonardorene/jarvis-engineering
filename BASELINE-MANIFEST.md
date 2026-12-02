# Jarvis 2.0 — manifesto de transferência

**Escopo:** repositório privado `leonardorene/jarvis-engineering`. Baseline remota `origin/main`/`v1.0.1` = `cc7180d415df21f5ff74af72bc784d48e346795d`. A branch de importação contém apenas documentação e referências sanitizadas. Nenhuma branch foi integrada à `main`, nenhum release foi ativado e missões suspensas continuam suspensas.

## Branches e estado

Cada branch local abaixo deve corresponder à remota homônima `origin/<branch>` no SHA exato indicado. O recibo de verificação remota está na resposta da missão; o SHA **desta própria branch de importação** não pode constar imutavelmente no commit que contém este arquivo, por autorreferência. Verifique-o com `git ls-remote origin refs/heads/jarvis/v2-baseline-import`.

| Branch local → remota | SHA publicado | Implementação | Validação / revisão / aceite |
| --- | --- | --- | --- |
| `claude/jarvis-v1-release-evidence` → `origin/claude/jarvis-v1-release-evidence` | `db1507d1431c7108566c1162917c53d3d2b9b0ab` | Gate de proveniência v1.0, histórico anterior à v1.0.1 | Integrado por outra linha de merge em `main`; preservar SHA histórico. Não é nova ativação. |
| `codex/jarvis-v1-route-admission` → `origin/codex/jarvis-v1-route-admission` | `bde4ffe3c9d94c34ee9392fd53517538bb58890b` | Gate de admissão v1.0, histórico anterior à v1.0.1 | Integrado por outra linha de merge em `main`; preservar SHA histórico. Não é nova ativação. |
| `jarvis/ec-01-execution-continuity` → `origin/jarvis/ec-01-execution-continuity` | `2f7bb2f4e49ff0e8d1158507666d5ba21933308f` | EC1–EC4 implementados localmente; EC5/EC6 NOT RUN | 375 testes e smoke 7/7 no checkpoint; revisão independente **rejeitou aceite local** por B1–B4. Circuit breaker ativo. |
| `jarvis/j01-native-provider-budget` → `origin/jarvis/j01-native-provider-budget` | `6eb6558c0dea2e9ed8cb83ca734d2d941e90e30d` | Contrato de orçamento nativo | Aceite definitivo do contrato após revisão independente; 391 testes locais. Copilot não habilitado; condição R4 aberta. |
| `jarvis/j02a-budget-threshold` → `origin/jarvis/j02a-budget-threshold` | `957739303462e775a6e0fd90c041fed073a70b8c` | Limiar/viabilidade e frescor da amostra | Contrato aceito após fixup; 422 testes e smoke locais; G-BI2 parcialmente aberto sem consumidor runtime. |
| `jarvis/j03a-test-discovery` → `origin/jarvis/j03a-test-discovery` | `03b21e537b3571bcaccb56b104353cf861b0b729` | Descoberta de testes, fixup interrompido | `de53b7b` aceito com ressalvas; tip `03b21e5` é **WIP não aceito**, testes podem estar incompletos; F1–F3 abertos. |
| `jarvis/weekly-budget-95` → `origin/jarvis/weekly-budget-95` | `1486fa342e857cd4934d9cba68add0c4da4ec3d1` | Política semanal 95% incorporada offline sobre J02a | Decisão do dono confirmada; 425 testes offline, contract check e smoke locais; sem revisão independente, J02b ou ativação. |
| `jarvis/v2-baseline-import` → `origin/jarvis/v2-baseline-import` | Consultar ref remoto (autorreferência deste manifesto) | Apenas documentos e referências sanitizadas | Scan de publicação e diff; nenhuma suíte extensa desta missão. Não confere aceite operacional. |

## Dependências e bloqueadores

`v1.0.1 → J01 → J02a → J02b`; `J01 → J03a → J03b → J04`; `EC01 redesenhada + J02b → J05`; evidências anteriores → `J06`. J02b depende de ownership/integração EC01. O redesenho EC01 foi aprovado como direção, **sem autorização de implementação**. O salto de quota INC-0001 manteve Gap Closure suspensa; a decisão de 95% não a reinicia. O Copilot continua sem unidade nativa verificada. Não foi localizado roadmap aprovado e versionado para v1.2/v1.3/v2.0; [ROADMAP.md](docs/v2-baseline/ROADMAP.md) é proposta de transferência.

## Contratos, documentos e comandos

- Código e contratos por branch: `orchestration/contracts/provider-policy.json`, `provider.schema.json`, `mission.schema.json`, `execution.schema.json`, `continuity_snapshot.schema.json`, `orchestration/providers.py`, `efficiency.py`, `resilience.py`, `scripts/test_discovery_gate.py`. Não foram combinados nesta branch.
- Documentos importados: [índice](docs/v2-baseline/README.md), [decisões](docs/v2-baseline/DECISIONS-CONTRACTS.md), [gaps e aceite](docs/v2-baseline/GAPS-ACCEPTANCE.md), [política 95%](docs/v2-baseline/POLICY-95.md), [aprendizados](docs/v2-baseline/LEARNINGS.md), [referência sanitizada SPT-95](docs/v2-baseline/spt95-safe-reference/README.md).
- Validação local por checkout e SHA corretos: `python3 -m unittest discover -s orchestration/tests -q`; `python3 scripts/check_contract.py`; `python3 orchestration/jarvis.py smoke`; `git diff --check`. Executar suites de código apenas em uma branch de implementação. Esta sincronização não as repetiu.
- Linux/macOS: resultados anteriores são por checkpoint e ambiente, não portáveis automaticamente. Há evidência de Memory Core em macOS/Python 3.14 e container Linux/Python 3.12 sob `orchestration/evidence/ci-incident-memory-core/`; testes que dependem de ferramentas de host, Docker, Traycer, chaves ou paths locais exigem preflight separado. Os scripts SPT-95 importados são referência não executável e não foram testados aqui.

## Inventário e segurança da publicação

Todos os worktrees Git ligados ao repositório foram inspecionados e estavam limpos antes da importação. Specs e desenhos fora do Git foram copiados para `docs/v2-baseline/source/`; arquivos operacionais de `spt95/safe/` foram sanitizados, com `pw.sh`, allowlist real e logs excluídos. A varredura dos objetos locais candidatos não detectou segredo, dump, `.env` ou binário; emails de fixture `example.invalid` e custo incremental R$ 0 foram revisados. A cópia de importação deve passar por nova varredura do diff e do histórico antes de push. Não há alteração não commitada de código a publicar; a documentação fora do Git foi capturada apenas nesta branch.

**Evidência:** implementação, teste local, revisão independente e aceite operacional permanecem colunas distintas. Um SHA publicado significa somente disponibilidade no GitHub privado.
