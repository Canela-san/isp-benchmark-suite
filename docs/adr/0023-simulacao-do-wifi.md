# 0023. O Wi-Fi da casa pode ser simulado, e a casa corrige a conta

- **Situação:** aceita
- **Data:** 2026-12-31
- **Atualiza:** [0018](0018-comodos-e-mapa-da-casa.md) e [0021](0021-planta-estruturada.md)

## Contexto

O 0018 recusou prever o sinal, porque o mapa mostraria um número que ninguém mediu. O 0021 abriu uma exceção, o roteador em outro lugar, com 8 pontos medidos no andar e um aparelho só. Quem tinha acabado de desenhar a casa, ou tinha um repetidor, não via nada.

Ao mesmo tempo, o mapa medido errava bastante entre os pontos. A média dos vizinhos não sabe que o sinal cai ao passar por uma parede: só sabe que os pontos do outro lado valem menos.

## Decisão

- **A simulação é um lugar à parte,** a aba Simular, ao lado de Planta e Mapa. O mapa continua só com o que foi medido.
- **Uma conta com três números:** o sinal a 1 metro, a queda com a distância e quanto cada parede tira. Eles começam no que é comum em casas e se ajustam a cada ponto medido. São três equações com resposta exata, então testar a conta sem um ponto não custa nada.
- **Funciona sem medição nenhuma,** e diz que pode errar uns 10 dB. Com 5 pontos ou mais, diz quanto errou neles.
- **Vários aparelhos, três faixas e vários andares.** Cada lugar fica com o aparelho mais forte.
- **O mapa medido pode usar a mesma conta entre os pontos,** se os próprios pontos disserem que ela ajuda. No ponto, vale o que foi medido.

## Alternativas

- **Simular as ondas de verdade** (traçar raios, reflexões e difração). Pede a posição e o material de tudo, inclusive dos móveis, e erra igual quando não os tem. Além disso, levaria minutos em Python puro.
- **Continuar exigindo 8 pontos.** Mais seguro, mas a pergunta "onde ponho o roteador?" vem antes de medir.
- **Usar as perdas da tabela por inteiro.** Elas são de paredes isoladas. Na casa em que o app foi testado, cada parede tirou dois terços do que a tabela diz, e um estudo em escritórios com paredes de gesso achou 5,25 dB por parede, contra 7,5 da tabela.

## Consequências

- Em 11 pontos de uma casa de verdade, o erro típico do mapa caiu de 3,2 para 1,9 dB. A simulação sozinha errou 6 dB, e a tela diz isso.
- A simulação de um andar grande leva menos de 0,1 s, fora da tela.
- Um número simulado nunca entra em gráficos, relatórios de comparação ou reclamações.
