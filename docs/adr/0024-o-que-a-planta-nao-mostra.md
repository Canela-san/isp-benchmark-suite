# 0024. As medições dizem o que a planta não mostra, e escolhem o lugar do roteador

- **Situação:** aceita
- **Data:** 2026-12-31
- **Atualiza:** [0023](0023-simulacao-do-wifi.md)

## Contexto

A simulação do 0023 aprende três números para a casa toda. Uma parede com ferragem, um armário de metal ou um espelho seguram o sinal num lugar só, e quase ninguém consegue desenhar isso na planta. A conta então errava sempre nos mesmos cantos, e "Melhor lugar" confiava nela sem dizer o quanto.

Havia ainda dois defeitos. "Melhor lugar" testava uma célula a cada tantas, em ordem, e em algumas casas todas caíam na mesma coluna, encostada numa parede. E quem mudava o roteador de lugar na planta fazia o app ler as medições antigas como se ele sempre tivesse estado no lugar novo.

## Decisão

- **Tomografia de rádio.** Cada medição é uma linha reta do roteador até o lugar. O que falta no sinal é repartido entre as paredes e os pedaços de chão (cerca de 1 m) por onde a linha passa. Linhas que se cruzam dizem onde está a perda. É a ideia de [Agrawal e Patwari (2009)](https://doi.org/10.1109/TWC.2009.071293) e de [Hamilton e outros (2014)](https://doi.org/10.1109/JSTSP.2013.2287471).
- **Uma conta exata, sem sorteio escondido.** Cada parede e cada pedaço de chão começa no valor da planta, com uma folga. A resposta mais provável, a dúvida e o teste de cada ponto pelos outros saem de um sistema de equações do tamanho do número de pontos. As próprias medições escolhem o tamanho da folga, entre nove opções.
- **O melhor lugar é testado em 20 casas,** todas possíveis segundo as medições. Vale o que se sai melhor na média, e não o que ganha numa casa só. Daí saem a margem e a área em que o aparelho serve quase tão bem.
- **A planta lembra onde cada aparelho esteve.** Ao guardar um lugar novo, o app pergunta se ele mudou de verdade ou só no desenho. Se mudou, as medições antigas continuam ligadas ao lugar antigo, um evento é anotado e o mapa passa a usar só o que veio depois.
- **As cores vêm primeiro.** O melhor lugar leva perto de meio segundo, é procurado depois das cores e cede a vez quando alguém mexe no aparelho.

## Alternativas

- **Pedir que a pessoa desenhe os objetos de metal.** Continua possível (geladeira, espelho, aquário), mas ninguém vê a ferragem.
- **Aprender só as paredes, ou só o chão.** Em casas inventadas, cada um falha onde o outro acerta: um armário no meio do quarto não é de parede nenhuma.
- **Uma rede neural.** Precisaria de milhares de casas medidas, não diria por que errou e traria uma dependência pesada.

## Consequências

- `scripts/simulated_homes.py` inventa casas em que a planta está errada e confere o app contra a verdade. Os números estão na [metodologia](../metodologia.md#o-que-a-planta-não-mostra).
- Na casa de verdade em que o app foi testado, com 11 pontos, o erro médio quadrático caiu de 8,5 para 5,7 dB.
- Com um roteador num lugar só, o app sabe que algo segura o sinal numa direção, mas nem sempre em que ponto dela. Medir com ele em outro canto resolve, e a tela sugere isso.
