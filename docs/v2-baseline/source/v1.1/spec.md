---
kind: spec
title: "Jarvis v1.1 — Operational Effectiveness"
comments: none
---

# Jarvis v1.1 — Operational Effectiveness

**SDD inicial · proposta para revisão · baseline v1.0.1, cc7180d415df21f5ff74af72bc784d48e346795d**

Objetivo: aumentar o número de critérios aceitos por rodada e reduzir trabalho interrompido, repetido ou desnecessário. Preservar a segurança da fábrica e a integridade das evidências. A unidade de avanço é um critério verificável, com dependências, dono e revisão explícitos.

Modo da rodada: auditoria e planejamento. Fontes: tag local v1.0.1, registros operacionais do Obsidian e telemetria de leitura do host. Custos incrementais permitidos: R$ 0. Usar infraestrutura, contratos, scripts, ambientes autorizados, Traycer e Writer existentes. Decisões passam primeiro pelas regras determinísticas. Revisão humana para semântica de produto, ambiguidade financeira e transferência de responsabilidade. LLM opcional apenas para desafio semântico independente com evidência, capacidade e quota verificadas.

A spec e os pilotos são propostas. Execução futura exige autorização específica. Escopo exclui mudanças no Sinali/Linear, ambiente de produção, merge, release, ativação global, novos serviços, filas, daemon, agentes persistentes e limpeza de disco nesta rodada.

## Base e limites da evidência

- B0 — Tag local v1.0.1, merge PR #8 corrige o crash do histórico de roteamento. HEAD da worktree atribuída é 446360d. A auditoria leu os objetos da tag. `orchestration/FINAL-RC.md` registra 47 casos de admissão e 79 de proveniência na linha do RC. São precedentes offline, sem nova execução ou prova dos pilotos.
- E95 — Obsidian, Sinali Knowledge Log, c832f17455d206844c99. Revisão estática em Payment 5936a3d identificou comparação de destino antes de preenchê-lo, possível ciclo refund/hold e teste P3 baseado em texto com método inexistente. Plano de admissão registrou quatro de cinco caminhos chamando o provedor antes de gravar e checkout sem restrição a cartão. Evidência vinculada à revisão, sem incidência financeira confirmada.
- E82 — Mesmo log, entradas 50ddb1980f374ed6aab2, 3cb35c5cb2c4922f1ec4, 692f0d59bb72fdad7d57, 0fd263294f5c26404662 e f64e244bc3122e6b8af5. Bloqueios de device e browser coexistiram com progresso determinístico. A configuração Android evoluiu de AVD ausente para tentativas de build. Três tentativas, zero teste funcional e mínimo amostrado de 9,89 GiB. Gradle frio e configuração de assinatura contribuíram. As notas usam título 30/11 e citam medições de 01/12. São checkpoints históricos. QA 835e0ad e PR #91 sustentaram L3 histórico, com L4 pendente.
- ED — Mesmo log, bd699defdfc54a50a55e. Após manutenção seletiva, df ficou em 21.950.884 KiB, 1.117.788 KiB abaixo de 22 GiB. Caches e runtimes liberados trazem custo de reconstrução. Registro complementar do Codex documenta limpeza anterior que atingiu build e .dart_tool do SPT-10 durante gravação ativa. Presença de processo, caminho aberto e espaço alocado são sinais complementares.
- EW — Mesmo log, 61aa2a5396fe2d30e16b e auditoria WIP de 30/11. 14 cards formais, 15 trabalhos conhecidos com SPT-95 fora do WIP formal. Sete aguardavam validação, três parciais, quatro bloqueados, zero comprovadamente prontos para Done. É uma fotografia histórica.
- EA — Mesmo log, 30b255b0a23f92c826b2, 0eba4be382956390fe2b, 3067fff76e222a1f7e2f e 19f92449a38cf93dfb37. Dois retornos automáticos observados, uma entrega aceita. O primeiro executor, folderless, teve escrita recusada. O segundo, com cwd real, passou. A causalidade não foi isolada. Transferência cooperativa no mesmo provedor e recuperação com indisponibilidade simulada tiveram amostra pequena. Custo, tokens e latência desconhecidos. Registro histórico no Sinali, com evidência complementar na pasta `orchestration/evidence/` da tag.
- EQ — `orchestration/FINAL-RC.md` registra invasão da reserva operacional por 1 p.p. e seis rodadas de revisão do gate. Histórico do Codex registra checkpoint de executor em 74% e conta em 81%. Causa provável: agregação e atraso da amostra. Atribuição por agente indisponível.
- EE1 — Evidência Stripe E1 exata pendente de recuperação. Usar E95 como motivação independente. O piloto financeiro depende da fonte E1 e da verificação de revisão, ambiente, invariantes e resultados antes de registrar conclusões sobre E1.
- EM — Arquivos do projeto Jarvis Orchestrator e índice do vault retornaram EDEADLK com flag dataless. O log local do Sinali e notas compartilhadas estavam legíveis. A lacuna de leitura limita o inventário de aprendizados canônicos.

## Auditoria de capabilities e backlog

A ordem abaixo é a prioridade de produto. A reserva mínima entra desde o primeiro incremento. Os itens podem evoluir os mesmos componentes, com mudanças separadas e verificáveis.

### P1 · Blocker Isolation e Execution Continuity

- Base: `intel/graph.py` calcula dependências e conflitos, `intel/readiness.py` classifica issue, `intel/planner.py` gera missão, `resilience.py` verifica checkpoints e recuperação. Retorno Traycer e transferência cooperativa já foram observados em drills.
- Gap e causa provável: E82 mostra critérios locais que progrediram enquanto device e browser bloqueavam outros. Um estado por issue e gates por missão não expressam quais critérios podem seguir. EA delimita transferência manual e recuperação simulada.
- Evolução: usar critérios e etapas da missão com ID estável, pré-requisito, escopo, classificação do bloqueio, evidência, responsável, condição de desbloqueio e próxima ação. Emitir conjunto elegível e bloqueado via readiness. Retomar do checkpoint validado após confirmar SHA, escopo, ownership, evidência e admissões atuais. Preservar os caminhos existentes de transferência e recuperação.
- Aceite/contraprova: bloquear Android e prosseguir com diagnóstico local ou Web autorizado e independente. Bloquear ambos quando dependência, autorização ou prova compartilhada falha. Rejeitar checkpoint adulterado, desatualizado ou pertencente a outra missão. Primeiro retorno real comprova apenas a forma de retomada exercitada.
- Métricas: critérios elegíveis executados com outro bloqueado / critérios elegíveis sob bloqueio parcial, minutos de bloqueio até próxima ação útil, passos já aceitos repetidos e bypass de gate compartilhado.

### P2 · Resource Management, Build Preflight e Retry Admission

- Base: `providers.admission` avalia capacidades, escopo e disponibilidade. `intel/readiness.py` recebe gates disponíveis. Lifecycle Traycer e scripts de build existentes coletam diagnósticos. `installer/install.py preflight` trata instalação do Jarvis. `scripts/repeat_test.py` limita repetição diagnóstica.
- Gap e causa provável: E82 e ED mostram disponibilidade nominal com falta de target, segredo de build ou espaço de pico. Verificação estática e amostragem esparsa podem perder pressão simultânea. Tamanho alocado e ausência em lsof isoladamente não estabelecem recuperabilidade.
- Evolução: acrescentar observação de operação ao contexto de admissão existente. Confirmar build/revisão, SDK, target e assinatura por presença autorizada sem expor valores, bytes livres, pico quente/frio estimado, margem de amostragem, RAM/pressão, cargas concorrentes e propriedade dos paths. Admitir quando livre − pico adicional − margem ≥ piso, com exclusão mútua de build pesado no piloto. Reusar somente build ligado a revisão, flavor, toolchain, configuração e identidade do artefato. Registrar fingerprint do erro e mudança de condição. Após falha, admitir no máximo uma nova tentativa por rodada e somente com causa tratada ou pré-requisito comprovadamente alterado. Falha estrutural, estimativa desconhecida ou telemetria stale resulta em defer com checkpoint.
- Aceite/contraprova: alvo ausente, assinatura requerida ausente, pico insuficiente, carga concorrente ou repetição sem mudança têm decisão defer. Build quente compatível com margem comprovada é elegível. Espaço ou processo não autoriza limpeza. Regressão de margem durante operação aciona parada segura.
- Métricas: builds iniciados que chegam ao cenário / builds iniciados, tentativas repetidas sem alteração, GiB mínimos e pico adicional medido, minutos de setup, violações do piso e artefatos ativos afetados.

### P3 · Design Challenge e Invariant Consumer Coverage

- Base: `intel/risk.py`, `planner.py`, `quality-policy.json`, `execution.schema.json` e harness selecionam gates e revisão independente. Matriz de proveniência tem controles positivos e mutações.
- Gap e causa provável: E95 mostra comportamento de borda e caminhos de consumo ausentes em teste/revisão, além de teste de texto que não executava o método. O gate atual registra a categoria da prova e não enumera consumidores do invariante. E1 ainda requer fonte na auditoria.
- Evolução: no contrato vigente de missão/evidência, identificar invariante, produtores, consumidores reais, condição de falha, referência de código no SHA e resultado observável. Enumerar por análise determinística e validar semântica em revisão independente antes de implementar. Desafiar ordem de escrita/efeito, repetição, estados terminais/intermediários e caminho alternativo. Permitir N/A fundamentado.
- Aceite/contraprova: consumidor omitido, sutura que só verifica texto ou contraprova sem efeito observável impede aceite. Controle positivo prova caminho nominal. Alterar em ambiente descartável a ordem ou estado terminal de um único caminho deve causar falha observável no teste daquele consumidor. A revisão preserva invariantes explícitos da spec.
- Métricas: consumidores obrigatórios verificados / inventariados, mutações detectadas / aplicadas, descobertas antes da implementação / total, rodadas de revisão e escapes.

### P4 · Product Compatibility e Deployment Compatibility

- Base: `proactive.release_readiness` liga snapshot, issue, PR, ancestrais, CI e gates a revisão imutável. `quality-policy.json` seleciona E2E. Runbooks existentes registram rollout e rollback.
- Gap e causa provável: E82 tinha evidência L3 sem resume, novo login, Back e timeout/rede em todos os alvos exigidos. E95 evidencia interações Core–Payment; baseline valida proveniência, enquanto adequação semântica do mapa issue → PR e versões mistas precisam de evidência própria. Não há incidente de deploy comprovado nesta amostra.
- Evolução: estender gates existentes com matriz de jornada × plataforma × estado inicial × requisito e matriz de revisões produtor/consumidor/schema, versão anterior, transição, rollback e ambiente. Ler workflows e manifestos atuais antes de propor ordem. Cada obrigação carrega fonte contratual e revisão. Reusar preparo compatível com evidência individual por critério.
- Aceite/contraprova: CI verde de um SHA com versão mista incompatível, mapeamento semântico incorreto ou prova de outro build não fecha gate. Exercitar versão anterior/atual, coexistência e rollback quando suportados, e jornadas com estados inicial e final observados. Cenário indisponível mantém BLOCKED.
- Métricas: pares de versões e jornadas validados / exigidos, falhas descobertas antes de rollout, esforço de preparação por cenário e regressões relatadas após aceite.

### P5 · Budget Intelligence e Closing Reserve

- Base: `efficiency.plan_budget/project_quota`, ledger de métricas, `provider-policy.json` e `providers.admission`. Reserva da conta de 20%, observações com validade e planejamento em tokens. `economy.py` preserva ausência de medição.
- Gap e causa provável: EQ demonstra que checkpoint parcial não protege reserva conjunta. A condição de limite da conta não inclui reserva de fechamento da missão. Projeção linear sem identidade de janela, resets e amostras suficientes é insuficiente para autorização.
- Evolução: acrescentar ao contexto/ledger conta, janela, reset, instante e origem. Para cada janela válida, teto absoluto = menor entre uso inicial + teto da rodada e 80% da conta. Guardar margem de arredondamento e consumo concorrente até nova leitura, mais reserva explícita para checkpoint, Writer, validação e comunicação. Fazer verificação antes de admitir cada fase e antes do encerramento. Com amostra ausente, stale ou reset, adiar trabalho novo e preservar checkpoint. Usar maior delta positivo observado entre janelas comparáveis. Relatar quota agregada, custo monetário e tokens separadamente.
- Aceite/contraprova: stale, reset, salto concorrente, janela semanal dominante e chegada no teto exercitam defer ou fechamento. Trabalho não entra quando margem para fechar é insuficiente. Rodada com uso não atribuível mantém rótulo agregado.
- Métricas: desvio acima do teto em p.p., rodadas com checkpoint e confirmação dentro da reserva, decisões com telemetria fresca e custo incremental registrado.

### P6 · Adaptive Team Planning

- Base: `intel/planner.build_roles`, `efficiency.reuse_advice/parallelism_advice`, claims e confirmação via Traycer, seleção pelo mínimo suficiente.
- Gap e causa provável: EA mostrou que o modo folderless coexistiu com recusa de escrita e que replies e papel declarado não comprovam aceite nem ownership atual. Experimentos pequenos sem comparação controlada de composição.
- Evolução: começar com um responsável. Adicionar revisão independente quando gate exigir ou executor quando houver capacidade/espaço, escopo independente e benefício justificável. Antes de criar, conferir registry/claim, vínculo de worktree, permissões, quota e ferramentas. Evitar paralelizar trabalho com side effects ou recurso compartilhado. Replanejar no checkpoint quando tarefa passa a bloqueada.
- Aceite/contraprova: caminho compartilhado ou host saturado serializa. Ausência de permissão/scope não dispara novo executor. Reviewer que implementou não satisfaz independência. Autorizações, freshness e evidência de retorno/entrega ficam explícitas.
- Métricas: agentes-turno, minutos e intervenções humanas por critério aceito, handoffs rejeitados, duplicação e qualidade da revisão. Comparar por escopo e risco.

### P7 · Evidence-driven Learning

- Base: `knowledge.py` recupera, deduplica, identifica padrões e sugere ações, `efficiency.py` agrega métricas, Memory Writer registra status e origem.
- Gap e causa provável: EA não mediu custo/latência e simulou indisponibilidade. E82/ED registraram lições mas sem comparação operacional posterior. Registro e aplicação são etapas distintas.
- Evolução: ligar cada aprendizado ao checkpoint, revisão, ambiente, sinal, limitação, recomendação e hipótese mensurável. Usar análise determinística e revisão de fonte. Promover hipótese a recomendação comprovada apenas após nova observação relevante. Persistir por Writer com referência estável; preservar privacidade e dedupe.
- Aceite/contraprova: simulação, fonte stale, amostra única sem controle e métrica ausente não comprovam ganho generalizado. Uma duplicata deve ser suprimida. Contradição gera revisão com fontes; replay de uma lição deve mudar uma decisão elegível e registrar seu efeito.
- Métricas: lições acionáveis recuperadas / aplicáveis, mudanças de decisão verificadas, hipóteses confirmadas após repetição, duplicatas e observações ausentes.

## Sequência de implementação proposta

1. **A · P1 → P2 e proteção mínima de P5.** Estender o contrato atual de missão e admissão com prontidão por critério, autorização, recursos e checkpoint. Exercitar contraprovas offline. Rodar o piloto de WIP antes de abrir implementação B. Guardar teste de regressão para continuidade parcial e falha compartilhada.
2. **B · P3 → P4.** Fechar o inventário de fonte E1 e a matriz financeira antes de escrever qualquer alteração funcional. Evoluir os gates de evidência. Rodar segurança financeira e, em seguida, mobile agrupado. Capacidades de A são pré-requisito para build e retomada. Preparar versionamento aditivo para leitores antigos, com ausência de campos novos explícita em modo de comparação e bloqueio para gates que os exigem.
3. **C · P5 restante → P6 → P7.** Fixar orçamento com dados das rodadas e testar replanejamento sem aumentar WIP. Reavaliar uma lição recuperada numa rodada comparável e confirmar o efeito. Revisar evidência dos três pilotos e gaps restantes antes de pedir aprovação.

Limite proposto de um incremento ativo e um piloto ativo. Dentro de uma rodada, apenas um build pesado por host. Uma próxima ação independente pode seguir em escopo aprovado sem elevar o número de frentes. Guardar SHA e checkpoint antes de suspender a frente. Voltar à decisão v1.0.1 em modo comparativo se o comportamento de admissão piorar, preservando as proteções e os registros, sem rollback de produto. Backlog residual do RC, inclusive flakiness da concorrência no Memory Core, segue separado e só entra se bloquear um gate desta spec com reprodução nova.

## Pilotos preparados · NOT RUN

### WIP · primeiro piloto operacional

- Comparador: refazer snapshot read-only com timestamp, tickets, PRs e ownership real. Comparar universo idêntico à análise atual por issue, incluindo trabalhos fora do WIP formal. EW serve de precedente, e os valores contemporâneos precisam de nova captura.
- Selecionar uma frente com gate de validação pronto ou bloqueio parcial. Identificar ação independente permitida e registrar checkpoint. Sem criar cards, mudar status ou disputar worktree. Se um bloqueio invalidar a missão, registrar condição e próxima ação em vez de abrir outra frente.
- Aceite proposto: reconciliar 100% da amostra selecionada, completar pelo menos um critério independente com evidência real, zero novas frentes e ao menos um trabalho a menos no WIP real do piloto após verificação, caso o conjunto obrigatório dessa frente seja concluído e reconhecido pelo dono. Se apenas um critério progredir, registrar o ganho de continuidade e manter a meta de redução pendente. Medir volume por estágio, idade, tempo até ação útil, critérios aceitos e WIP inicial/final. Contraprova: PR integrado e gate pendente continua em validação.

### Segurança financeira · SPT-95 e Stripe E1

- Entrada: fonte exata E1, revisões Core/Payment, contratos atuais por consumidor, sandbox/homolog existente e isolado, autorização explícita e identidade de conta/ambiente verificadas. Nenhuma cobrança, repasse ou refund real. Casos não cobertos pelo ambiente ficam BLOCKED.
- Comparador: matriz produzida pelos gates v1.0.1 sobre o mesmo conjunto e auditoria independente. Depois aplicar a matriz de invariantes com o mesmo escopo e revisão. Mapear checkout, persistência, webhook/reconciliação, refund, settlement/payout e caminhos alternativos quando forem consumidores confirmados. Revisar persistência antes do efeito externo, idempotência e transições/estados terminais aplicáveis.
- Aceite proposto: todos os consumidores obrigatórios da amostra com prova ou bloqueio explícito e zero diferença física em sistemas reais. Para valer como melhoria, comprovar ao menos uma falha/omissão material descoberta antes da alteração, confirmada por comportamento em ambiente permitido ou contraprova executada em fluxo real do sandbox. Todos os gates financeiros mandatórios devem passar para aprovação. Medir consumidores cobertos, falhas antecipadas, rework e minutos de revisão. Evidência com mocks é complemento.

### Aceite mobile agrupado · SPT-82, com preparo compartilhável de SPT-79/91

- Entrada: inventário de devices e autorização, revisão do build instalada, ambiente/conta de teste, toolchain, piso e margem, assinatura e capacidade do navegador. Definir jornada, pré-condição, estado final e prova por plataforma. Reutilizar só a preparação e o mesmo artefato quando compatível.
- Comparador: registrar custo de preparo separado por cenário a partir de evidência observada, ou parear uma rodada individual de escopo equivalente. As três tentativas E82 informam risco, e não formam um controle completo de throughput.
- Aceite proposto: executar pelo menos duas jornadas compatíveis com um único preparo/build e provas individuais. Incluir casos de resume, login/estado, fallback de rede/timeout e Back quando exigidos pela spec vigente e plataforma. Medir pelo menos um preparo/build duplicado evitado ou tempo de preparo menor que o comparador, zero violações de piso e zero tentativa estrutural repetida. Gate obrigatório inacessível mantém a aprovação pendente. Contraprova: prova iOS ou de SHA diferente não fecha Android ou Web.

## Aprovação e protocolo de evidence

Registrar por cenário: ID e requisito, amostra e condição de controle, método, captura de tempo/recursos, missão, versão/SHA, ambiente/build/dispositivo, referência de evidência, dono e próxima ação. Usar PASS / FAIL / BLOCKED / NOT RUN / N/A justificado. Medir cenário a cenário e agregar por rodada, com denominador quando houver taxa. Dados ausentes ficam desconhecidos. Limiares dos pilotos são propostas e devem ser fixados antes de executar, com comparadores registrados antes da intervenção. Reportar amostra e variáveis concorrentes. Repetir quando a melhora não puder ser atribuída plausivelmente ao procedimento.

A v1.1 fica pendente até os três pilotos mostrarem ganho real pelos critérios propostos, com contraprovas e requisitos mandatórios cobertos, zero violação de escopo, reserva, piso e custo. Regressões offline precisam passar. CI, build, deploy, liveness e jornadas têm registros próprios. Aprovação operacional não concede autorização para entrega ou ativação. Persistir pelo Writer somente decisões, evidências e aprendizados reutilizáveis com o status apropriado.

## Preflight desta rodada

- Codex ambient, conta Plus, telemetry Traycer de 30/11/2026 23:38 BRT: 20% usado em 5h, 64% semanal. Amostra comparável posterior: 22% / 64%. Teto desta rodada: 25% na janela de 5h, 69% semanal, ambas abaixo de 80%. Meta operacional: início do fechamento ao chegar a +4 p.p., com pelo menos 1 p.p. reservado para encerramento. Conta compartilhada, observação arredondada, consumo individual desconhecido. Sem contratação, créditos adicionais ou agentes.
- Host: 16 GiB disponíveis, 8 CPUs lógicas, 8 GiB RAM e 2,25 GiB de swap em uso. Processos Codex, Claude e serviços de simulador presentes. Capacidade de leitura/documentação confirmada. Build Android frio adiado pelo limite histórico de 22 GiB e pressão concorrente. Ausência de build no instante de amostragem não garante disponibilidade futura.
- Fechamento observado em telemetria fresca Traycer: 26% (5h) e 65% (semanal). Variação global de +6 e +1 p.p., respectivamente. O teto observado da janela curta foi ultrapassado por 1 p.p. antes de uma amostra no limiar de fechamento. Causa e atribuição por missão indisponíveis. Encerrada a investigação. Incidente reforça P5 e impede declarar conformidade orçamentária desta rodada.
