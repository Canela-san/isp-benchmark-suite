# 0003. Medição sempre num processo separado da interface

**Situação:** aceita (dezembro de 2026)

## Contexto

Uma medição dura minutos, faz E/S de rede intensa e mede tempos em milissegundos. Pausas do coletor de lixo ou de pintura da interface distorcem a latência, e uma interface travada parece defeito.

## Decisão

A interface nunca mede. Ela inicia `ispbench run` como outro processo e lê o progresso por eventos em JSON Lines na saída padrão. O agendador do sistema chama o mesmo comando. Uma trava em arquivo impede duas medições ao mesmo tempo.

## Alternativas

- **Threads ou `asyncio` dentro da interface:** mais simples, mas a medição divide o GIL e o laço de eventos com a pintura.
- **Serviço residente:** permite medir sem a interface aberta, mas exige instalar um serviço (ver 0007).

## Consequências

- O mesmo caminho de código mede pela interface, pela linha de comando e pelo agendador.
- Fechar a interface não interrompe uma medição em andamento.
- Os eventos de progresso viram um contrato versionado entre os dois processos.
