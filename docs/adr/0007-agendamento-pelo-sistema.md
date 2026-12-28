# 0007. Agendamento pelo sistema operacional, sem processo residente

**Situação:** aceita (dezembro de 2026). O [ADR 0019](0019-vigia-de-quedas.md) abre uma exceção: o vigia de quedas, opcional. As campanhas continuam como está aqui.

## Contexto

Comparar operadoras exige medir em horários variados, por dias, inclusive com a interface fechada. O projeto antigo usava `sleep` dentro de um laço em Bash, que parava quando o terminal fechava.

## Decisão

As campanhas agendadas usam o agendador do sistema, no nível do usuário: timers do systemd do usuário no Linux e o Agendador de Tarefas no Windows (chamando o *alias* do MSIX). Cada disparo roda `ispbench run` e termina. Nenhum serviço fica rodando.

## Alternativas

- **Processo residente na bandeja:** simples de programar, mas consome memória o tempo todo e para quando o usuário sai da sessão.
- **Serviço do sistema:** mede sem usuário conectado, mas exige administrador na instalação e complica o MSIX.
- **cron:** não existe no Windows, e no Linux não recupera disparos perdidos com o computador desligado.

## Consequências

- Nenhum privilégio de administrador; o `doctor` verifica se o agendador está disponível.
- No Linux, as medições só rodam com o usuário conectado, a menos que ele ative o *linger* do systemd; o app explica isso.
- O CI testa o Agendador de Tarefas chamando o MSIX instalado, e o app instalado criando, disparando e removendo uma campanha no systemd e no Agendador de Tarefas.
- No Windows a tarefa chama o `ispbench-gui.exe --run`, que não tem console: com o `ispbench.exe`, uma janela preta apareceria na frente da pessoa durante a medição.
- Um timer que sobrou (campanha apagada, terminada ou de outro banco) se remove quando dispara. No Linux, com o app desinstalado, ele fica em silêncio (`ConditionFileIsExecutable`); no Windows, o desinstalador tira as tarefas.
