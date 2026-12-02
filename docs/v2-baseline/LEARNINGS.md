# Aprendizados técnicos transferidos

- **Conta compartilhada:** parada por executor não limita coordinator/reviewer; amostra atrasada pode saltar entre leituras. Quota agregada não é consumo atribuível a uma missão. A reincidência de INC-0001 manteve a missão Gap Closure suspensa; a política semanal de 95% não a retoma.
- **Autorização EC01:** validar snapshot do chamador fora do caminho de claim permitiu replay em outra worktree, tentativa antiga, cadeia adulterada e perda do histórico de falhas. O redesenho aprovado deriva autoridade de fatos versionados no journal e revalida sob trava antes do consumo.
- **Budget J01:** bloco novo não deve substituir quota anterior; todos os caminhos (`select`, `admission`, modos) precisam compartilhar o mesmo gate. Identidade do provider deve ser canônica e vinculada à fonte, não apenas a um nome informado.
- **Testes J03a:** descobrir um arquivo ou uma asserção sintática não comprova o efeito exigido. IDs duplicados e saída forjável do worker precisam de contraprovas comportamentais antes do aceite.
- **Revisão por SHA:** checkpoint, teste, revisão independente e decisão do dono são provas distintas. Commit posterior pode tornar o aceite anterior obsoleto; preserve o estado WIP e o motivo da rejeição.
- **Proteção SPT-95 reutilizável:** guardas de banco/porta, ownership, isolamento de processo e switch, wrappers e testes determinísticos são referências de desenho. A cópia sanitizada não é uma autorização para executar no Sinali ou alterar a OD2.
