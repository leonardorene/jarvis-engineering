# Jarvis 2.0 — baseline de transferência

Este diretório transfere documentos e referências sanitizadas ao repositório privado. A branch `jarvis/v2-baseline-import` parte de `origin/main` em `cc7180d415df21f5ff74af72bc784d48e346795d` e **não incorpora código** de EC01, J01, J02a, J03a ou da política semanal; cada implementação preserva seu próprio histórico na branch indicada no [manifesto](../../BASELINE-MANIFEST.md).

## Fontes e estado

- [Spec v1.1](source/v1.1/spec.md), [delta de continuidade](source/v1.1/delta-continuity/spec.md), [ticket EC01](source/v1.1/delta-continuity/missao/ticket.md) e [checkpoint documental](source/v1.1/delta-continuity/missao/resultado-ec01/checkpoint.md): cópias dos artefatos locais, sem reinterpretação de seu estado original.
- [Redesenho EC01](source/design/ec01-authorization.html): direção arquitetural aprovada, **implementação separadamente não autorizada**; circuito de rework permanece ativo.
- [Delta de incidentes v1.1](source/design/v1.1-incidents.html): backlog aprovado como direção; inventário inicial de 12 incidentes, não retrospectiva exaustiva nem prova de resolução.
- [Política semanal de 95%](POLICY-95.md): decisão posterior que substitui as referências semanais de 80% nos documentos históricos. Janelas curtas preservam seus limites.
- [Roadmap proposto](ROADMAP.md), [decisões e contratos](DECISIONS-CONTRACTS.md), [gaps e aceite](GAPS-ACCEPTANCE.md), [aprendizados](LEARNINGS.md) e [referência sanitizada SPT-95](spt95-safe-reference/README.md).

Os artefatos originais são contexto histórico. Seu texto de 80% para a janela semanal foi superado pela decisão de 95%. Nenhuma cópia neste diretório autoriza ativação, retomada de missão suspensa, mudança em Sinali, merge ou release.
