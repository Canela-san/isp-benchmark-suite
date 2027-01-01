# 0027. A 1.0 parte dos dados da 0.9

- **Situação:** aceita
- **Data:** 2026-12-31

## Contexto

Da 0.2 à 0.9 o banco mudou oito vezes, e o app carregava o caminho inteiro: oito migrações, a leitura das amostras no formato antigo, a importação da ferramenta em Bash e os testes de cada versão. A 1.0.0 conta como a primeira versão, e não precisa disso. Só que quem usa a 0.9 tem meses de medições e a planta da casa desenhada à mão.

## Decisão

- **O banco da 0.9 (esquema 8) é o começo.** O primeiro arquivo de migração cria as tabelas como a 0.9 as deixava, e um banco novo passa por ele e pelos seguintes. Assim, quem vem da 0.9 e quem começa agora têm o mesmo banco.
- **Tudo da 0.9 abre:** o banco, com uma cópia feita antes, o backup, as cópias e os arquivos `.ispbench`.
- **O que é de antes não é tocado.** O app diz de que versão é, dá o endereço da 0.9.1 e explica: abrir uma vez com ela atualiza os dados.
- **A importação da ferramenta em Bash ficou na 0.9.1.** O que ela já trouxe continua no histórico, com a marca de que a forma de medir era outra.
- **Saem três tabelas** que ninguém preenchia desde a 0.6: as amostras, uma por linha, e os alvos.

## Alternativas

- **Recomeçar do esquema 1.** Um número mais bonito, e quem usa a 0.9 perderia tudo ou dependeria de uma conversão à parte.
- **Manter as oito migrações.** Não custa quase nada ao app, e custa testes e cuidado a cada mudança, para versões que ficaram semanas no ar.

## Consequências

- Os arquivos em `tests/fixtures/v0.9` foram gravados pela própria 0.9.1, com dados inventados em todas as tabelas. Um teste abre cada um e confere que nada falta.
- O número do esquema segue de 8 em diante, sem ligação com o número do app.
- O pacote da 0.9.1 precisa continuar disponível nas releases e no repositório APT.
