# Gaps, dependências e critérios de aceite

O delta de incidentes é um inventário inicial. As contagens e estados abaixo refletem os checkpoints indicados; não extrapolam para resolução operacional.

| Gap | Dependência | Critério mínimo de aceite | Estado na transferência |
| --- | --- | --- | --- |
| G-BI1 reserva lógica por conta e concorrência | J02a, ownership EC01 | Duas missões que cabem sozinhas não podem consumir juntas; reserva órfã não libera capacidade sem reconciliação. | Não implementado. |
| G-BI2 limiar, salto e fechamento | J01 | Sem folga mensurável devolve fechamento; reset, salto e janela dominante impedem trabalho novo. | J02a aceito como contrato; runtime pendente. |
| G-BI3 idade real da amostra | J01 | Cache reapresentado não renova frescor; leitura futura ou velha defere. | J02a aceito offline. |
| G-BI4 unidade nativa | J01 | Nenhuma soma ou conversão entre unidades; desconhecida defere. | J01 aceito; Copilot não habilitado. |
| G-RM1 descoberta de testes | J03a | IDs coletados e executados; zero testes, ID ausente ou asserção sem efeito não aprovam. | WIP `03b21e5` não aceito; F1–F3 abertos. |
| G-RM2/RM3 auth e preflight | J03a | Sondas não interativas read-only, dependência, fixture, ownership, pico e fonte com PASS/FAIL/UNKNOWN. | Não implementados. |
| G-QI1/QI2 rastreabilidade e aceite por SHA | J03a | Cadeia contrato→invariante→contraprova→mutação→evidência completa; SHA novo invalida aceite afetado. | Não implementados. |
| G-TP1 lifecycle e roteamento | J02b, EC01 | Transições, claims, orçamento, handoff e reviewer independente validados antes do despacho. | Não implementado. |
| EC01 redesenhada | Decisão aprovada; autorização de implementação separada | B1–B4 e EC2/EC4 fechados por contraprovas; EC5/EC6 em ambiente permitido. | Código antigo rejeitado; circuito ativo. |
| J06 Incident Register | Evidências dos anteriores | IDs estáveis, ocorrência, causa, mitigação e prova posterior de resolução; sem contar mitigado como resolvido. | Não implementado. |

Aceite local de código, validação offline, revisão independente e aceite operacional são estados separados. Nenhum teste desta missão de sincronização foi executado para promover esses estados.
