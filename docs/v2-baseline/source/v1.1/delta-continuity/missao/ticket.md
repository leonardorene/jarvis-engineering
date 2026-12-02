---
title: "EC-01 — Implementar Execution Continuity"
kind: ticket
status: 0
assignee: ""
comments: none
---

# EC-01 · Missão de implementação

**Proposta pronta para autorização.** Base auditada `v1.0.1` (`cc7180d`). Antes de editar, confirmar o SHA da base de integração do Jarvis. O HEAD da worktree que produziu a spec não é a base de implementação. Usar worktree Jarvis autorizada, confirmar ownership e quota fresca, preservar as worktrees e sessões Sinali. Uma missão ativa. R$ 0 adicional. [Contrato e aceite EC1–EC6](../)

## Implementar na ordem

1. **Contrato e elegibilidade.** Evoluir `orchestration/contracts/mission.schema.json` e `execution.schema.json` com IDs, vínculos, dependências, tentativas e evidência por critério. Preservar leitura/validação legada com versão explícita. Em `orchestration/intel/planner.py` preencher os vínculos, em `intel/readiness.py` calcular elegibilidade e propagar bloqueios, reaproveitando validação de DAG de `intel/graph.py`. Em `orchestration/validate.py` validar o handoff e impedir aceite com gate obrigatório pendente.
2. **Checkpoint e retomada.** Evoluir `orchestration/resilience.py` (`append_checkpoint`, `restore_checkpoint`, `recovery_plan`) e `orchestration/jarvis.py` (`emit`, `events`, `mission_state`). A cadeia existente referencia o snapshot imutável de execução. O log existente publica/checka o tip, mantém a visão de missão e serializa o claim da tentativa na mesma seção crítica de admissão. Se houver checkpoint órfão após interrupção, conciliá-lo por digest e identidade antes de admitir. Nenhum datastore adicional. Agregar falhas e aplicar circuito em cima dos registros preservados.
3. **Admissão e integração.** Em `orchestration/providers.py::admission` e `contracts/route-context.schema.json`, reusar observações de autorização, ownership, recursos e quota por janela. Aplicar piso de fechamento com `orchestration/efficiency.py::plan_budget` como extensão determinística, separando teto da rodada de reserva da conta. Prover leitura operacional pelo CLI `jarvis.py` e atualizar `orchestration/RUNBOOK-TRANSFER.md` com via manual sobre ferramentas nativas Traycer, sem alterar Traycer.
4. **Validação.** Estender `orchestration/tests/test_contracts.py`, `test_intel_readiness.py`, `test_resilience.py`, `test_platform.py` e `test_route_admission.py` para EC1–EC4, mais suites existentes de orchestration e smoke do CLI. Registrar fixture original sanitizada, controle positivo, contraprova, revision e resultado. Separar EC5 e EC6 sob autorização operacional específica.

## Entrega

Diff pequeno com escopo acima, resultados por EC e SHA, checkpoint reproduzível, estado por critério, razões de defer e próxima ação. Relatar três estados de capacidade separadamente: implementação, integração Traycer e comportamento observado. P3/P4 completos, coleta de recurso P2, pilotos e release ficam fora da execução inicial desta missão. Sem alterar Sinali, Linear, configuração global, merge ou release. Pausar em falha de integridade, efeitos incertos, quota ou conflito de ownership, preservando evidência. E1 é contexto para piloto financeiro, sem dependência para EC-01.
