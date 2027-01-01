# 0029. Arquivos são feitos longe da janela, e só o desenho volta a ela

- **Situação:** aceita
- **Data:** 2026-12-31

## Contexto

A [regra da tela primeiro](0022-tela-primeiro.md) tirou da janela as contas da análise e do mapa. Os arquivos ficaram para trás. Com milhares de medições, fazer um relatório parava a janela de 2 a 4 segundos, exportar tudo parava 1,2 s, e uma imagem grande do mapa, outros 1,2 s. Nesse tempo nada respondia, e o sistema podia oferecer para fechar o app.

Mandar tudo para uma thread não resolve sozinho. O relatório leva o desenho da casa, e no Qt só a thread da janela pode mexer em partes da tela.

## Decisão

- **Uma fila só, com uma thread e uma conexão próprias com o banco** (`gui/chores.py`). Relatório, imagem, exportação e importação passam por ela, um de cada vez. O backup completo já tinha a thread dele, na tela de Backup. A janela diz que começou e como terminou.
- **O trabalho pede à janela o que só ela pode desenhar.** Cada desenho é um pedido curto, atendido na vez dele, e a janela continua respondendo entre um e outro.
- **Imagens são desenhadas na janela e gravadas fora dela.** Comprimir o PNG era a parte demorada.
- **Ao fechar o app,** o arquivo em andamento termina, e o que esperava a vez não começa.
- **O idioma de um relatório vale só para quem o pediu.** Um relatório em inglês feito em segundo plano não pode trocar o idioma da janela.

## Alternativas

- **Outro processo, como nas medições.** Protege ainda mais, mas abre o app de novo a cada arquivo e complica devolver o desenho da casa.
- **Uma thread por arquivo.** Dois ao mesmo tempo disputariam o processador e o banco, e o segundo não sairia antes.
- **Uma barra de progresso que segura a janela.** Mostra a espera em vez de tirá-la.

## Consequências

- Dá para continuar usando o app enquanto o arquivo é feito.
- Quem escreve um arquivo novo precisa separar o que é conta do que é desenho. Um desenho feito fora da janela derruba o app, então os testes fazem cada arquivo pela fila.
- O erro aparece depois do clique, numa mensagem, e não na hora.
