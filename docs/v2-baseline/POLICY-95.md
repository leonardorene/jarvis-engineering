# Política semanal global de 95%

**Status:** decisão confirmada por Leo em 2026-12-01; Writer canônico `499ce219882e186335b3`. Aplica-se a missões Jarvis em providers cuja janela semanal é medida em percentual nativo.

| Uso semanal | Regra |
| --- | --- |
| `<80%` | Operação normal. |
| `80% ≤ uso <90%` | Economia e priorização de entregas. |
| `90% ≤ uso <95%` | Somente incrementos cujo orçamento completo, margem de latência e encerramento caibam na capacidade restante. |
| `uso ≥95%` | Suspender novas execuções; concluir apenas segurança e preservação de checkpoints. |

A reserva semanal padrão é **5%**. Limites das janelas curtas, budgets individuais, concorrência, circuit breakers e segurança continuam vinculantes. Unidades nativas diferentes, como as do Copilot, não recebem conversão percentual arbitrária. A política não retoma missões suspensas por incidentes de segurança.

O commit local `1486fa342e857cd4934d9cba68add0c4da4ec3d1` na branch `jarvis/weekly-budget-95` é implementação **offline** derivada de J02a. Sua admissão automática entre 90% e 95% permanece em defer até J02b fornecer um plano completo e validado. Testes locais e smoke não representam ativação; a revisão independente e os gates de runtime permanecem pendentes. Este documento substitui apenas as regras semanais de 80% que ainda aparecem nas fontes históricas de v1.1.
