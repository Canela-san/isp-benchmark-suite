# 0019. O vigia de quedas é um processo residente, pequeno e opcional

- **Situação:** aceita
- **Data:** 2026-12-28

## Contexto

O [ADR 0007](0007-agendamento-pelo-sistema.md) decidiu que nada do app fica rodando: cada campanha dispara, mede e termina. Isso serve para velocidade e latência, mas não para quedas. Uma queda de dois minutos cabe entre duas medições de meia em meia hora, e é justamente a queda curta e repetida que mais incomoda e que a operadora mais nega. Para dizer "a operadora esteve no ar 99,8% do mês", alguém precisa olhar o tempo todo.

## Decisão

- **Um processo residente, só para isto, e desligado por padrão.** A pessoa liga na tela Quedas ou com `ispbench watch on`. As campanhas continuam no agendador do sistema.
- **O sistema cuida dele, no nível do usuário:** um serviço do systemd do usuário no Linux e uma tarefa ao entrar na conta no Windows. Sem administrador. O próprio app não fica aberto, e fechar a janela não muda nada.
- **Uma sonda por segundo**, revezando entre três servidores, e outra para o roteador. Quando uma falta, as três vão ao mesmo tempo. Quatro seguidas sem resposta são uma queda, que começa na primeira perdida. O roteador diz de que lado ela foi.
- **Só olha a rede do cenário.** Em outra rede, com VPN ou sem conexão nenhuma, ele espera. O tempo com o computador desligado ou suspenso não conta como vigiado.
- **O banco recebe só o que vale guardar:** cada queda e cada trecho vigiado. O estado de agora fica num arquivo pequeno (`watch.json`), que a tela lê a cada poucos segundos.
- **Uma atualização do app troca o vigia:** ele percebe que o programa mudou, termina e o sistema sobe o novo.

## Alternativas

- **Um disparo por minuto no agendador.** Não precisa de processo residente, mas abrir o programa 1.440 vezes por dia gasta mais do que deixá-lo parado, e uma queda de 20 segundos passa entre dois disparos.
- **O próprio app na bandeja.** Para quando a pessoa fecha, e mantém uma interface inteira na memória só para mandar uma sonda.
- **Um serviço do sistema.** Vigia sem ninguém na conta, mas pede administrador e complica a instalação, como o ADR 0007 já dizia.
- **Uma sonda a cada 5 ou 10 segundos.** Gasta menos, mas não distingue uma queda de 8 segundos de um pacote perdido.

## Consequências

- Medido num notebook: 0,1% de um núcleo do processador, 39 MB de memória e cerca de 20 MB de internet por dia. Se passar disso, é defeito.
- Quedas provocadas de propósito, numa rede isolada: todas as de 5 segundos ou mais apareceram, com erro de até 1 segundo e o lado certo.
- No Linux, sem o *linger* do systemd, o vigia para quando a pessoa sai da conta. Esse tempo aparece como não vigiado, e não como internet no ar.
- Só um vigia por conta: uma segunda cópia percebe a primeira e termina.
- Apagar todos os dados ou o último cenário desliga o vigia, e o desinstalador do Windows tira a tarefa.
