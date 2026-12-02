# Roadmap de transferência — proposta, não aceite

Não foi encontrado um roadmap versionado e aprovado para v1.2, v1.3 e v2.0 nos artefatos locais inspecionados. A sequência abaixo organiza dependências já descritas na spec v1.1 e no delta de incidentes; os nomes de versão são **propostos** para planejamento no ChatGPT.

| Marco | Escopo sugerido | Gate antes de avançar |
| --- | --- | --- |
| v1.1 Operational Effectiveness | Fechar J03a; integrar J02b (reserva lógica, concorrência e consumo por conta), J03b (auth e preflight); reconciliar EC01 sob o redesenho aprovado. | Revisão por SHA, contraprovas, suíte alvo e evidência de não regressão. Circuitos de segurança não se abrem por quota. |
| v1.2 Evidence & Resource Control | J04: rastreabilidade contrato→invariante→teste→mutação→evidência e caducidade por SHA; preflight de recursos, dependências e fixtures. | Critérios obrigatórios identificados e executados no ambiente/revisão certos; bloqueios explícitos. |
| v1.3 Controlled Team Execution | J05: lifecycle Root/Executor/Revisor, ownership e handoff; EC5/EC6 somente depois da autorização de implementação do redesenho e das provas EC2/EC4. | Concorrência e efeitos externos reconciliados; revisão independente e piloto supervisionado. |
| v2.0 Operational Baseline | J06: Incident Register e prova de resolução; consolidar os três pilotos da v1.1 e preparar operação controlada. | Aceite operacional explícito, segurança, CI, compatibilidade e métricas reais. Merge, instalação e ativação são decisões separadas. |

Dependências principais: J01 → J02a → J02b; J01 → J03a → J03b → J04; EC01 redesenhada + J02b → J05; evidências dos anteriores → J06. A implementação EC01 em `2f7bb2f` foi rejeitada no aceite local; o redesenho aprovado é documental e não autoriza sua retomada. J03a em `03b21e5` é WIP não aceito.
