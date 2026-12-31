# Como o ISP Bench mede

Esta página explica o que o ISP Bench mede, como transforma as medições em números e veredictos e o que ele guarda. É a versão 1 da metodologia. Cada medição gravada leva o número da versão com que foi feita, e o app avisa quando uma comparação mistura versões.

## O que é uma medição

Uma medição é uma sequência de testes feita de uma vez, sempre na mesma ordem e com a mesma duração. Ela pertence a um **cenário**: a combinação que você quer avaliar, como "Operadora X, plano de 500 Mega, em casa". O cômodo é um detalhe de cada medição. Tudo o que o app conclui vem de várias medições de um cenário, nunca de uma só.

### Cabo e Wi-Fi no mesmo cenário

Um cenário aceita todas as conexões, e o app descobre sozinho por qual está medindo. **Os números de cada uma ficam separados:** a média do cabo com o Wi-Fi não descreve nada. O que separa é o meio, o padrão e a banda observados na hora (cabo, Wi-Fi 5 em 5 GHz, Wi-Fi 6 em 5 GHz); os veredictos, a comparação e o relatório tratam cada conexão por si.

- **Duas ligadas ao mesmo tempo.** Com o cabo e o Wi-Fi ligados, o app mede por uma e depois pela outra, e o resultado mostra as duas lado a lado. Uma de cada vez, porque juntas elas dividiriam a mesma internet. Também dá para escolher só uma.
- **Por onde o tráfego sai.** Todas as sondas e o teste de velocidade são presos à placa escolhida, sem mudar a rede do computador e sem administrador. Com uma VPN ligada, escolher a placa mede por fora da VPN.
- **Placa que não diz o padrão.** Uma placa de Wi-Fi parada às vezes não informa o padrão. A medição entra na única conexão que ela pode ser; se houver dúvida entre duas, fica à parte.
- **Cenário de uma conexão só.** Continua possível, por exemplo "só o Wi-Fi": o app mede por ela mesmo com o cabo ligado, e marca o que for medido por outra.

### Cômodos

Enquanto você está na mesma casa, com a mesma operadora, o cenário é um só. Antes de medir, diga em que cômodo o computador está; o app lembra do último. Um cenário novo serve para outra casa ou outra operadora.

- **Os números do Início são de um cômodo de cada vez,** o da última medição ou o que você escolher, com a opção "Casa toda". A média da casa depende de onde se mediu mais, então ela descreve menos do que parece.
- **Corrigir depois.** No Histórico, marque as medições e clique em **Cômodo…**; no resultado, mude o campo "Onde".
- **Comparar.** Em Análise, abra a aba **Cômodos**. Quando os dois lados de outra comparação foram medidos em cômodos diferentes, o app avisa.

Há cinco perfis:

| Perfil | Duração | O que faz |
|---|---|---|
| Rápido | cerca de 1 minuto | 10 s de latência com a rede parada e 10 s de velocidade em cada sentido |
| Padrão | cerca de 4 minutos | 3 min de latência, 15 s de velocidade em cada sentido, DNS, abertura de sites e rota |
| Estabilidade | de 15 a 60 minutos | latência o tempo todo para achar quedas e picos, rota no começo e no fim, velocidade no fim |
| Varredura | cerca de 20 segundos | 5 s de latência e 5 s de velocidade em cada sentido, com o sinal do Wi-Fi lido o tempo todo ([mapa da casa](#mapa-da-casa)) |
| Rede local | menos de 1 minuto | latência e velocidade contra outro computador da casa ([rede local](#rede-local)) |

O perfil Padrão é a unidade das campanhas: é o que dá números comparáveis de um dia para o outro.

## Campanhas

Uma campanha mede um cenário sozinha, em horários marcados, por alguns dias. É ela que mostra como a internet se comporta de verdade.

- **Horários.** O modelo mais simples mede 5 vezes por dia: madrugada, manhã, tarde e duas no horário de pico (das 19h às 23h). Outros medem de hora em hora ou a cada 30 minutos, o dia inteiro, para ver o desenho completo do dia. O campo de horários aceita uma lista ou "a cada hora" e "a cada 30 min", que é o mínimo. Cada medição começa até 15 minutos depois da hora marcada, por sorteio, para não cair sempre no mesmo minuto.
- **Todas as conexões.** Com o cabo e o Wi-Fi ligados, cada horário pode medir pelos dois, um depois do outro. Conta como um horário só, e gasta o dobro de dados.
- **Computador desligado ou suspenso.** Quando ele volta, o app mede uma vez só, e essa medição vale pelo último horário que passou. Os outros ficam como perdidos, e a campanha segue nos próximos horários, sem se estender. O mapa da campanha mostra o que foi medido, perdido e pulado.
- **Medições puladas.** Se o computador está em outra rede Wi-Fi, sem rede ou num meio diferente do cenário (no Wi-Fi, quando o cenário é o cabo), a medição é pulada, com o motivo. Medir a internet do escritório dentro do cenário da casa estragaria a comparação.
- **Internet fora do ar não é pulada.** Com o computador na rede certa e a internet sem responder, a medição é feita e registrada como falha: é o que uma campanha precisa mostrar.
- **Velocidade em rodízio.** O teste de velocidade é o que gasta dados. Quando ele não vai em todas as medições, muda de horário a cada dia, então no fim da campanha todos os horários têm medidas. Os modelos de hora em hora e de 30 minutos fazem 8 por dia, o que cobre todos os horários numa semana.
- **Limite do M-Lab.** A [política de uso](https://www.measurementlab.net/aup/) dele pede que programas automáticos façam no máximo 4 testes por dia, e a partir de 40 num dia ele para de responder. As campanhas respeitam os 4, somando todas as do computador; as outras medições saem sem velocidade. Para medir a velocidade mais vezes, use a Cloudflare.
- **Isso parece um ataque?** Não. Fora do teste de velocidade, cada destino recebe uma sonda por segundo durante a medição, menos do que uma página aberta. A busca por [microcortes](#microcortes) manda 25 por segundo por 20 segundos, menos do que uma chamada de voz. Se um servidor recusar, a medição registra a falha e as outras seguem.
- **Tráfego de internet.** A estimativa usa a velocidade já medida no cenário ou, sem ela, a do plano. Sem nenhuma das duas, o app diz que não sabe. É o que passa pela internet, não o que fica no computador: o que o teste baixa é descartado, e cada medição guarda cerca de 70 KB de resultados.

## As fases

1. **Preparação.** O app lê o contexto da conexão (cabo ou Wi-Fi, banda, canal e sinal do Wi-Fi, VPN, tráfego de outros programas) e [em que condições](#em-que-condições-foi-medido) a medição é feita, descobre o roteador e o primeiro equipamento da operadora pelos primeiros saltos da rota, escolhe o servidor do teste de velocidade e confere se o IPv6 funciona.
2. **Latência com a rede parada.** Uma sonda por segundo para cada destino.
3. **Velocidade.** Download e depois upload. Enquanto isso, cinco sondas por segundo vão para o roteador e para a Cloudflare: é a latência sob carga.
4. **DNS e sites.** Dez consultas de nomes famosos ao DNS em uso e ao da Cloudflare, mais dez de sites menos visitados aos mesmos dois, e cinco aberturas de página (o tempo até o primeiro byte por HTTPS). Veja [Aviso do DNS](#aviso-do-dns).
5. **Rota.** O caminho até os destinos de referência, salto a salto.
6. **Microcortes.** Muitos pacotes por segundo, por 20 segundos (10 no perfil Rápido). Veja [Microcortes](#microcortes).
7. **Serviços.** Quanto tempo os serviços do dia a dia levam para atender. Veja [Serviços](#serviços).
8. **Redes em volta.** Só no Wi-Fi: o app conta as outras redes e quantas usam o mesmo canal. A busca ocupa a placa de rede por alguns segundos, então fica para o fim, quando tudo já foi medido.

As fases 6 e 7 são da versão 0.6.0. Elas vêm depois das que já existiam, para os números de antes e de agora continuarem comparáveis.

Se você cancelar no meio, o que foi medido até ali fica guardado, marcado como cancelado.

## Os destinos

| Destino | Para quê |
|---|---|
| Seu roteador | Separa problema do Wi-Fi ou do cabo de problema da operadora |
| Primeiro equipamento da operadora | A primeira parada pública depois do roteador |
| Cloudflare, Google e Quad9 | Referências: a "latência" do app é a mediana delas |
| NIC.br | Um destino brasileiro neutro |
| Data center da AWS em São Paulo | Onde muitos serviços brasileiros rodam |
| Servidores da Steam em São Paulo | Jogos online |
| AWS nos EUA (Virgínia) | Uma referência internacional |
| DNS em uso e o da Cloudflare | Quanto tempo leva para achar um endereço, de sites famosos e dos menos visitados |
| Google e Cloudflare por HTTPS | O tempo de abrir uma página |
| Os [serviços](#serviços) da sua lista | Se o que você usa todo dia atende rápido e de perto |

A lista completa, com os endereços e as sondas de cada destino, fica no catálogo do app (`src/ispbench/data/targets.toml`). Uma mudança no catálogo muda a versão dele, que também vai gravada em cada medição.

## As sondas

- **ICMP (ping)** é a sonda principal. No Linux o app usa o ping sem privilégio do próprio sistema e o horário de chegada que o kernel marca. No Windows, a API de ping do sistema.
- **TCP** mede o tempo de abrir uma conexão. Serve quando o ICMP não está disponível e para conferir o ICMP: muitos destinos limitam o ping, e uma perda que só o ICMP mostra é limitação do destino, não defeito da sua conexão. O app marca esses casos e não os conta como perda.
- Uma sonda sem resposta em 2 segundos é uma **perda**. Uma perda nunca vira 0 ms, e um teste que falhou nunca vira 0 Mbps: o app guarda que falhou e por quê.

## Os números

| Número | Como é calculado |
|---|---|
| Latência | Mediana do tempo de ida e volta com a rede parada |
| p95 | O tempo que 95% das sondas não passaram: mostra os picos |
| Jitter | Média da diferença entre duas respostas seguidas |
| Perda | Sondas sem resposta, em porcentagem de todas as enviadas |
| Download e upload | Mediana da vazão medida a cada 250 ms, depois de 2 s de aquecimento, em 6 conexões |
| Bufferbloat | Quanto a latência até a Cloudflare sobe com a rede ocupada, comparada com a rede parada |
| Microcorte | Um décimo de segundo ou mais sem chegar nada, nos dois destinos ao mesmo tempo |
| Queda | Todos os destinos de referência sem resposta por 5 segundos ou mais |
| Estabilidade | De 0 a 100, o quanto dá para contar com a conexão ([como é feita](#estabilidade)) |

A nota de bufferbloat vai de A a F: A abaixo de 5 ms, B abaixo de 30, C abaixo de 60, D abaixo de 200 e F acima.

O teste de velocidade usa a Cloudflare. O app também sabe usar o NDT7 do M-Lab, que é aberto e usado em pesquisa, mas o M-Lab publica cada resultado junto com o IP de quem testou. Por isso ele só roda depois que você concorda com isso. O NDT7 usa uma conexão só, então costuma dar um número menor que o da Cloudflare, que usa 6: compare medições feitas com o mesmo provedor.

### Estabilidade

Velocidade diz quanto chega; a estabilidade diz se dá para contar com isso. É uma nota de 0 a 100 por medição, feita só de números que já foram medidos:

| Item | O que é | 100 | 60 | 0 |
|---|---|---|---|---|
| Perda | pacotes que não voltaram | 0% | 1% | 5% |
| Jitter | quanto a latência varia de um instante para o outro | até 1 ms | 12 ms | 50 ms |
| Picos | p95 menos a latência normal | até 3 ms | 24 ms | 100 ms |
| Microcortes | por minuto | nenhum | 1 | 6 |
| Constância | quanto o download se mantém durante o teste | 90% ou mais | 60% | 20% |
| Porta do cabo | só entra quando a porta caiu | — | — | caiu no meio da medição (40 se já estava abaixo do normal) |

Entre dois pontos da tabela a nota segue uma linha reta. **Metade da nota é a média dos itens e metade é o pior deles**: uma coisa só, dando errado, já estraga uma chamada, por melhores que sejam as outras. De 90 para cima é "muito estável"; de 75, "estável"; de 50, "oscila"; abaixo disso, "instável". Sem perda nem jitter medidos não há nota.

A nota é calculada na hora de mostrar (`src/ispbench/analysis/stability.py`). Mudar um limite não muda nenhuma medição.

### Porta do cabo

Uma porta gigabit usa os quatro pares de fios do cabo; 100 Mbps funciona com dois. Quando um par perde o contato, a placa e o roteador combinam a velocidade menor sem avisar ninguém. Um cabo que vai e volta entre as duas tem um defeito físico: crimpagem ruim, conector frouxo, cabo gasto ou porta com pino torto. A operadora não tem culpa, e todo teste a partir dali para em 94 Mbps.

- **Em cada medição,** o app compara a velocidade da porta com a maior que ela já teve ali, com a mesma placa, e com a que as duas pontas dizem suportar. Abaixo disso, a medição ganha um aviso, o diagnóstico aponta o cabo e a Análise oferece tirar aquelas medições da comparação entre operadoras. As medições antigas foram conferidas também.
- **Entre as medições,** o vigia lê a porta a cada 2 segundos. Uma velocidade menor só conta depois de durar 6 segundos, porque duas pontas passam pelas menores até combinar. Sem contato por até 1 minuto é um mau contato; por mais tempo, alguém tirou o cabo.
- **Onde aparece:** na tela Quedas, com cada vez que caiu, quanto durou e o que fazer; no Início, enquanto o cabo está abaixo do normal ou se caiu nos últimos 7 dias; e num aviso do sistema na hora em que acontece. Uma placa ou um roteador que só fazem 100 Mbps não são um problema, e não geram aviso.

### Quedas

Uma queda é quando nenhum destino de referência responde por 5 segundos ou mais. Se o computador está na rede e nada além do roteador responde, por meio nenhum, a queda é a medição inteira. Fora das medições, quem vê as quedas é o [vigia](#vigia-de-quedas).

### Microcortes

Uma página nem nota um corte de dois décimos de segundo. Uma chamada perde uma sílaba, e um jogo dá um salto. Uma sonda por segundo não enxerga isso, então no fim da medição o app manda 25 pacotes por segundo para o roteador, para a Cloudflare e para o Google, ao mesmo tempo.

- **O que é um corte:** 0,1 segundo ou mais sem chegar nada. Tanto faz se os pacotes se perderam ou se chegaram todos juntos, atrasados: para uma chamada é a mesma coisa. Um ou dois pacotes perdidos em seguida não chegam a isso; três, sim.
- **De quem foi:** se o roteador também ficou mudo naquele momento, o corte foi no Wi-Fi, no cabo ou no próprio roteador. Se ele respondeu o tempo todo, foi depois dele.
- **Só conta o que os dois servidores mostram.** Um corte que só a Cloudflare teve é dela, ou ela está limitando o ping. Num teste curto antes de esta fase existir, os destinos aceitaram os 25 pacotes por segundo sem perder nenhum.
- **Para comparar,** o número é o de microcortes por minuto. As sondas desta fase não entram na latência, no jitter nem na perda.

### Serviços

O app abre uma conexão com o YouTube, o Netflix, o WhatsApp, o Instagram, a Twitch e a Steam e mede quanto cada um demora para atender (o tempo do TCP, mediana de 5 tentativas, ou de 3 no perfil Rápido). Ele não entra em conta nenhuma nem baixa nada.

- **Perto ou longe.** Os serviços grandes têm servidores espalhados pelo mundo, e o DNS e a operadora decidem qual atende você. "Perto" é até 30 ms a mais que a latência da sua internet; "longe", a partir de 80 ms a mais, o que costuma ser outro país.
- **A lista é sua.** Em **Configurações > Teste de velocidade > Serviços** dá para trocar os seis por até 12 sites quaisquer, ou desligar.

## Vigia de quedas

Uma campanha mede de meia em meia hora, e uma queda de dois minutos cabe entre duas medições. O vigia é opcional: ligado, ele manda uma sonda por segundo, mesmo com o app fechado, e anota cada queda.

- **O que é uma queda:** quatro sondas seguidas sem resposta. Elas se revezam entre Cloudflare, Google e Quad9 e, quando uma falta, vão para os três ao mesmo tempo. A queda começa na primeira perdida e termina na primeira que volta. Nos testes com quedas provocadas, ele achou todas as de 5 segundos ou mais, com erro de até 1 segundo.
- **De quem foi:** junto de cada sonda vai uma para o roteador. Se ele responde durante a queda, ela é da operadora; se não, é do Wi-Fi, do cabo ou do roteador.
- **Quanto do tempo a operadora esteve no ar** conta só as quedas dela, sobre o tempo em que o vigia estava olhando. Computador desligado, suspenso ou em outra rede não conta para nenhum lado.
- **Só a rede do cenário.** Em outra rede Wi-Fi ou com VPN ele espera, porque a queda do escritório não é da operadora de casa.
- **O cabo também:** ele anota quando a [porta de rede](#porta-do-cabo) cai de gigabit para 100 Mbps.
- **O que custa:** cerca de 20 MB de internet por dia, 0,1% de um núcleo do processador e 40 MB de memória.

## Eventos

Trocar o roteador, mudar de plano ou receber o técnico explica um gráfico um mês depois. Um evento é uma anotação com data. Ele aparece nos gráficos e no relatório e, em **Análise > Mais análises > Antes e depois**, separa as medições do cenário em dois lados. A conta é a mesma de [qualquer comparação](#quem-é-melhor): pelo menos 5 dias de cada lado para concluir.

## Rede local

Testar o Wi-Fi pela internet tem um teto: o plano. Com um plano de 500 Mbps, um Wi-Fi que entrega 600 e outro que entrega 1.200 empatam em 500. Por isso o app também mede entre dois computadores da casa: um, ligado ao roteador por cabo, é o **parceiro**; o outro mede contra ele.

- **O que mede:** a velocidade nos dois sentidos, em 4 conexões, com as mesmas regras do teste pela internet, e a latência até o parceiro. O envio é contado por quem recebe.
- **Rodadas alternadas.** Para comparar dois cenários, o app mede A, B, A, B, 5 vezes cada. Assim o vizinho que liga o micro-ondas atrapalha os dois por igual. A cada rodada ele confere o meio, a banda e o padrão do Wi-Fi e só mede na conexão que o cenário diz.
- **Separado da internet.** Esses números não entram nos veredictos nem nos indicadores: só aparecem na própria medição, no histórico e na comparação entre os dois cenários.

## Mapa da casa

O mapa mostra onde o Wi-Fi é bom e onde não é. Você desenha a planta, leva o computador a um lugar, clica nele e mede. O mapa vale só para o Wi-Fi.

**O cabo não entra em nada disso.** Ele dá o mesmo resultado na casa toda, e uma medição por cabo feita no quarto não diz nada do Wi-Fi do quarto. Ela pode ter o cômodo anotado, mas fica fora do mapa, da simulação e de toda comparação entre cômodos: no Início, na Análise, no relatório e no terminal. Com o cabo e o Wi-Fi ligados ao mesmo tempo, o mapa mede pelo Wi-Fi. Só com o cabo, o app pede para conectar ao Wi-Fi antes.

- **Cada ponto é uma varredura** de cerca de 20 segundos, com o computador parado. O sinal é lido duas vezes por segundo e o mapa usa a mediana, porque uma leitura só varia vários dBm.
- **O que o mapa mostra:** sinal, download, upload, latência até o roteador, estabilidade, microcortes ou a velocidade contra outro computador da casa. O sinal tem escala fixa, de −85 a −45 dBm, para mapas de dias diferentes terem as mesmas cores. As velocidades começam do zero e vão até a maior medida.
- **Entre um ponto e outro** (`src/ispbench/analysis/heatmap.py`), o valor é a média dos 8 pontos mais próximos, pesando menos os mais distantes. A distância é a do caminho: passar por uma porta não custa nada, e atravessar uma parede de tijolo conta como 4 metros a mais. A cor entre os pontos é uma estimativa; os números escritos são os medidos.
- **Onde a cor some, falta medir.** Ela é cheia até 3 metros de um ponto e acaba a 7.
- **Várias medições no mesmo lugar** contam como uma, pela mediana.
- **Uma conexão de cada vez.** O 2,4 GHz e o 5 GHz chegam a lugares diferentes, então cada um tem o seu mapa.
- **Medições sem ponto,** que só dizem o cômodo, entram junto do nome dele na planta, enquanto não houver um ponto medido ali.
- **"Pior lugar"** só aparece quando a diferença importa: 12 dB no sinal, um quarto do maior valor nas velocidades. Abaixo disso, o app diz que está quase igual.

### Material das paredes

Cada parede, porta e janela pode ter um material. Ele não muda nenhum número medido: muda **quanto a parede separa um ponto do outro** na hora de pintar.

| Material | Perda típica em 5 GHz | Conta como |
|---|---|---|
| Vidro comum | 3,5 dB | 0,8 m |
| Madeira | 5 dB | 1,1 m |
| Drywall ou gesso | 7,5 dB | 1,7 m |
| Tijolo, bloco de concreto ou "não sei" | 17,5 a 18 dB | 4 m |
| Tijolo grosso (24 cm) | 22,5 dB | 5,1 m |
| Vidro metalizado | 25 dB | 5,7 m |
| Concreto | 28 dB | 6,4 m |
| Metal | 30 dB | 6,9 m |
| Concreto grosso (20 cm) | 45 dB | 10,3 m |
| Concreto armado | 50 dB | 11,4 m |

As perdas são o meio das faixas de uma [tabela de instaladores](https://interline.pl/Information-and-Tips/Building-Materials-and-Wi-Fi-Signal-Loss-2.4-GHz-and-5-GHz), que se diz só orientação. Por isso **a casa tem a palavra final**: o app tira cada ponto medido, prevê o valor dele pelos outros e compara o erro com e sem os materiais. Se eles pioram a previsão, todas as paredes voltam a pesar o mesmo, e a tela diz isso.

Uma porta com material conta como fechada. Sem material, conta como aberta. Entre dois andares contam a altura (2,8 m) e a laje. Uma laje de concreto separa os dois por completo; por uma de madeira, os pontos de um andar ainda ajudam a pintar o outro.

### Onde dá para

Em vez de um degradê, a casa em três áreas: **dá bem**, **no limite** e **não dá**, para chamadas de vídeo, vídeo em 4K, jogos online e trabalho. Os limites são os mesmos dos [veredictos por uso](#veredictos), aplicados ao que foi medido em cada ponto.

### Antes e depois, e uma conexão contra outra

Os dois mapas usam a mesma escala. Na diferença, a cor só aparece onde os dois lados foram medidos por perto, e "melhorou" ou "piorou" só conta a diferença que se nota.

### Simulação do Wi-Fi

A aba **Simular** mostra como o sinal se espalha pela casa a partir da planta: onde está o roteador, de que são as paredes e, quando existem, o que foi medido. É uma estimativa, e a tela diz quanto ela pode errar (`src/ispbench/analysis/propagation.py` e `src/ispbench/simulation.py`).

O sinal num lugar é o do aparelho a 1 metro, menos o que a distância tira, menos o que cada parede do caminho tira:

| Faixa | A 1 metro | Dez vezes mais longe | Cada parede de tijolo |
|---|---|---|---|
| 2,4 GHz | −32 dBm | −21 dB | −3,8 dB |
| 5 GHz | −36 dBm | −21 dB | −7,4 dB |
| 6 GHz | −38 dBm | −21 dB | −8,1 dB |

- **Esses números são só o começo.** A queda com a distância segue medidas publicadas, como as [deste estudo em 5 GHz](https://arxiv.org/abs/1812.00667), que achou 20,6 dB. A perda das paredes é 42% da tabela de materiais acima: um ponto de partida escolhido para o app, porque a tabela é de paredes isoladas e numa casa o sinal também dá a volta pelas portas. É o número que mais muda com as suas medições.
- **Cada lugar medido puxa a conta para a sua casa.** Com nenhum, vale a casa comum e o erro pode passar de 10 dB. Com 5 ou mais, o app tira cada lugar, prevê o sinal dele pelos outros e mostra quanto errou.
- **Uma faixa ensina a outra.** Quem só mediu em 5 GHz vê também 2,4 e 6 GHz, com um erro maior escrito na tela.
- **Portas sem material contam como abertas,** e janelas contam como vidro. Entre dois andares contam a altura e a laje. Geladeira, espelho grande e aquário contam como metal.
- **Vários aparelhos:** cada lugar fica com o que chega mais forte. O computador de verdade às vezes teima em ficar no mais distante, e a janela **Canais e aparelhos** mostra quando isso acontece.
- **Sinal bom** é de −67 dBm para cima; abaixo de −75 dBm, é fraco demais.
- **Velocidade esperada** é a que o padrão Wi-Fi 6 permite com aquele sinal, em canais de 20, 80 e 160 MHz e duas antenas, menos o que se perde no caminho. Serve para comparar lugares, e não promete um número.

**Ela também ajuda o mapa medido.** Com um roteador na planta e 5 lugares ou mais, o app compara dois jeitos de pintar entre os pontos: só pela média dos vizinhos, ou pela queda do sinal corrigida pelos vizinhos. Fica com o segundo só quando ele acerta melhor os próprios pontos. Numa casa de verdade com 11 pontos, o erro típico caiu de 3,2 para 1,9 dB. Os números escritos continuam sendo os medidos, e onde falta medir a cor continua sumindo.

#### O que a planta não mostra

Ferragem dentro da parede, um armário de metal e um espelho seguram o sinal, e quase nunca estão no desenho. As medições mostram onde estão (`src/ispbench/analysis/tomography.py`).

Cada medição é uma linha reta do roteador até o lugar. Se o sinal chega mais fraco do que a planta explica, a diferença se perdeu em algum ponto da linha: numa das paredes ou num dos pedaços de chão de cerca de 1 metro por onde ela passa. Quando várias linhas se cruzam no mesmo trecho e todas perdem sinal, o culpado aparece. É a **tomografia de rádio**, usada para achar objetos dentro de prédios ([Agrawal e Patwari, 2009](https://doi.org/10.1109/TWC.2009.071293); [Hamilton e outros, 2014](https://doi.org/10.1109/JSTSP.2013.2287471)).

- **Poucos pontos mexem pouco.** Toda parede começa no que o material dela diz, e só se afasta se as medições pedirem.
- **O app só conta o que tem segurança para contar.** Uma parede aparece na lista quando foge do material em 3 dB ou mais, e em pelo menos 1,3 vez a própria dúvida.
- **Com o roteador num lugar só,** dá para saber que algo segura o sinal numa direção, mas nem sempre em que ponto dela. Leve o roteador a outro canto por alguns minutos, guarde o lugar com **Já mudei de lugar** e meça de novo. O app sabe onde ele estava em cada medição.

#### O melhor lugar para o roteador

O app monta 20 casas diferentes, todas de acordo com as suas medições, e testa cerca de 100 lugares em cada uma. Escolhe o que deixa mais da casa com sinal bom na média delas, a pelo menos 30 cm das paredes. A margem é o que acontece entre a pior e a melhor dessas casas, e a linha pontilhada cerca onde ele se sai quase tão bem.

Para conferir, `scripts/simulated_homes.py` inventa casas em que a planta está errada: paredes de outro material, algumas com ferragem, e armários de metal que ninguém desenhou. Em 100 casas que não serviram para ajustar nada:

| | 10 lugares medidos | 25 lugares medidos |
|---|---|---|
| Erro do sinal onde não se mediu, com a conta antiga | 6,1 dB | 5,7 dB |
| O mesmo, com a tomografia | 5,5 dB | 4,2 dB |
| Quanto da casa o roteador perdia onde estava, para o melhor lugar possível | 20,0 pontos | 20,0 pontos |
| Quanto perde no lugar que o app escolheu | 4,0 pontos | 3,7 pontos |
| O ganho ficou dentro da margem mostrada | 88% das casas | 84% das casas |

São casas inventadas, com ondas que andam em linha reta. Na sua, móveis, pessoas e reflexos também contam: leve o aparelho, meça de novo e compare.

### Canais em volta

A janela **Canais e aparelhos** soma, em cada canal, quanto as outras redes ocupam o ar: uma rede que chega forte (acima de −67 dBm) pesa 1; as mais fracas pesam 0,6, 0,3 ou 0,1. Em 2,4 GHz, um canal também ouve os vizinhos, porque eles se sobrepõem. O app só sugere trocar quando o outro canal tem menos da metade do peso do atual, porque a vizinhança muda de um dia para o outro.

Andando pela casa com um repetidor ou mesh, o app manda pacotes seguidos ao roteador e lê a cada instante em que aparelho o computador está. Cada troca mostra quanto tempo a conexão parou. O computador está **preso** quando fica mais de 8 segundos num aparelho abaixo de −70 dBm, com outro da casa pelo menos 12 dB mais forte por perto.

Comece por um ponto no meio de cada cômodo e outro no canto mais longe do roteador. Meça de novo onde o app marcar.

## O que o app observa

Cada medição leva observações quando algo pode ter afetado o resultado:

- outro programa usando a internet durante a medição;
- VPN ligada;
- o cenário é de uma conexão só, e o computador estava em outra (cabo, Wi-Fi) ou em outra banda de Wi-Fi;
- a conexão mudou no meio da medição;
- o destino limitou o ping;
- o processador ficou no limite durante o teste de velocidade (90% do computador, ou 95% de um núcleo só com o app): o número pode ser do computador, e não da internet;
- o teste de velocidade falhou;
- a porta de rede baixou de velocidade no meio da medição, o que costuma ser cabo ou conector ruim;
- houve queda.

As observações não apagam nada: aparecem junto dos números para você decidir. Uma medição que não representa a sua conexão pode ser **desconsiderada**: continua no histórico, mas sai das médias, dos veredictos, das comparações e do relatório.

### Em que condições foi medido

Cada medição guarda o cenário em que foi feita, para uma pesquisa futura poder separar o efeito da internet do efeito do equipamento:

| O quê | De onde vem |
|---|---|
| **Computador:** fabricante, modelo, tipo, processador, memória, sistema | o próprio sistema (DMI no Linux, Registro no Windows) |
| **Estado do computador:** tomada ou bateria, modo de energia, memória em uso, uso do processador em repouso e no teste de velocidade | o sistema, durante a medição |
| **Placa de rede:** modelo, driver, firmware, barramento e, no USB, a velocidade da porta, MTU, pacotes com erro durante a medição | o sistema |
| **Wi-Fi:** padrão, banda, canal, largura, sinal, velocidade do rádio, em repouso e durante o teste, antenas em uso, economia de energia, redes em volta | o sistema |
| **Wi-Fi por dentro:** ruído, quanto do tempo o canal estava ocupado por outros (com este computador quieto) e quantos pacotes a placa precisou reenviar | a placa, no Linux; muitas não contam tudo |
| **Rede:** roteador, operadora, quem responde o DNS, IPv6, endereço próprio ou dividido (CGNAT) | o roteador (UPnP), o teste de velocidade e a rota |

O que o sistema ou o roteador não informam fica sem registro, nunca adivinhado. Um contador da placa que nunca saiu do zero depois de mil pacotes é um que ela não usa, e também fica sem registro. Muitos roteadores não dizem o modelo; o app então reconhece a troca pelo endereço físico dele, que só fica neste computador.

- **Filtrar.** O Histórico filtra por computador, placa de rede, tipo de conexão e rede, e a tela Análise põe lado a lado dois computadores, duas placas ou duas redes.
- **O que mudou.** O resultado mostra o que está diferente da medição anterior do mesmo cenário.
- **Mudança de cenário.** Dentro de uma mesma conexão, trocar de roteador, computador, placa, rede, operadora ou DNS, ou mudar a largura do canal, faz outra situação: juntar as duas numa média só não descreve nenhuma. O Início avisa e oferece separar as medições novas em outro cenário. Mudar só de canal não conta, porque o Wi-Fi faz isso sozinho.
- **Mover.** Uma medição passada para outro cenário mantém os números e é conferida de novo contra o cenário que a recebe (cabo ou Wi-Fi, e a banda).

## Veredictos

O app diz, para cada uso, se a conexão está **Ótima**, **Boa**, **Regular** ou **Ruim**: navegação, vídeo em 4K, chamadas de vídeo, jogos online e trabalho remoto. Também dá um veredicto para tipos de jogo (tiro competitivo, MOBA, MMO, jogo na nuvem) e de chamada (voz, vídeo em grupo, compartilhar a tela).

- Cada uso tem critérios com limites, e o veredicto é o do pior critério. O app sempre diz qual critério decidiu, por exemplo "Regular para jogos online: perda de 2,1%".
- Os limites e as fontes de cada um ficam em `src/ispbench/data/thresholds.toml`. Eles são aplicados na hora de mostrar: mudar um limite não muda nenhuma medição gravada.
- Velocidade conta pelos piores momentos (o percentil 10 entre as medições), porque é neles que a conexão atrapalha.
- Quando um período do dia é pior que o conjunto, o veredicto diz qual, por exemplo "à noite, ruim".
- Com menos de 10 medições, o veredicto leva o aviso "poucos dados".

**Nota de chamada.** A nota de 1 a 5 vem do E-model (ITU-T G.107), na forma simplificada de Cole e Rosenbluth. O atraso de uma ponta à outra é metade da latência, mais duas vezes o jitter (o que o programa de chamada segura de reserva) e mais 20 ms do codec. A perda usa os valores de um codec de voz comum com recuperação de perdas. A nota é calculada com a rede parada e também com a rede ocupada enviando, que é o que acontece quando alguém sobe um arquivo durante a chamada.

**Tipo de NAT.** Para jogos, o app pergunta a dois servidores STUN que endereço e porta eles veem. Mesma porta nos dois é um NAT que facilita (cone); portas diferentes é um NAT estrito (simétrico), o que mais atrapalha jogos com outras pessoas. O endereço público que os servidores devolvem só existe na memória durante o teste e nunca é gravado.

## Análise

A tela separa quatro perguntas, cada uma na sua aba, para não misturar o que não se compara:

- **Uma conexão:** como ela é, sozinha, ao longo do dia.
- **Operadoras:** uma linha para cada, medidas pelo mesmo meio. Com as duas medidas por cabo, a comparação começa por ele, porque o Wi-Fi põe o mesmo teto em todas. Com **Os dois, separados**, cada operadora ganha uma linha por cabo e outra por tipo de Wi-Fi.
- **Cabo e Wi-Fi:** na mesma casa e na mesma operadora.
- **Cômodos:** só por Wi-Fi, na mesma casa.

Todas começam pelos mesmos quatro gráficos: latência, download e upload ao longo do dia, e a [estabilidade](#estabilidade). Nos três primeiros, cada ponto é a média das medições daquela hora. Uma hora com menos de 3 medições fica apagada, e uma hora sem nenhuma vira lacuna, nunca uma linha ligando pontos distantes. **+ Linha** monta uma linha sob medida, como "Operadora B, Wi-Fi 6, quarto", e até 6 dividem o mesmo gráfico.

### Igualar condições

Ligado por padrão. Deixa em todas as linhas só o que dá para comparar: as mesmas horas, os mesmos dias da semana, o mesmo computador, cabo com cabo, o mesmo teste de velocidade e, no Wi-Fi, sinal parecido. O que está sendo comparado não é igualado, e a tela diz quantas medições ficaram de fora e por quê. Quando igualar deixaria menos de 5 dias, ele não acontece, e a tela avisa.

### Quem é melhor

Se a velocidade de um lado veio do M-Lab e a do outro da Cloudflare, o app avisa: cada teste tem o seu jeito de medir, e a diferença pode vir daí. A conta é a mesma:

- **A unidade é o dia, não a medição nem a sonda.** Medições do mesmo dia se parecem: um dia em que a operadora teve problema é um dia ruim, tenha ele 5 ou 48 medições. Contar cada medição como independente daria uma certeza falsa. Na rede local, sem a operadora no caminho e com os lados alternados na mesma hora, a unidade é a medição.
- **Várias perguntas pedem mais certeza.** Com doze métricas comparadas de uma vez, alguma daria diferente só por sorte. As margens são corrigidas pelo método de Holm, para a chance de um engano ser 5% na comparação inteira, e não em cada número.
- Para cada número, o valor de um lado é a média das medianas de cada dia, então todo dia pesa igual. O que é raro (perda, microcortes, tempo sem internet e a nota de estabilidade) usa a média do dia: um dia com duas quedas em dez medições tem mediana zero, e o problema sumiria. A diferença entre os lados ganha um intervalo de confiança de 95% pelo teste t de Welch, que fica mais largo com poucos dias. Em simulações com duas operadoras idênticas, a conclusão errada aparece em no máximo 7% dos casos, com 1, 5 ou 48 medições por dia.
- A conclusão sai em palavras:
  - **A é melhor** ou **B é melhor**: o intervalo não passa pelo zero e a diferença é grande o bastante para notar;
  - **Sem diferença relevante**: o intervalo inteiro fica dentro do que não dá para notar;
  - **Inconclusivo**: ainda não dá para dizer. Pela variação já vista, o app estima quantos dias devem bastar;
  - **Poucos dados**: medições em menos de 5 dias em um dos dois.
- "Grande o bastante para notar" é 10% da velocidade de A, 5 ms de latência, 2 ms de jitter, 0,5 ponto de perda, 10 ms de bufferbloat e 5 pontos de estabilidade.
- A hora do dia muda muito a internet. Quando A e B foram medidos em horários diferentes, a comparação avisa e compara também período por período: madrugada (0h às 6h), manhã (6h às 12h), tarde (12h às 18h) e noite (18h às 24h).

**Explicar esta diferença** mostra o que mudou junto com o resultado: roteador, canal, DNS, horário, computador. É uma lista de suspeitos, não de culpados: mudar junto não quer dizer que foi a causa.

O app, o relatório e `ispbench analyze` usam a mesma conta (`src/ispbench/explore/`), e um teste confere que dão os mesmos números.

## Placar da operadora

A tela **Operadoras** dá até cinco notas de 0 a 10 a cada cenário (`src/ispbench/analysis/scoreboard.py`). Contam os últimos 90 dias medidos de cada um, e só o cabo quando há 3 dias ou mais por cabo. Medições com VPN ficam de fora.

| Nota | Média de |
|---|---|
| **Entrega** | quanto do plano chega das 19h às 23h; em quantas medições o download passou de 80% do contratado; quanto do upload chega |
| **Constância** | o pior download do dia contra o melhor do mesmo dia; quanto a velocidade se mantém dentro de um teste |
| **Resposta** | latência normal; latência nos piores 5%; quanto ela sobe com a rede ocupada |
| **Quedas** | tempo no ar; quedas por mês; quanto cada uma dura. Só as da operadora, vistas pelo vigia |
| **Chamadas e jogos** | jitter, perda, microcortes e a nota de chamada |

Cada número vira uma nota por uma escala de pontos ligados por retas. Alguns exemplos: 15 ms de latência valem 9 e 60 ms valem 4; 80% do plano vale 7; 4 quedas por mês valem 6,5. A lista completa está no código, ao lado de cada nome.

- **O dia é a unidade.** Primeiro sai o valor de cada dia, e depois a média dos dias. Nenhuma nota aparece com menos de 3 dias.
- **A faixa em volta da nota** diz até onde ela pode mudar. O app refaz a conta sem um dia de cada vez, e vê o quanto a nota balança (jackknife, 95%). Em Quedas, a faixa nunca é menor do que o efeito de uma queda a mais: dez dias sem cair não prometem um mês sem cair.
- **Uma operadora só ganha uma pergunta** quando a distância entre as duas notas passa de 0,5 e da dúvida das duas juntas.
- **A nota geral** só existe depois que você diz o que importa. "Importa muito" pesa 3 vezes "Importa".

### Comparação justa

Antes de dizer quem ganha, o app confere o que poderia explicar a diferença sozinho: dias suficientes (7 de cada lado, para ter um fim de semana), cabo nos dois, mesmos horários, mesmo computador, mesmo teste de velocidade, nada segurando a velocidade e a mesma época (até 45 dias entre um lado e o outro). O **próximo passo** é o que falta, um de cada vez.

### O plano serve?

Você diz o que a casa faz ao mesmo tempo, e o app soma. Os números vêm de quem oferece o serviço: Netflix ([15 Mbps em 4K](https://help.netflix.com/pt/node/306)), Zoom ([3,0 e 3,8 Mbps em 1080p](https://support.zoom.com/hc/en/article?id=zm_kb&sysparm_article=KB0060748)) e Twitch ([6 Mbps em 1080p](https://help.twitch.tv/s/article/broadcasting-guidelines)), alguns com folga escrita na tela. Do outro lado está a velocidade que 9 em cada 10 medições alcançam no horário de pico. Serve com folga quando sobra o dobro; serve quando sobram 30%.

### O que mudou

O app põe os dias em fila e testa todos os lugares onde ela poderia ser cortada em duas. O corte vira uma mudança quando três coisas acontecem: há pelo menos 4 dias de cada lado, a diferença é uma que se nota (a mesma régua da Análise), e o acaso faria um corte assim em **algum** lugar da fila em menos de 5% das vezes. Em 40 conexões inventadas que só variavam, ele viu mudança em no máximo 2.

"Hoje saiu do normal" compara o dia com os 28 anteriores, com pelo menos 5 deles medidos.

## Caminho e interferência

Em Operadoras, a aba Caminho responde se a operadora atrapalha. A conferência só roda quando você pede.

- **DNS que inventa:** o app pergunta por um nome sorteado que ninguém registrou. A resposta certa é "não existe". Um endereço no lugar quer dizer que o DNS inventa, em geral para mostrar propaganda.
- **Consultas desviadas:** a mesma pergunta vai a um endereço reservado para documentação (RFC 5737), onde não há servidor nenhum. Se vier resposta, alguém no caminho respondeu no lugar, e trocar de DNS não adianta.
- **IPv6:** só é "quebrado" quando o computador tem um endereço público de IPv6 e nenhuma conexão passa por ele, em duas tentativas. Não ter IPv6 é uma nota, e não um defeito.
- **Portas:** o app abre e fecha uma conexão com servidores conhecidos, na porta que cada um usa de verdade. A 25 fechada é o esperado numa casa brasileira, contra spam.
- **Redes do caminho:** os equipamentos que respondem são agrupados pela empresa dona do endereço, segundo o Team Cymru. Muitos não respondem, então a lista pode ter buracos.

**O caminho ao longo dos dias** vem das rotas que cada medição já guarda. Uma rede divide o tráfego entre vários equipamentos, então o app só diz que o caminho mudou quando menos de 40% deles são os mesmos e a mudança dura pelo menos dois dias medidos. A volta por fora do país é uma suspeita: aparece quando o melhor tempo até São Paulo passa de 90 ms. Nenhum ponto do Brasil fica a mais de uns 3.600 km de lá, o que dá 36 ms de ida e volta numa fibra em linha reta. Por satélite, o tempo é da distância.

**Com e sem VPN:** as medições feitas com uma VPN ligada não contam para a nota da operadora. Com três ou mais, o app as compara com as outras do mesmo cenário e do mesmo meio (cabo ou Wi-Fi).

## Vou jogar e vou entrar numa reunião

Enquanto durar, o app manda uma sonda por segundo a três lugares: o roteador, um servidor da região e um segundo ponto da internet. Não há teste de velocidade, e as campanhas também deixam o delas de fora nesse período.

O normal é a mediana da própria sessão. Um segundo ruim é o que ficou sem resposta ou passou do normal em 40 ms num jogo e em 120 ms numa reunião, porque a chamada tem uma reserva e o jogo não (ou em metade do normal, se for mais). Segundos ruins a até 3 segundos um do outro são a mesma travada. Um pacote perdido sozinho, com o resto da internet bem, não conta.

| O que se viu | Causa apontada |
|---|---|
| o roteador também demorou, com sinal de -75 dBm ou menos | Wi-Fi fraco |
| este computador passava de 15 Mbps | o próprio computador |
| o roteador também demorou | dentro de casa |
| o roteador bem, e os dois pontos da internet mal | da operadora para fora |
| só o servidor mal | o servidor |

São as causas mais prováveis, e não uma prova: o app não vê o jogo nem a chamada, só o caminho até lá. O servidor de jogos é um da rede da Steam em São Paulo, e o do seu jogo pode ser outro.

## Reclamar com o que foi medido

A aba **Reclamar** junta o que o mês mostra contra a operadora, o que ela poderia responder, cada contato que você anotou e um texto pronto para colar. O caminho segue o [site da Anatel](https://www.gov.br/anatel/pt-br/consumidor/quer-reclamar/reclamacao) (consulta em 31/12/2026): primeiro a operadora, com protocolo; depois a ouvidoria dela; depois a Anatel, que dá 10 dias corridos para a resposta.

Uma queda curta no mês não vira reclamação: são precisas 4, ou uma hora fora do ar.

## Diagnóstico guiado

O botão **Está lento agora?** faz uma medição rápida e procura onde está o problema, trecho por trecho: o computador, o roteador, a operadora, a internet e o DNS. As perguntas seguem esta ordem, e a primeira que responder "sim" dá o diagnóstico (versão 5, `src/ispbench/analysis/diagnosis.py`):

1. **Sem conexão:** nenhum servidor respondeu durante o teste.
2. **Outros programas usando a internet:** o tráfego do computador passou bastante do que o teste gerou. Os números ficam mais baixos do que a conexão consegue, e o diagnóstico pede para pausar downloads e repetir.
3. **Wi-Fi:** o computador está no Wi-Fi e a conexão até o roteador está ruim (perda de 1% ou mais, ou p95 de 20 ms ou mais), ou o sinal está muito fraco (−78 dBm ou menos). Com sinal de −70 dBm ou menos, o diagnóstico é firme; com sinal razoável, diz "provavelmente" e aponta interferência.
4. **Rede local:** pelo cabo, a conexão até o roteador está ruim.
5. **Cabo lento:** a porta baixou de velocidade durante a medição ou está abaixo da que [já teve ali](#porta-do-cabo); ou a placa de rede combinou 100 Mbps ou menos com o roteador, e o download chega a 85% desse teto, ou o plano é mais rápido que ele.
6. **Operadora:** a operadora soma 30 ms ou mais ao tempo até o roteador, ou a latência até a internet passa de 80 ms, ou a perda até a internet passa de 1%. Com os dois sinais juntos, o diagnóstico é firme; com um só, diz "provavelmente".
7. **Bufferbloat:** a latência sobe 60 ms ou mais com a rede ocupada (nota D ou pior).
8. **DNS:** o DNS da rede leva 100 ms ou mais para responder e é pelo menos 50 ms mais lento que um DNS público.
9. **Abaixo do plano:** latência e perda normais, mas o download ficou abaixo de 50% do plano.
10. **Teste de velocidade que falhou:** o resto está normal, mas o servidor do teste não respondeu ou recusou. O diagnóstico diz que falta parte da resposta, em vez de dizer que está tudo bem.
11. **DNS nos sites menos visitados:** está tudo bem, mas o DNS em uso demora ou não responde fora dos nomes famosos, pela regra do [Aviso do DNS](#aviso-do-dns). Fica por último porque só aparece em alguns sites.
12. **Nada encontrado:** "agora a conexão está boa", com a sugestão de medir em outros horários se a lentidão voltar.

Cada diagnóstico mostra os números que o justificam e diz o que fazer, na ordem em que vale tentar. Uma medição só vê aquele momento; para um problema que vai e volta, o caminho são várias medições ao longo da semana.

Quando a internet não responde nada, a primeira pergunta é se o roteador responde. Se sim, o problema está depois dele: no modem, na linha ou na operadora.

## Aviso do DNS

O DNS traduz o nome dos sites em endereços, e cada site novo espera por ele. Perguntar só por nomes famosos esconde o problema: todo DNS sabe esses de cor. A diferença aparece nos outros, que ele precisa sair para procurar.

- **O que é perguntado.** Dez sites reais, sorteados de uma lista de cerca de mil (`src/ispbench/data/less_visited.txt`): prefeituras, universidades, jornais e projetos de software livre. O app só pergunta o endereço, não abre nenhum deles. Quase sempre o DNS precisa procurar, a menos que outro cliente tenha acabado de perguntar, como na vida real. A lista é grande de propósito: com cem sites, uma campanha encheria a memória do DNS com eles, e a demora sumiria só da medição.
- **Comparação justa.** O DNS em uso e o da Cloudflare recebem os mesmos nomes, cada um começando num ponto da lista. Se um só repassa as perguntas ao outro, os dois têm a mesma parte das primeiras vezes.
- **Qual DNS.** O primeiro da lista do sistema, que só procura o seguinte quando esse falha. Os outros da mesma operadora dividem a memória com ele e pareceriam rápidos com as respostas que o primeiro acabou de buscar.
- **Quando vale trocar.** Quando o DNS em uso perde por 20 ms ou mais nos nomes famosos, por 50 ms ou mais nos menos visitados, ou deixa sem resposta em 2 segundos 25 pontos a mais das perguntas. Se ele ganha por essa mesma margem em algum dos três, o app não sugere a troca.
- **Onde aparece.** No resultado, com os números daquela medição. No Início, só quando se repete: a mediana das últimas 5 medições com o mesmo DNS, a partir de 3. Trocou o DNS, o aviso some. Medições com VPN não contam.

O aviso, o diagnóstico guiado e o comparador das Ferramentas usam a mesma regra (`src/ispbench/analysis/dns_advice.py`). O app não muda a rede do sistema: mostra os números e ensina a trocar.

O comparador inclui o Google e o Quad9 porque o melhor DNS depende da conexão: um servidor público longe da sua operadora pode ser pior que o dela.

Quando o DNS em uso não acha um dos destinos da medição, o app pergunta ao da Cloudflare e registra o que faltou, para um DNS ruim não deixar a medição incompleta.

## Indicadores no estilo da Anatel

A norma de qualidade de 2011 pedia que, das 10h às 22h, a velocidade instantânea chegasse a pelo menos 40% da contratada em 95% das medições, e que a média do mês chegasse a 80%. Quando o cenário tem a velocidade do plano, o app calcula esses dois números com as suas medições, mês a mês, a partir de 10 medições no mês.

**Não é uma medição oficial**: a oficial é feita por entidade credenciada pela Anatel. Serve como registro para conversar com a operadora ou abrir uma reclamação.

**As porcentagens são uma referência, e não a regra de hoje.** Elas vêm da [Resolução 574/2011](https://informacoes.anatel.gov.br/legislacao/resolucoes/2011/57-resolucao-574), que o site da Anatel marca como revogada pela [717/2019](https://informacoes.anatel.gov.br/legislacao/resolucoes/2019/1371-resolucao-717). A norma nova mede o cumprimento da velocidade de outro jeito, e não traz uma porcentagem no texto (consulta em 31/12/2026).

## Seus dados

- Tudo fica no seu computador, num banco SQLite na pasta de dados do app. Não há conta nem servidor do ISP Bench.
- O IP público nunca é gravado.
- O nome e o identificador da rede Wi-Fi (SSID e BSSID) e o endereço físico do roteador ficam numa tabela separada e nunca saem do computador: exportar um arquivo `.ispbench`, CSV ou JSON não os leva.
- Ao exportar, os primeiros saltos públicos da rota perdem o endereço, porque eles podem apontar a região onde você mora. Os tempos ficam.
- O computador é reconhecido por um código calculado do identificador do sistema, que não pode ser desfeito. Número de série, MAC da placa e nome na rede não são guardados.
- O que você apaga fica 30 dias na lixeira e depois some.
- Um arquivo `.ispbench` recebido de outra pessoa é conferido antes de entrar: um arquivo modificado ou que não seja do ISP Bench é recusado inteiro. Com o backup (`.ispbackup`) é igual.

## Medições da ferramenta antiga

As medições importadas da primeira versão do projeto (scripts em bash) são da versão 0 da metodologia. Elas guardavam a média do ping em vez da mediana, não mediam jitter nem latência sob carga e usavam o speedtest-cli. O app mostra esses números marcados como aproximados e avisa quando uma comparação mistura as duas versões.

## Formato dos dados

Cada medição exportada em JSON segue o esquema publicado em [`/schemas/run.v1.schema.json`](../schemas/run.v1.schema.json).
