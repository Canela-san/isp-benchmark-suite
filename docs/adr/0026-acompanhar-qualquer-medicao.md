# 0026. Toda medição conta o que está fazendo, num arquivo ao lado da trava

- **Situação:** aceita
- **Data:** 2026-12-31

## Contexto

Só uma medição roda por vez no computador. Quem garante isso é uma trava do sistema, e ela funciona bem. Só que uma campanha mede sem janela, chamada pelo agendador, e o app não sabia dela: quem clicava em Testar agora recebia "outra medição já está em andamento" e precisava adivinhar quando tentar de novo. Com o cabo e o Wi-Fi ligados, a campanha mede pelos dois, e a espera chega a 8 minutos a cada meia hora.

As medições que o app começa já contam cada passo pela saída padrão ([ADR 0003](0003-medicao-em-processo-separado.md)). Faltava um jeito de ouvir as que ele não começou.

## Decisão

- **Quem mede escreve.** O processo que pega a trava grava cada evento em `run.live`, na mesma pasta, um JSON por linha, e recomeça o arquivo a cada medição. São os mesmos eventos da saída padrão, então a tela Medindo serve para as duas.
- **Quem quer acompanhar lê o fim do arquivo.** O app olha uma vez por segundo quem tem a trava, e quatro vezes por segundo enquanto há uma medição. Cada olhada leva menos de 1 ms.
- **A trava tem a última palavra.** Um processo que morre deixa o nome no arquivo, mas o sistema solta a trava. O app confere a trava, e não só o nome.
- **Cada medição tem uma chave,** escrita na trava e no começo do arquivo. Assim ninguém confunde o fim de uma com o começo da outra.
- **O pedido para parar também é um arquivo,** `run.stop`, com a chave da medição. Ela confere duas vezes por segundo, guarda o que mediu e termina bem para o agendador.
- **A fila é do app.** Ele guarda o pedido da pessoa e começa quando a outra termina. O terminal continua recusando, ou espera com `--wait`.

## Alternativas

- **Uma conexão local (socket ou D-Bus).** Dá a notícia na hora, e pede um endereço, permissões e código diferente em cada sistema. Quem chega no meio perderia o começo.
- **Gravar o andamento no banco.** O banco já é lido por todas as telas, e cada medição faria centenas de escritas nele, com as cópias e a conferência de mudanças reagindo a cada uma.
- **Só dizer "espere" e quanto falta.** Resolve metade: a pessoa continuaria sem ver os números e teria de voltar na hora certa.

## Consequências

- Uma medição padrão escreve uns 450 KB por conexão, que a próxima substitui. Se o disco recusar, a medição segue sem ser acompanhada.
- O arquivo guarda o que o banco já guarda da medição (o cenário, o cômodo, a placa de rede), nunca o nome da rede nem o IP público. "Apagar todos os meus dados" o apaga também.
- Uma medição começada por uma versão anterior do app não aparece ao vivo, só ocupa a vez.
