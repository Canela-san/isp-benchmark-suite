# 14. Planta e mapa da casa

O mapa responde a uma pergunta que nenhum outro número responde: **em que lugar da casa o Wi-Fi é bom, e o que está no caminho**. Só que ele depende de uma planta, e a planta até a 0.7.0 era um rabisco. Este capítulo trocou o rabisco por um editor de planta baixa de verdade e fez do mapa uma ferramenta de decisão. É o tema da [versão 0.8.0](09-roteiro.md#080--a-casa-planta-mapa-e-wi-fi).

**Situação: implementado na 0.8.0.** Onde o app ficou diferente do que estava escrito aqui, o texto foi corrigido. O que não entrou está em [14.15](#1415-o-que-precisava-de-teste-antes).

![Esboço do editor de planta: réguas, medidas nas paredes, uma parede de 3,543 m selecionada e o painel com as propriedades dela](img/planta-editor.png)

*Esboço de antes da implementação, com dados inventados.*

## 14.1 O que foi visto na versão 0.7.0

Conferido no código e numa casa fictícia comprida, de 5,75 × 13,75 m, com 8 cômodos e 26 pontos medidos, numa janela de 1280 × 860:

| # | O que acontece | Por quê |
|---|---|---|
| 1 | **Não dá para escolher uma medida.** Uma parede de 3,54 m vira 3,50 | toda ponta de parede vai para uma grade fixa de 25 cm, e o arquivo guarda só duas casas decimais |
| 2 | **Não há zoom.** Um metro ocupa 35 pixels: 10 cm são 3,5 pixels, menos que a espessura da parede desenhada | a planta sempre se ajusta à janela, e uma casa comprida usa um quinto da largura |
| 3 | **Nada se edita.** Para corrigir uma parede é preciso apagar e riscar de novo | não existe selecionar, mover, esticar nem digitar |
| 4 | **Faltam peças.** Uma porta só, de 80 cm; nenhuma janela; toda parede é igual | o desenho só conhece parede, porta, nome e um roteador |
| 5 | **Os textos se atropelam.** Com 26 pontos, os números cobrem nomes de cômodos, portas e paredes | cada ponto escreve o seu número onde couber, e nada disso se desliga |
| 6 | **O mapa fica grosseiro.** Nessa casa, as cores são calculadas em quadrados de 25 cm, o dobro do previsto | o limite de quadrados é estourado por pouco |
| 7 | **Um drywall e uma laje pesam o mesmo** no caminho do sinal | cada parede conta como 4 metros a mais, seja do que for |
| 8 | **Um andar só.** Um sobrado vira dois desenhos lado a lado, com os sinais misturados | a planta não conhece andares |

## 14.2 O que a pessoa precisa conseguir

1. Passar para o app as medidas da trena, **de qualquer tamanho e ao milímetro**, e ver o desenho fechar.
2. Corrigir uma medida depois, sem refazer nada.
3. Desenhar por cima da planta do imóvel, quando tiver uma.
4. Chegar perto de um canto e voltar a ver a casa inteira sem pensar.
5. **Ver o mapa limpo**, só com o que importa naquele momento.
6. Sair do mapa sabendo o que fazer: mudar o roteador de lugar, passar um cabo, pôr um repetidor, ou nada.

## 14.3 A tela

A área de desenho ocupa quase tudo. O menu lateral do app se recolhe para os ícones enquanto a planta está aberta, e **F11** esconde o resto.

| Parte | O que tem |
|---|---|
| **Topo** | nome da casa, andares, a troca entre **Planta** e **Mapa**, planta de fundo, **Mostrar**, desfazer e refazer |
| **Esquerda** | as ferramentas, com o nome e a tecla ao passar o mouse |
| **Centro** | o desenho, com réguas em metros e grade que muda com o zoom |
| **Direita** | as propriedades do que está selecionado; sem nada selecionado, as da casa: área total, espessura padrão, unidade |
| **Embaixo** | posição do cursor, passo da grade, ímã, ângulo reto e zoom |

## 14.4 Aproximar e andar pelo desenho

| Gesto | O que faz |
|---|---|
| Roda do mouse, ou pinça no touchpad | zoom **no ponto em que o cursor está**, de uma quadra inteira até 1 pixel por milímetro |
| Dois dedos no touchpad, botão do meio, ou barra de espaço e arrastar | anda pelo desenho |
| `+` e `−` | zoom no centro |
| `0` | ver tudo |
| `Z` | ver só o que está selecionado |

Durante a medição, o mapa volta a mostrar a casa inteira e destaca o ponto. A posição e o zoom de cada andar são lembrados.

## 14.5 Medidas exatas

**A regra: o que foi digitado vale como foi digitado.** A grade e o ímã ajudam a mão, e nunca corrigem um número.

- **Qualquer tamanho, ao milímetro.** 3,543 m é 3,543 m no desenho, no arquivo e depois de abrir de novo. As medidas passam a ser guardadas em milímetros inteiros, para nenhuma conta com vírgula mudar o valor.
- **Digitar enquanto desenha.** Clique no começo da parede, aponte a direção, escreva `3,543` e tecle Enter. **Tab** passa do comprimento para o ângulo.
- **Digitar depois.** Clique numa medida do desenho, ou no campo do painel, e troque o número.
- **Do jeito que a pessoa escreve:** `3,543`, `3.543`, `354,3 cm`, `3543 mm`, `3m54` e contas como `2,10+1,443`. Antes do Enter, o app mostra o que entendeu.
- **Que lado anda.** Ao mudar um comprimento, a pessoa escolhe a ponta que se move. A parede daquela ponta vai junto, com tudo o que está preso a ela, e os cômodos continuam fechados.
- **Por dentro, pelo eixo ou por fora.** A trena mede de face a face. O app aceita as três formas, diz qual está em uso e desconta a espessura da parede.
- **Passo da grade à escolha:** 1 mm, 1 cm, 5 cm, 10 cm, 25 cm, 50 cm ou automático, conforme o zoom. **Alt** solta tudo por um instante.
- **Ímã com motivo à vista:** pontas, meio da parede, perpendicular, alinhado com outro canto. Uma linha fina mostra em que ele grudou.
- **Ângulo reto** ligado por padrão, com paradas a cada 15°, e livre quando desligado.
- **Trena que não fecha.** Se a última parede não chega ao começo, o app diz quanto falta ("faltam 2,4 cm") e oferece distribuir a diferença ou deixar aberto. Casas de verdade têm cantos fora do esquadro.
- **Acertar tudo de uma vez.** Quem já tem uma planta desenhada no olho diz a medida real de uma parede, e a casa inteira, com os pontos medidos, muda de escala. Dá para desfazer.

## 14.6 Ferramentas

| Ferramenta | Tecla | O que faz |
|---|---|---|
| **Selecionar** | `V` | clica, soma com Shift ou cerca com um retângulo; arrasta para mover |
| **Mão** | `H` | anda pelo desenho |
| **Parede** | `P` | uma depois da outra, a cada clique, até o Esc. Segurar e rabiscar continua valendo |
| **Cômodo** | `C` | um retângulo pelo canto, com largura e altura digitáveis; cômodo em L pela soma de dois |
| **Porta** | `D` | simples, dupla, de correr, sanfonada, vão sem porta; largura, lado e sentido de abrir, com um clique para inverter |
| **Janela** | `J` | largura e tipo de vidro |
| **Trena** | `M` | mede entre dois pontos sem deixar nada no desenho; com Shift, vira uma cota que fica |
| **Aparelhos** | `R` | roteador, repetidor ou ponto do mesh, tomada de rede, computador fixo |
| **Texto** | `T` | nome do cômodo ou uma anotação |
| **Móveis** | `F` | mais de 70 peças, por cômodo e com 13 cores (eram 15 formas simples até a 0.8.0), entre elas o que atrapalha o sinal (geladeira, espelho grande, aquário) |
| **Piso** | `B` | um clique cobre o chão do cômodo com madeira, taco, porcelanato, azulejo, pedra ou grama, e outro clique tira |
| **Apagar** | `Delete` | o que está selecionado |

Uma porta ou janela **pertence à parede**: anda com ela, não sai dela e nunca flutua. O **cômodo se forma sozinho** quando as paredes fecham, com a área calculada, e o nome é do cômodo, e não de um ponto solto.

## 14.7 Editar

- **Arrastar uma parede** leva as vizinhas junto e estica as que encostam nela. Com **Ctrl**, ela se solta.
- **Pontas** com alças; duas paredes que se encontram dividem o mesmo canto.
- **Setas** movem um passo da grade; com Shift, dez.
- **Copiar, colar, duplicar, espelhar e girar**, inclusive um cômodo inteiro com portas e janelas.
- **Alinhar e distribuir** o que estiver selecionado.
- **Dividir** uma parede em duas e **juntar** duas que seguem na mesma linha.
- **Botão direito** em qualquer coisa, com as ações dela.
- **Desfazer** sem limite curto, por ação inteira: um arrasto é um passo. O histórico vale também depois de sair e voltar à tela.
- **Várias paredes de uma vez:** marcar todas as externas e trocar a espessura ou o material.
- **Avisos, nunca bloqueios:** duas paredes quase coladas, um cômodo que não fecha por 1 cm, uma porta maior que a parede. Um clique conserta.

## 14.8 Paredes que contam no mapa

O material muda mais o Wi-Fi do que a distância. Cada parede, porta e janela ganha um, com um padrão para a casa inteira, e quem não quiser pensar nisso deixa "não sei".

Ordem de grandeza, de uma [tabela de instaladores](https://interline.pl/Information-and-Tips/Building-Materials-and-Wi-Fi-Signal-Loss-2.4-GHz-and-5-GHz) que se diz só orientação prática:

| Material | Em 2,4 GHz | Em 5 GHz |
|---|---|---|
| Vidro comum | 2 a 4 dB | 0 a 7 dB |
| Porta de madeira | 3 a 4 dB | 4 a 6 dB |
| Drywall | 3 a 6 dB | 5 a 10 dB |
| Tijolo de 12 cm | 8 a 10 dB | 15 a 20 dB |
| Tijolo de 24 cm | 12 a 15 dB | 20 a 25 dB |
| Concreto de 10 cm | 12 a 25 dB | 26 a 30 dB |
| Concreto armado | 25 a 30 dB ou mais | 50 dB ou mais |
| Porta de metal | 20 a 30 dB | 25 a 35 dB ou mais |

Em 6 GHz a perda é maior ainda: um [estudo da Cal Poly](https://digitalcommons.calpoly.edu/cmsp/1020) com várias paredes mediu, em média, 43,8% a mais que em 5 GHz.

**O que o app faz com isso.** Ele continua mostrando só o que foi medido, com a cor entre os pontos como estimativa. O material muda **quanto cada parede separa** um ponto do outro, no lugar dos 4 metros iguais para todas. As faixas acima são largas, então cada casa confere os pesos com os próprios pontos, e eles só valem quando não pioram o mapa. Os valores estão na [metodologia](../metodologia.md#material-das-paredes).

## 14.9 Desenhar por cima da planta do imóvel

- Abrir, arrastar ou **colar** uma imagem (PNG, JPG ou WebP), inclusive uma captura de tela ou uma foto.
- **Acertar a escala:** marcar dois pontos e digitar a distância. O app sugere usar a maior parede, porque o erro da mão pesa menos nela.
- Girar, mover, clarear e **travar**, para não sair do lugar.
- Endireitar uma foto tirada de lado, marcando os quatro cantos.
- **Privacidade:** a imagem fica só no computador e sem os dados escondidos da foto, como a localização. Uma planta costuma ter endereço e nome de construtora, então ela não vai em exportação, imagem ou relatório, a não ser que a pessoa peça.

Um PDF precisa virar imagem antes: ler PDF pede um módulo do Qt que o app não traz, e ele aumentaria o pacote por uma função que se usa uma vez.

## 14.10 Andares

- Abas por andar, com nome e ordem. Criar um andar novo oferece copiar as paredes externas do outro.
- O andar de baixo aparece apagado, ao fundo, para alinhar as paredes e a escada.
- O sinal atravessa a laje: o roteador do térreo aparece no andar de cima, e uma laje conta como barreira.
- Cada ponto medido é de um andar, e o painel do mapa mostra a casa inteira ou um só.

## 14.11 Textos e camadas: a tela limpa

![Esboço do mapa com o menu Mostrar aberto: três níveis e uma lista do que aparece na tela](img/planta-mapa.png)

*Esboço de antes da implementação, com dados inventados.*

**Mostrar** tem três níveis prontos e uma lista para ligar e desligar cada coisa:

| Nível | O que aparece |
|---|---|
| **Limpo** | paredes e cores. Nenhum texto |
| **Essencial** (padrão) | nomes dos cômodos, **um número por cômodo**, os pontos medidos sem número, roteador, portas e janelas |
| **Tudo** | também o número de cada ponto, medidas, áreas, móveis e grade |

- **Tecla `L`:** esconde e mostra os textos na hora. Segurar mostra só enquanto está apertada.
- **As medidas iguais aparecem uma vez.** Num cômodo retangular, a largura e a altura bastam.
- **Nunca um em cima do outro.** Cada texto tem uma prioridade: nome, número do cômodo, número do ponto, medida, área. O que não couber some, e aparece ao aproximar ou ao passar o mouse. A tela diz quantos ficaram de fora ("12 números escondidos: aproxime").
- **Conforme o zoom:** longe, só os nomes; perto, os números de cada ponto; mais perto, as medidas.
- **Do jeito da pessoa:** tamanho do texto, posição do nome arrastável, abreviação para cômodo pequeno.
- **Vale para o que sai do app:** a imagem e o relatório usam as mesmas escolhas.

## 14.12 O mapa que ajuda a decidir

- **"Onde dá para…":** em vez de um degradê, a casa em duas ou três áreas: boa para chamada, para vídeo em 4K, para jogo. Os limites são os mesmos dos [veredictos](03-metodologia.md#313-veredictos-por-uso).
- **Um resumo em palavras:** "81% da casa serve para chamadas. O pior lugar é o canto do escritório, atrás de duas paredes."
- **Meça aqui.** O app marca o lugar onde uma medição a mais ajudaria: longe de todos os pontos, ou onde dois vizinhos discordam. A casa tem uma porcentagem do quanto já foi coberta.
- **Antes e depois** de mudar o roteador, lado a lado ou com um divisor que se arrasta, e um **mapa da diferença**.
- **Uma banda contra a outra:** onde o 5 GHz ainda ganha do 2,4 GHz, e onde deixa de ganhar.
- **Por aparelho:** qual ponto do mesh atende cada lugar.
- **Mais números no mapa:** estabilidade, microcortes e a velocidade contra o [computador parceiro](03-metodologia.md#37-comparar-wi-fi-do-jeito-certo), sem a operadora no caminho.
- **Cuidar dos pontos:** arrastar um ponto marcado no lugar errado, apagar, desconsiderar, ver tudo o que foi medido ali.
- **Cores no detalhe certo:** quadrados de 12,5 cm numa casa de até 200 m², calculados fora da tela.
- **Roteador em outro lugar:** arrastar o roteador e ver como ficaria, ou pedir o melhor lugar. É uma estimativa, e só aparece na casa em que os pontos medidos a confirmam ([como é feita](../metodologia.md#simulação-do-wi-fi)).
- **Honestidade à vista:** onde falta medir, a cor some e a área fica hachurada, para ninguém ler vazio como sinal ruim.

### Medir a casa toda sem cansar

- **Passeio guiado:** o app monta a ordem dos pontos, um por cômodo e os cantos, e diz para onde ir. O mapa se pinta a cada parada.

### Wi-Fi da casa

Canais e vizinhança, o melhor canal de cada banda e como trocar, o tempo parado ao passar de um ponto do mesh para outro e o aparelho preso num ponto distante ([11.4](11-expansao.md#114-wi-fi-da-casa)). Ficam ao lado do mapa, porque respondem à pergunta seguinte: "e agora, o que eu mudo?".

## 14.13 Levar para fora

- **Imagem** PNG e SVG, com fundo claro ou transparente e o que estiver em **Mostrar**.
- **PDF em escala** (1:50, 1:75, 1:100), com as medidas, a legenda e a data.
- **No relatório** e nos [painéis](12-analise-e-graficos.md) da Análise: a planta com as cores do cômodo escolhido.
- **No arquivo `.ispbench`**, para abrir a casa em outro computador.

## 14.14 Como fazer

### O desenho por dentro

Hoje cada parede é um risco solto, e "encostar" é uma conta feita na hora. A versão 2 do desenho guarda a **estrutura**:

```json
{
  "version": 2,
  "unit": "mm",
  "floors": [{
    "id": "f1", "name": "Térreo", "slab": "concrete",
    "corners": {"a": [0, 0], "b": [3543, 0]},
    "walls": [{"id": "w1", "from": "a", "to": "b", "thick": 150, "material": "brick"}],
    "openings": [{"wall": "w1", "kind": "window", "at": 1000, "width": 1500, "glass": "clear"}],
    "rooms": [{"name": "Quarto", "inside": [1700, 1900], "label": [1700, 1800]}],
    "devices": [{"kind": "router", "at": [750, 750], "name": ""}],
    "things": [{"kind": "bed", "at": [2400, 900], "size": [1400, 1900], "angle": 0}],
    "notes": [], "dimensions": []
  }]
}
```

- **Cantos divididos:** mover um canto move todas as paredes dele. É o que faz a edição funcionar sem deixar buracos.
- **Milímetros inteiros**, sem arredondamento escondido.
- **As plantas atuais abrem iguais.** A conversão junta as pontas que se encontram, prende cada porta à sua parede e mantém todos os pontos medidos no lugar. A planta antiga fica guardada na cópia de segurança.
- A imagem de fundo mora numa tabela à parte (`floor_plan_image`), e cada medição ganha o andar (`run.floor`).

### O código

- **Contas sem tela:** tudo o que muda a planta é uma função que recebe uma planta e devolve outra, em `domain/`. Assim o desfazer é simples, e os testes sorteiam milhares de edições.
- **Uma ferramenta, uma classe pequena**, com os mesmos quatro momentos: apertar, mover, soltar, tecla. Uma ferramenta nova não mexe nas outras.
- **Desenho em camadas guardadas:** grade, cores, paredes e textos são redesenhados só quando mudam. Arrastar redesenha uma camada.
- Continua com `QPainter`, como os gráficos da Análise. Sem dependência nova.
- As decisões ganham um ADR próprio, que atualiza o [0018](../adr/0018-comodos-e-mapa-da-casa.md).

### Metas de fluidez

| Situação | Meta |
|---|---|
| Aproximar, andar e arrastar | 60 quadros por segundo numa casa de oito cômodos (medido: cerca de 2 ms por quadro); em 300 paredes, menos de 0,05 s por quadro |
| Abrir a planta | menos de 0,2 s |
| Refazer as cores depois de mover uma parede | menos de 0,3 s, sem travar a tela |

### Para todo mundo

- Tudo se faz sem mouse: a lista de paredes numa tabela, com comprimento, espessura e material editáveis, serve também ao leitor de tela.
- As teclas de uma letra valem só com o desenho em foco e podem ser desligadas.
- Alvos de clique com pelo menos 24 pixels, qualquer que seja o zoom.

## 14.15 O que precisava de teste antes

| Suposição | O que o teste mostrou | Como ficou |
|---|---|---|
| O sistema diz se o gesto veio do mouse ou do touchpad | o Qt marca os gestos do touchpad com começo e fim, e a roda não. Conferido só com eventos simulados; falta um touchpad de verdade | a roda aproxima e dois dedos movem. Em **Configurações** dá para fixar um dos dois |
| O material melhora a cor entre os pontos | depende da casa: a tabela de perdas tem faixas largas demais para valer em todas | cada casa decide com os próprios pontos. Se os materiais pioram a previsão, todas as paredes pesam o mesmo, e a tela avisa |
| O sinal medido andando bate com o medido parado | **não foi testado:** pede uma pessoa andando pela casa duas vezes, com o mesmo caminho | não entrou. Ficou o passeio guiado, com paradas |
| Dá para estimar o mapa com o roteador em outro lugar | numa casa com 11 pontos, o erro típico foi de 3 dB, dentro dos 6 aceitos, contra 12 dB de um palpite pela média. No pior ponto, 17 dB | entrou, com "Estimativa" escrito, os dois erros à vista e o mesmo teste repetido em cada casa |

## 14.16 Ordem de entrega

| Etapa | O que entra | Por que nesta ordem |
|---|---|---|
| **1. Enxergar** | zoom, andar pelo desenho, **Mostrar** e textos que não se atropelam | resolve o incômodo com as plantas que já existem, sem mexer nos dados |
| **2. Medir direito** | desenho versão 2, milímetros, digitar medidas, passo da grade, ímã | é a base de todo o resto |
| **3. Editar** | selecionar, mover, esticar, propriedades, copiar, desfazer por ação | sem isso, cada erro custa refazer |
| **4. Peças** | portas e janelas de verdade, trena e cotas, áreas, aparelhos, móveis | |
| **5. Planta de fundo** | imagem com escala | |
| **6. Mapa** | "onde dá para", meça aqui, passeio guiado, antes e depois, diferença entre bandas | |
| **7. Andares e materiais** | abas, laje, pesos por material depois do estudo | |
| **8. Wi-Fi da casa** | canais, mesh | |
| **9. Levar para fora** | PDF em escala, SVG, relatório | |

Todas saíram juntas na 0.8.0.

## 14.17 Como saber que ficou bom

- **3,543 m:** digitada no desenho ou no painel, em qualquer zoom, a medida é exatamente 3,543 depois de salvar, fechar, abrir, exportar e importar.
- **Uma casa de verdade** de oito cômodos, com as medidas da trena, sai em até 15 minutos, por quem nunca usou um programa de planta.
- **Nada se abre sozinho:** depois de milhares de edições sorteadas, os cômodos que estavam fechados continuam fechados, nenhuma porta fica sem parede, e desfazer tudo devolve o desenho do começo.
- **Plantas da 0.5.0 à 0.7.0** abrem com o mesmo desenho, e cada ponto medido continua no mesmo lugar.
- **Nenhum texto cobre outro nem um ponto**, com 8 cômodos e 40 pontos, em três tamanhos de janela e nos dois idiomas. No nível **Limpo**, não há texto nenhum.
- **As metas de fluidez** na CI, com uma casa grande gerada na hora.
- **Fotos de todas as telas** nos dois temas, conferidas a olho antes de lançar.

## 14.18 O que fica de fora

- **3D, telhado, elétrica e hidráulica.** Existem programas ótimos para isso; aqui a planta serve para entender o Wi-Fi.
- **Móveis em 3D de verdade, com luz e sombra.** A vista em 3D da 0.9.0 é uma maquete: paredes, blocos e as mesmas cores da planta.
- **Abrir DWG ou DXF.** São formatos grandes, para pouca gente. Uma imagem com escala resolve.
- **Reconhecer paredes numa foto automaticamente.** Erra muito, e corrigir demora mais do que desenhar.
- **Um mapa sem nenhuma medição.** O app não mostra como medido um número que ninguém mediu.
