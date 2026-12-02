# Decisões e contratos arquiteturais

| Assunto | Fonte versionada ou importada | Estado |
| --- | --- | --- |
| Base v1.0.1 | `origin/main` e tag `v1.0.1`, `cc7180d` | Publicada antes desta transferência. |
| EC01 continuidade | `jarvis/ec-01-execution-continuity` em `2f7bb2f`; `orchestration/contracts/continuity_snapshot.schema.json`, `mission.schema.json`, `execution.schema.json` | Código local, aceite EC1–EC4 **rejeitado** após B1–B4; EC5/EC6 não executados. |
| Redesenho EC01 | [artefato importado](source/design/ec01-authorization.html) | Direção aprovada, implementação não autorizada; claim ligado a missão, atividade, tentativa, rodada, worktree e tip verificado; journal append-only; consumo único não promete efeito exatamente uma vez. |
| J01 orçamento nativo | `jarvis/j01-native-provider-budget` em `6eb6558`; `provider.schema.json` e `provider-policy.json` | Contrato aceito; Copilot permanece bloqueado por unidade não verificada. Condição R4 de identidade sintética ainda aberta. |
| J02a limiar e frescor | `jarvis/j02a-budget-threshold` em `9577393`; `efficiency.py`, `providers.py` e testes | Contrato aceito com limites residuais; G-BI2 parcialmente aberto sem consumidor runtime. |
| J03a descoberta de testes | `jarvis/j03a-test-discovery` em `de53b7b` e WIP `03b21e5` | Primeiro checkpoint aceito com ressalvas; fixup interrompido e não aceito. |
| Reserva semanal | [política 95%](POLICY-95.md); `jarvis/weekly-budget-95` em `1486fa3` | Decisão confirmada; implementação local offline, sem revisão independente nem ativação. |

O padrão comum dos gates é **fail closed**: identidade, proveniência, frescor, ownership e todos os requisitos devem ser afirmados antes da admissão. Novos blocos de contrato somam restrições às existentes. Snapshot do chamador, rótulo de agente, arquivo presente ou quota aparente não concedem autorização de execução. Os contratos de código ficam nas respectivas branches; esta branch de importação contém apenas documentação e referências sanitizadas.
