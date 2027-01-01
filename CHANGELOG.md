# Novidades

Todas as mudanças relevantes, da mais nova para a mais antiga. O formato segue o [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/) e as versões seguem o [SemVer](https://semver.org/lang/pt-BR/).

## [Não lançado]

## [1.0.0] - 2027-01-01

O app mostra quando uma campanha está medindo, diz o que é normal na sua conexão, avisa quando há versão nova e responde mais rápido. E vários erros que fechavam a janela sozinha foram corrigidos.

> **Vem de uma versão até a 0.8?** Abra o app uma vez com a [0.9.1](https://github.com/Canela-san/isp-benchmark-suite/releases/tag/v0.9.1) antes de atualizar. Quem já usa a 0.9 não precisa fazer nada.

### Adicionado

- **Aviso de versão nova bem à vista,** no menu, em qualquer tela. Um clique mostra como atualizar: o comando do apt já pronto para copiar, ou a página para baixar. Quem instalou pelo apt também é avisado, sem o app perguntar nada na internet. Em **Configurações → Sobre** há um **Procurar agora**.
- **Abrir de novo depois de atualizar.** Se o app for atualizado com a janela aberta, ele avisa e reabre com a versão nova.
- **Saber quando há uma medição em andamento,** mesmo a de uma campanha, a do terminal ou a que ficou rodando depois de fechar a janela. O aviso aparece no Início, no menu, no cartão da campanha e no ícone perto do relógio, com a etapa e quanto falta.
- **Acompanhar ao vivo.** Clique em Acompanhar e veja os números, as etapas e o gráfico, como numa medição sua. Quando acaba, o resultado abre. Dá para começar a acompanhar no meio: o que já passou aparece junto.
- **A sua medição entra na fila.** Testar agora, Está lento agora?, Medir aqui (no Mapa) e as rodadas da Rede local não dão mais erro durante uma campanha: começam sozinhas quando ela termina. Com pressa, **Medir agora** interrompe a da campanha, que guarda o que já mediu e continua no próximo horário.
- **O seu normal.** Cada número do resultado mostra onde ele está entre os de sempre, na mesma conexão (e no mesmo cômodo, no Wi-Fi). "486 Mbps" passa a dizer se é um dia ruim ou o de costume.
- **Enquanto você esteve fora.** Ao voltar depois de umas horas, o Início resume o que as campanhas e o vigia viram: quantas medições, a velocidade, se está dentro do normal, e as quedas. Um clique em Entendi e ele sai.
- **Mandar um resultado a alguém.** Em Mais, numa medição: copiar como texto ou como imagem, ou salvar a imagem. Nem o nome da casa nem o cômodo vão junto.
- **Cada cenário com o seu pulso:** o download e a latência de costume, e uma linha com as últimas medições.
- **Ir e voltar sem o mouse.** Numa medição, as setas ← e → passam para a anterior e a próxima, respeitando o filtro do Histórico. Alt+← ou o botão lateral do mouse voltam para a tela de antes, e Ctrl+T testa de qualquer lugar.
- No terminal, `ispbench run` diz desde quando há outra medição e como esperar a vez (`--wait`).

### Mudado

- **O app ficou mais leve e mais rápido,** medido com 6 mil medições no banco:
  - abre em 0,85 s, em vez de 1,04 s, e o terminal responde na metade do tempo;
  - a primeira vez em cada tela não espera mais: o app prepara todas no tempo livre, sem atrapalhar quem está usando nem uma medição;
  - a busca do Histórico não trava mais a digitação (eram 220 ms por letra);
  - relatórios, exportações, importações e imagens são feitos à parte: a janela continua respondendo (gerar um relatório com mapas a segurava por 2 segundos);
  - no Linux, a janela não para mais por um décimo de segundo enquanto o mapa ou uma análise faz contas;
  - quando chega uma medição nova durante uma análise, o Início se refaz em 0,3 s, e não em mais de 1 s;
  - marcar todas as medições do Histórico responde na hora;
  - mover uma medição de cenário é imediato (levava 2 segundos), e o fim de cada medição, também as de campanha, não fica mais pesado com o tempo de uso. A procura do cabo lento relia todas as medições para cada uma.
- Links, números e botões alinhados com o texto em todas as telas, e as listas vazias dizem por onde começar.

### Removido

- **Os formatos de antes da 0.9.** Bancos, backups, cópias e arquivos `.ispbench` da 0.9 abrem como sempre. Os de versões até a 0.8 não são tocados, e o app diz como trazê-los pela 0.9.1.
- **`ispbench import-legacy` e "Importar da ferramenta antiga".** O que já foi importado continua no histórico.

### Corrigido

- **Letras cortadas ao meio ao criar uma campanha,** numa tela mais baixa do que a janela. Agora nenhuma janela do app espreme os campos: o que não cabe rola, e os botões ficam sempre à vista. Um teste abre todas elas numa tela pequena, nos dois idiomas, e confere cada palavra.
- **O app podia fechar sozinho** ao trocar de tema ou de idioma, ou ao sair, com alguma resposta ainda a caminho (a procura de versão nova, a leitura da rede).
- **O app podia fechar sozinho** também ao mudar o tamanho da janela logo depois de trocar de aba ou de medição.
- **A Análise parava com erro** quando uma das duas linhas não tinha nenhuma medição naquele filtro.
- **Janelinhas que piscavam** ao abrir uma medição, criar uma campanha ou um cenário e em algumas listas: eram pedaços da tela mostrados antes de ter lugar.
- Passar o mouse num gráfico que acabava de aparecer podia dar erro.
- No terminal, `ispbench analyze --out` não gravava desenhos sem uma tela aberta (por SSH, por exemplo) em áreas de trabalho como o COSMIC. E uma pasta proibida, um disco cheio ou um banco danificado agora dão uma frase, e não um erro técnico.
- **Apagar todos os dados não funcionava para quem tem uma planta desenhada.** O app dizia "Algo deu errado aqui" e não apagava nada.
- **Atualizar o app no meio de uma medição de campanha** fazia o agendamento terminar com erro no fim. A medição ficava guardada, mas o aviso não saía.
- Em Cenários, com a janela estreita, o segundo cartão passava da borda.
- Nomes cortados com reticências nos gráficos de Estabilidade e de usos: agora ocupam duas linhas quando precisam.
- Na tela Medindo, por Wi-Fi, a lista de etapas passava da largura da janela e cortava o lado direito.
- Apagar um cenário ou restaurar um backup agora também espera a medição de uma campanha.
- O título de uma campanha com colchetes ou dois-pontos saía incompleto no terminal.

## [0.9.1] - 2026-12-31

O cabo sai do mapa do Wi-Fi.

### Corrigido

- **Medições por cabo fora de tudo que é do Wi-Fi.** Uma medição por cabo com o cômodo anotado aparecia no mapa da casa e pintava o quarto onde o cabo está. Agora ela fica fora do mapa, do mapa no relatório e de toda comparação entre cômodos: no Início, na Análise, no relatório e em `ispbench room list`. O cômodo continua anotado nela, no Histórico.
- **O mapa só mede pelo Wi-Fi.** Com o cabo ligado junto, a medição vai pelo Wi-Fi. Só com o cabo, o app pede para conectar ao Wi-Fi, e libera o botão sozinho quando você conecta.
- A Análise não avisa mais que duas operadoras medidas por cabo estavam em cômodos diferentes: para o cabo, isso não muda nada.

## [0.9.0] - 2026-12-31

Escolher a operadora com números, simular o Wi-Fi da casa e saber por que o jogo travou. E tudo fluido, mesmo com milhares de medições.

### Adicionado

- **Simular o Wi-Fi.** Uma aba nova no Mapa mostra como o sinal se espalha pela casa, a partir da planta, mesmo antes de medir. Arraste o roteador, ponha um repetidor e veja o sinal, a velocidade esperada e qual aparelho atende cada cômodo, em 2,4, 5 e 6 GHz. Cada lugar medido deixa a conta mais parecida com a sua casa, e a tela diz quanto ela erra ([como é feita](https://github.com/Canela-san/isp-benchmark-suite/blob/main/docs/metodologia.md#simulação-do-wi-fi)).
- **O melhor lugar para o roteador, com margem.** O app aprende com as medições quanto cada parede e cada canto seguram o sinal, mesmo o que não dá para desenhar, como ferragem e armários de metal. Com isso marca no mapa onde o aparelho rende mais, a área em que ele serve quase tão bem e de quanto a quanto pode ser o ganho. A camada **O que segura o sinal** mostra o que foi descoberto ([como é feito](https://github.com/Canela-san/isp-benchmark-suite/blob/main/docs/metodologia.md#o-que-a-planta-não-mostra)).
- **Mudar o roteador de lugar de verdade.** O app pergunta se ele mudou mesmo ou só no desenho. As medições antigas continuam valendo para o lugar antigo, e o mapa passa a usar só as novas.
- **Operadoras, uma tela para escolher.** Cinco notas de 0 a 10 para cada uma (Entrega, Constância, Resposta, Quedas, Chamadas e jogos), com a faixa de até onde cada nota ainda pode mudar. Diga o que importa para você e sai uma nota só ([como é feito](https://github.com/Canela-san/isp-benchmark-suite/blob/main/docs/metodologia.md#placar-da-operadora)).
- **Comparação guiada.** O app confere se a comparação é justa e diz o próximo passo, aqui e no Início. Para medir a outra operadora, ele cria um arquivo com o mesmo cenário e os mesmos horários, para levar à outra casa.
- **Preço:** quanto custa cada Mbps que chega no horário de pico, em quantos meses a troca se paga e quanto se economiza no primeiro ano. Fica só no computador.
- **O plano serve?** Diga o que a casa usa ao mesmo tempo e veja se dá conta, e se um plano menor já bastaria.
- **O que mudou:** desde quando a internet melhorou ou piorou, o resumo de cada mês para copiar, e um aviso no Início quando o dia sai do normal.
- **Reclamar:** um diário dos contatos com a operadora, com protocolo e prazo, o caminho até a Anatel, e o texto e o relatório prontos.
- **Vou jogar e Vou entrar numa reunião:** dois botões no Início. O app acompanha a conexão segundo a segundo, sem pesar, e explica cada travada: foi o Wi-Fi, o computador, a operadora ou o servidor. As sessões ficam guardadas, e as campanhas não testam a velocidade nessa hora.
- **Caminho,** em Operadoras: se o DNS inventa endereços ou é desviado, se o IPv6 funciona, se há portas fechadas, por quais empresas os dados passam, quando o caminho mudou, e quanto a VPN custa. No terminal, `ispbench tool network` e `ispbench tool follow`.
- **Backup completo.** Um botão em Configurações guarda tudo num arquivo só: medições, a planta com a imagem, painéis, filtros, contatos, preços e configurações. Ele é pequeno (6 mil medições em menos de 3 MB) e conferido antes de ficar pronto. Na volta, escolha entre juntar com o que há, trocar tudo ou trazer só a planta, e desfaça com Ctrl+Z. No terminal, `ispbench backup save` e `ispbench backup load`.
- **A cópia da semana também em outro lugar,** como um pendrive ou uma pasta da nuvem.
- **Avisos no celular.** Quedas, cabo lento e campanhas também podem chegar pelo ntfy, um app gratuito que não pede conta. Vem desligado. O app sorteia um tópico difícil de adivinhar, e dá para usar um servidor seu.
- **Do seu jeito:** cinco tamanhos para tudo na tela, tema preto para telas OLED, alto contraste claro e escuro, menu que se recolhe (Ctrl+B), e a escolha do que aparece no Início. A janela abre do tamanho em que foi fechada, e cabe em telas menores.
- **Ícone perto do relógio,** se você quiser: fechar a janela deixa o app ali, com atalhos para testar, jogar e pausar as campanhas.
- **Busca nas Configurações,** com um índice das partes. O Ctrl+K também leva a cada uma.
- **Medições a rever.** O Histórico aponta as que podem ter sofrido com algo além da internet (VPN, outros programas, computador no limite, rede que mudou no meio), diz por quê, e você decide.
- **O que há de novo** aparece no Início ao abrir uma versão nova. Fora do apt e da Store, o app pergunta uma vez se deve avisar quando sair outra.
- **Relatório e terminal em inglês,** com a ajuda dos comandos, quando o app está em inglês. A reclamação para a operadora continua em português.
- **Arraste um arquivo `.ispbench` ou `.ispbackup` para a janela** para abrir.
- **Ajuda dentro do app.** A tecla F1, ou o ponto de interrogação no pé do menu, responde às dúvidas da tela aberta e mostra os atalhos. As perguntas também aparecem no Ctrl+K.
- **Leitor de tela:** o app avisa em voz quando uma medição termina e quando um aviso aparece, e todos os controles têm nome.
- **Tab completa os comandos no terminal,** no bash, no zsh e no fish. O pacote .deb já traz; para os outros casos há `ispbench completion`.
- **Mobiliar a casa:** de 15 móveis para mais de 70, separados por cômodo, com 13 cores para escolher. Há pisos (madeira, taco, porcelanato, azulejo, grama…), mureta, guarda-corpo, divisa sem parede, portão de garagem e porta de vidro. "Sem cores, só as linhas", em Mostrar, volta ao desenho simples.
- **A casa em 3D.** Um botão no Mapa ergue a planta como uma maquete, com os móveis e as cores do sinal no chão. Gire com o mouse, aproxime com a roda e salve a imagem.
- **Marcar o lugar com precisão:** ao clicar no mapa, aparece a distância até as paredes, como numa trena. As setas acertam o ponto, e Shift anda de 5 em 5 cm.

### Mudado

- **O app ficou fluido com milhares de medições.** Com 6 mil no banco e 2 mil na planta, abrir o Mapa ou o Histórico prendia a janela por 7 a 8 segundos, e agora leva uma fração de segundo. Arrastar móveis e paredes, dar zoom e sair da edição também ([como](https://github.com/Canela-san/isp-benchmark-suite/blob/main/docs/adr/0022-tela-primeiro.md)).
- **A janela abre em cerca de 60% do tempo de antes.** Cada tela é montada só quando você entra nela.
- **O mapa erra menos.** Cada lugar ouve só os 8 pontos mais próximos, e o roteador e as paredes entram na conta quando os próprios pontos mostram que ajudam. O painel diz quanto a cor erra entre um ponto e outro.
- **"Mover o roteador" virou a aba Simular,** e não pede mais 8 lugares medidos.
- **As metas de 40% e 80% aparecem como referência, e não como regra atual.** Elas são da Resolução 574/2011, que a Anatel marca como revogada. O relatório e a metodologia agora dizem isso.
- **As cópias automáticas ocupam cerca de um décimo do espaço.** As antigas também são comprimidas, depois de conferidas. E a planta desenhada ganha cópia mesmo antes da primeira medição.
- **Configurações abre com Ctrl+vírgula,** e os números de Ctrl+1 a Ctrl+0 seguem a ordem do menu.
- **"Apagar todos os meus dados" pergunta sobre a planta.** Antes, o desenho da casa saía junto sem aviso. Agora a tela diz tudo o que vai sair, e a planta fica, a menos que você desmarque. O Mapa a oferece ao próximo cenário.
- **Apagar uma planta pode ser desfeito** com Ctrl+Z até fechar o app, com a imagem de fundo e os pontos medidos.

### Corrigido

- **O app abre mesmo com os dados danificados.** Depois de uma queda de energia, ele confere o arquivo e oferece recuperar o que der, voltar à última cópia ou começar do zero. O arquivo original nunca é apagado. Antes, o app simplesmente não abria, sem dizer nada. O mesmo vale para dados de uma versão mais nova, disco cheio ou pasta sem permissão.
- **Um erro dentro do app não passa mais em silêncio:** ele vai para um arquivo de registro, aparece um aviso curto com "Copiar os detalhes", e o resto continua funcionando. O nome da sua pasta pessoal não vai junto.
- Se gravar no banco falhasse no último instante, como com o disco cheio, toda gravação seguinte falhava também até reabrir o app.
- Ao trocar de assunto numa tela, o app podia continuar arrumando cartões que já tinham saído e registrar um erro interno.
- As opções desligadas de uma janela pareciam ligadas.

### Removido

- **A ferramenta antiga em Bash** saiu do repositório. Ela continua na tag [`legacy-bash`](https://github.com/Canela-san/isp-benchmark-suite/tree/legacy-bash), e o app ainda importa os arquivos dela.

## [0.8.0] - 2026-12-30

A planta da casa virou um editor de planta baixa, com medidas ao milímetro, e o mapa passou a dizer o que fazer.

### Adicionado

- **Medidas exatas na planta.** Uma parede de qualquer tamanho, como 3,543 m: digite enquanto desenha ou troque o número depois. Aceita `3,543`, `3.543`, `354,3 cm`, `3m54` e contas como `2,10+1,443`. O resto da casa acompanha, e os cômodos continuam fechados.
- **Zoom e movimento.** A roda do mouse aproxima no cursor, dois dedos no touchpad movem, `0` mostra tudo. Réguas em metros e grade que muda com o zoom.
- **Editar de verdade:** selecionar, arrastar, esticar, girar, espelhar, copiar, dividir, alinhar e distribuir, com um painel de propriedades e desfazer por ação inteira.
- **Mais peças:** portas simples, duplas, de correr e sanfonadas, janelas, vão sem porta, trena, cotas, anotações, móveis, repetidor, tomada de rede e computador fixo. A área de cada cômodo é calculada sozinha.
- **Mostrar:** três níveis (Limpo, Essencial e Tudo) e uma lista para ligar e desligar cada coisa na tela. A tecla `L` esconde os textos. Nenhum texto cobre outro, e a tela diz quantos ficaram de fora.
- **Planta do imóvel ao fundo:** abra, cole ou arraste uma imagem, acerte a escala com uma medida conhecida e desenhe por cima. Uma foto torta se endireita pelos quatro cantos. A imagem fica só no computador.
- **Andares,** com a laje no meio, e **material das paredes,** que muda o quanto cada uma separa um lugar do outro no mapa. Cada casa confere com os próprios pontos se o material ajuda ([como](https://github.com/Canela-san/isp-benchmark-suite/blob/main/docs/metodologia.md#material-das-paredes)).
- **Onde dá para…** chamadas de vídeo, 4K, jogos e trabalho: a casa em três áreas, em vez de um degradê. O mapa mostra também estabilidade, microcortes e a velocidade contra outro computador da casa.
- **O que o mapa diz em palavras:** o pior lugar e quantas paredes há no caminho, quanto da casa já foi medido e onde medir a seguir.
- **Medir a casa toda:** o app diz a ordem dos lugares, cômodo por cômodo, e você só leva o computador.
- **Antes e depois no mapa,** e uma conexão contra a outra: lado a lado, com um divisor que se arrasta, ou só a diferença.
- **Mover o roteador:** arraste-o pelo mapa e veja uma estimativa do sinal, ou peça o melhor lugar. Só aparece quando os pontos medidos da sua casa confirmam a conta, e diz quanto ela erra ([como é feita](https://github.com/Canela-san/isp-benchmark-suite/blob/main/docs/metodologia.md#simulação-do-wi-fi)).
- **Canais e aparelhos:** quais canais do Wi-Fi estão cheios em volta, se vale trocar o seu e como. Com repetidor ou mesh, quanto a conexão para em cada troca de aparelho e se o computador ficou preso no mais distante. Na linha de comando: `ispbench tool channels` e `ispbench tool mesh`.
- **Levar a planta para fora:** imagem PNG, com ou sem fundo, SVG e PDF em escala (1:50, 1:75, 1:100…). O mapa entra no relatório e na aba Cômodos da Análise.
- **Os dados de exemplo ganharam uma casa desenhada,** para ver o mapa pronto antes de medir a sua.
- **As paredes numa tabela,** para editar sem mouse.
- Em Configurações, o que a roda do mouse faz e se uma letra troca de ferramenta. **F11** deixa a tela inteira para o desenho.

### Mudado

- O mapa abre na conexão por Wi-Fi mais recente, e só aponta um pior lugar quando a diferença importa.
- As plantas antigas são convertidas ao abrir, com o mesmo desenho e os mesmos números.
- O banco passa para a versão 7, com cópia de segurança antes. Os arquivos `.ispbench` das versões anteriores continuam sendo lidos; os novos precisam desta versão.

### Corrigido

- As cores de um cômodo medido apareciam numa faixa fina do cômodo ao lado, atravessando a parede.
- As letras e os números sobre o mapa da casa tinham pequenos furos.
- Em `ispbench analyze --filter`, um nome com mais de uma palavra não era aceito, como em "período do dia=noite".
- Fechar o app logo depois de abrir podia registrar um erro interno.

## [0.7.0] - 2026-12-30

Uma tela de análise para comparar operadoras, cabo, Wi-Fi e cômodos sem misturar as coisas, um vigia que anota cada queda e uma comparação que só conclui quando há dados para isso. Reúne o que estava previsto para a 0.6.0 e a 0.7.0.

### Adicionado

- **Tela Análise,** no lugar de Comparar, com uma aba para cada pergunta: **Uma conexão**, **Operadoras**, **Cabo e Wi-Fi** e **Cômodos**. Todas começam por latência, download e upload ao longo do dia, com uma linha ou até seis no mesmo gráfico, e no topo já dizem quem tem a menor latência, o maior download, o maior upload e a conexão mais estável ([detalhes](https://github.com/Canela-san/isp-benchmark-suite/blob/main/docs/metodologia.md#análise)).
- **Estabilidade,** uma nota de 0 a 100 com o nome do que pesou: perda, jitter, picos de latência, microcortes, constância do download e porta do cabo. Aparece na Análise, no resultado e no Histórico ([como é feita](https://github.com/Canela-san/isp-benchmark-suite/blob/main/docs/metodologia.md#estabilidade)).
- **O cabo que cai de gigabit para 100 Mbps.** O app marca as medições feitas assim, inclusive as antigas; o vigia vê a queda na hora e avisa; e a tela Quedas mostra cada vez, quanto durou e o que fazer. Na Análise, um clique tira essas medições da comparação ([detalhes](https://github.com/Canela-san/isp-benchmark-suite/blob/main/docs/metodologia.md#porta-do-cabo)).
- **Dezesseis tipos de gráfico,** entre eles semana em calor, curva de entrega, distribuição, dispersão, trechos da conexão, calendário e linha de quedas. Passar o mouse em um mostra o mesmo momento nos outros; arrastar aproxima ou filtra; e um clique num ponto abre a medição.
- **Filtros por qualquer coisa:** meio, operadora, cômodo, banda, canal, sinal, horário, feriado, roteador, computador, DNS, VPN e o valor de cada número. Cada opção diz quantas medições tem. Dá para guardar com nome e usar também no Histórico.
- **Igualar condições:** deixa em cada linha só as mesmas horas, os mesmos dias da semana e o mesmo meio, e diz o que ficou de fora.
- **Explicar esta diferença:** o que mudou junto com o resultado, como roteador, canal ou horário.
- **Painéis seus:** mude os gráficos, as cores, os nomes e a ordem, guarde, duplique e abra em outro computador.
- **Levar para fora:** PDF, imagem PNG ou SVG, página da web, planilha, cartão para compartilhar e um relatório com vários painéis. Na linha de comando: `ispbench analyze`.
- **Etiquetas e favoritos** nas medições, no resultado e no Histórico, para achar e filtrar depois.
- **Colunas à escolha no Histórico,** com três conjuntos prontos. Arraste um título para mudar a ordem.
- **Desfazer com Ctrl+Z** em qualquer tela: apagar, mover, desconsiderar, etiquetar, trocar o cômodo.
- **Ctrl+K** vai a qualquer lugar: telas, ações, cenários, cômodos, gráficos e medições.
- **O gráfico do Início** mostra 7, 30, 90 dias ou 1 ano, de download, upload, latência ou estabilidade.
- **Dados de exemplo:** veja o app com duas operadoras inventadas, à parte das suas medições, e volte com um clique.
- **Campanhas de hora em hora e a cada 30 minutos,** de madrugada também. O campo de horários aceita "a cada hora" e "a cada 30 min". Na linha de comando: `--template hourly`, `--template half-hour` e `--at "a cada 30 min"`.
- **Limite do M-Lab respeitado:** as campanhas fazem com ele no máximo 4 testes de velocidade por dia, como ele pede para programas automáticos. As outras medições seguem com latência, perda e DNS. Quando ele recusa um teste por excesso, o app diz o motivo.
- A comparação avisa quando um lado foi medido com o M-Lab e o outro com a Cloudflare.
- **Tudo, Só cabo ou Só Wi-Fi:** com os dois no mesmo cenário, o Início, o Histórico e a comparação mostram só o que foi medido pelo meio escolhido, e o app lembra a escolha. A comparação avisa quando um lado é de cabo e o outro de Wi-Fi. Na linha de comando: `--connection cabo` e `--connection wifi`.
- O Histórico ganhou a coluna Conexão.
- **Quem era o limite:** o resultado diz quando a velocidade parou na porta de rede do computador ou no Wi-Fi, e não na operadora, e quanto do plano contratado chegou.
- **Vigia de quedas,** na tela Quedas. Uma sonda por segundo, mesmo com o app fechado, vê toda queda de 5 segundos ou mais, quanto durou e se foi da operadora ou do Wi-Fi e do roteador daqui. A tela mostra quanto do tempo a operadora esteve no ar e as quedas de cada dia. O app pode avisar a cada queda ou uma vez por dia, e fica quieto à noite. É opcional: usa cerca de 20 MB de internet por dia e 0,1% de um núcleo do processador, e só olha a rede do cenário. Na linha de comando: `ispbench watch`.
- **Microcortes:** 25 pacotes por segundo durante 20 segundos (10 no teste rápido), ao mesmo tempo para o roteador e para dois servidores da internet, mostram os cortes de um décimo de segundo ou mais que travam chamadas e jogos, e de que lado eles foram. Só conta o corte que aparece nos dois servidores.
- **Serviços:** quanto YouTube, Netflix, WhatsApp, Instagram, Twitch e Steam demoram para atender, e quais atendem de longe. A lista é sua: dá para trocar ou desligar em Configurações.
- **Wi-Fi e cabo por dentro:** ruído, canal ocupado por outros, reenvios e a velocidade que o rádio combinou durante o teste. No cabo, um aviso quando a porta baixa de velocidade no meio da medição. O que a placa não informa fica vazio, nunca zero.
- **Eventos:** anote "Troquei o roteador" numa data e ela marca os gráficos. Em Análise, **Antes e depois** diz se a internet melhorou. Quando o app nota que o roteador, a placa ou o Wi-Fi mudou, um clique no resultado anota a mudança com a data certa. Na linha de comando: `ispbench event`.
- O relatório e o arquivo `.ispbench` levam também as quedas que o vigia viu, os serviços, os microcortes e os eventos.
- **Editar uma campanha** sem recriar: horários, duração, título, cômodo e testes de velocidade. O que ela já mediu continua dela, e uma campanha terminada volta a andar se ganhar mais dias. Na linha de comando: `ispbench campaign edit`.
- **Pausar todas as campanhas** por 1 hora, por 3 horas, até amanhã ou até você voltar. Elas retomam sozinhas. Na linha de comando: `ispbench campaign pause` e `resume`, sem dizer qual.
- **As campanhas não atrapalham.** O teste de velocidade espera quando este computador está baixando algo ou numa chamada, e não acontece na internet do celular. Em Configurações dá para escolher um horário sem testes, um limite de internet por mês e o que fazer na bateria. Quando uma regra segura o teste, a latência, a perda e o DNS são medidos do mesmo jeito, e o resultado diz o motivo. Na linha de comando: `ispbench campaign rules`.
- **Quanto os testes gastaram** de internet no mês, na tela Campanhas.
- **Cópia de segurança sozinha, uma por semana,** com as quatro últimas guardadas. Em Configurações, "Voltar a uma cópia…" mostra o que cada uma tem e copia o que há agora antes de trocar. Na linha de comando: `ispbench backup`.
- **O computador não dorme no meio de uma medição.** Fechar a tampa continua funcionando como sempre.

### Mudado

- Com várias métricas comparadas ao mesmo tempo, a margem de erro é corrigida para o conjunto. Uma diferença que só aparecia por sorte deixa de aparecer.
- Salvar, exportar e importar não abrem mais uma janela só para dizer que deu certo: um aviso curto aparece embaixo e some sozinho.
- As telas trocam com uma transição curta, que respeita a opção de menos movimento do sistema.
- **A comparação conta dias, e não medições.** Medições do mesmo dia se parecem, e com 48 por dia a margem de erro saía estreita demais: duas operadoras iguais podiam aparecer como diferentes. Agora cada dia pesa igual, são precisos pelo menos 5 dias de cada lado para concluir e, quando ainda não dá, o app estima quantos dias faltam. Em simulações com operadoras idênticas, o erro ficou em no máximo 7%.
- Em `ispbench compare --json`, `median_a` e `median_b` viraram `value_a` e `value_b` (a média das medianas de cada dia), com `days_a`, `days_b` e `days_needed` ao lado.
- **Tudo abre mais rápido:** os números de cada medição são calculados uma vez e guardados prontos. Um ano de medições a cada 30 minutos abre em 1 segundo; antes levava 14. As sondas de cada medição ficam compactadas e ocupam cerca de um décimo do espaço. As medições antigas são arrumadas em segundo plano na primeira vez que o app abre.
- O banco passa para a versão 6, com cópia de segurança antes. Os arquivos `.ispbench` das versões anteriores continuam sendo lidos; os novos precisam desta versão.
- O título sugerido para uma campanha diz a frequência, como "Claro · Casa · a cada hora".
- O tempo em que uma campanha ficou pausada aparece como pausa, e não como computador desligado.
- "Ping" e "latência" eram dois nomes para a mesma coisa. Agora é sempre latência.
- "Apagar" saiu da frente do resultado, no Início, e foi para o menu de três pontos.
- A janela de nova campanha explica melhor o que acontece com o computador desligado: ele mede uma vez quando volta e segue nos próximos horários.

### Corrigido

- Em algumas larguras de janela, uma coluna do Histórico aparecia e sumia a cada atualização.
- Excluir, pausar ou mudar uma campanha enquanto ela media interrompia a medição, e o que já tinha sido medido se perdia. Agora a medição vai até o fim e fica no cenário.
- A tela Mapa registrava um erro interno ao mudar de tamanho depois de mostrar o convite para desenhar a planta.
- Ao criar uma campanha, "Usa cerca de 3 GB por dia" parecia espaço em disco. Agora o app diz que é tráfego de internet e que nada disso fica no computador.
- A estimativa de tráfego contava 15 segundos por teste também no M-Lab, que para em 10, e dava um número alto demais.

## [0.5.0] - 2026-12-27

Um cenário por casa, com o cômodo em cada medição, e um mapa que mostra onde o Wi-Fi é bom.

### Adicionado

- **Mapa da casa.** Rabisque a planta no app (cômodos, paredes, portas e o roteador), leve o computador a um lugar, clique nele e meça em cerca de 20 segundos. O mapa se pinta sozinho, por sinal, download, upload ou ping até o roteador, e leva em conta as paredes e as portas. Dá para ver em tabela e salvar como imagem ([detalhes](https://github.com/Canela-san/isp-benchmark-suite/blob/main/docs/metodologia.md#mapa-da-casa)).
- **O cômodo de cada medição.** Diga onde o computador está antes de medir, sem criar outro cenário. O Início mostra os cômodos lado a lado, do mais rápido ao mais lento, e o Histórico filtra por eles ([detalhes](https://github.com/Canela-san/isp-benchmark-suite/blob/main/docs/metodologia.md#cômodos)).
- **Dizer o cômodo depois:** no Histórico, marque as medições e clique em "Cômodo…". No resultado, mude o campo "Onde".
- **Comparar cômodos** na tela Comparar, que avisa quando dois lados de outra comparação foram medidos em cômodos diferentes. O relatório ganhou uma tabela por cômodo.
- Na linha de comando: `ispbench run --room`, `ispbench room list`, `ispbench room set`, `--room` em `history`, `compare`, `verdict` e `campaign add`, e o perfil `sweep`.

### Mudado

- O título sugerido para um cenário é a operadora e o lugar, como "Claro · Casa".
- O banco passa para a versão 4, com cópia de segurança antes. Os arquivos `.ispbench` das versões anteriores continuam sendo lidos; os novos precisam desta versão.

## [0.4.0] - 2026-12-27

Cabo e cada Wi-Fi cabem no mesmo cenário, medidos um depois do outro. Medições ruins saem com um clique, e cada medição guarda o computador, a placa e a rede em que foi feita.

### Adicionado

- **Várias conexões num cenário só.** O app descobre se é cabo, Wi-Fi 5, 6 ou 7 e guarda cada uma com os seus próprios números, sem misturar as médias. O Início mostra todas lado a lado, e a comparação e o relatório tratam cada uma como um lado ([detalhes](https://github.com/Canela-san/isp-benchmark-suite/blob/main/docs/metodologia.md#cabo-e-wi-fi-no-mesmo-cenário)).
- **Cabo e Wi-Fi na mesma coleta:** com os dois ligados, o app mede por um, depois pelo outro, e mostra quanto se perde. Também dá para escolher um só, e as campanhas podem medir por todos. Na linha de comando: `ispbench run --via all`, `--via cabo`, `--via wifi` e `ispbench campaign add --every-link`.
- **Menos para configurar:** o app preenche sozinho a operadora e o roteador, no assistente e em "Preencher sozinho" no cenário.
- `ispbench compare CENÁRIO` compara as conexões de um cenário, e `ispbench verdict` diz para que cada uma serve.
- **Apagar medições** direto no Histórico, no resultado e no Início. Não pergunta nada: dá para desfazer na hora, e o que foi apagado fica 30 dias na lixeira. Na linha de comando: `ispbench delete` e `ispbench trash`.
- **Desconsiderar** uma medição: ela continua no histórico, mas sai das médias, dos veredictos, das comparações e do relatório. Na linha de comando: `ispbench ignore`.
- **Mover** medições para outro cenário, já existente ou criado na hora. Na linha de comando: `ispbench move`.
- **Em que condições foi medido:** cada medição guarda o modelo do computador, o processador, a energia e o uso do processador; o modelo, o driver e o firmware da placa de rede; o roteador, a largura do canal, as antenas em uso, as redes Wi-Fi em volta e quem responde o DNS. O resultado mostra tudo e o que mudou desde a medição anterior ([detalhes](https://github.com/Canela-san/isp-benchmark-suite/blob/main/docs/metodologia.md#em-que-condições-foi-medido)).
- **Filtros por computador, placa de rede, conexão, rede e situação** no Histórico, com busca. A tela Comparar também compara dois computadores, duas placas ou duas redes.
- **Aviso de conexão mudada:** quando o roteador, o computador ou o Wi-Fi mudam no meio de um cenário, o Início mostra o quê e oferece separar as medições novas em outro cenário.
- Observação "o processador ficou no limite", quando o número pode ser do computador, e não da internet.
- Um nome para este computador, em Configurações ou com `ispbench computer --name`.

### Corrigido

- Com a janela estreita, ou com letras mais largas, o Início, o Histórico, o resultado e as Configurações ficavam cortados à direita.
- Em terminais de 80 colunas, `ispbench history` cortava os números e o ID. Agora mostra menos colunas, inteiras.

### Mudado

- Cenários novos aceitam todas as conexões. Os que já existem continuam como estavam: para mudar um, edite o cenário e escolha "Todas", ou clique em "Aceitar todas as conexões" no Início, que aparece quando há outra ligada.
- Um cenário só de Wi-Fi é medido pelo Wi-Fi mesmo com o cabo ligado. Antes, a medição ia pelo cabo e ficava marcada.
- No Wi-Fi, a medição leva alguns segundos a mais, para contar as redes em volta.
- O banco passa para a versão 3, com cópia de segurança antes. Os arquivos `.ispbench` das versões anteriores continuam sendo lidos; os novos precisam desta versão.

## [0.3.0] - 2026-12-26

O computador passa a medir sozinho, o Wi-Fi passa a ser medido sem a operadora no meio, e o app avisa quando o DNS atrasa os sites.

### Adicionado

- **Campanhas:** medições automáticas em horários marcados, por uma semana, um mês ou só no horário de pico, mesmo com o app fechado. Um mapa mostra o que foi medido, perdido e pulado, e cada ponto abre a sua medição. O app estima o consumo de dados antes, mede ao voltar o que perdeu com o computador desligado, pula quando você está em outra rede e avisa na área de trabalho em quedas, falhas e no fim. Na linha de comando: `ispbench campaign`.
- **Rede local:** outro computador da casa, ligado por cabo, vira o parceiro, e este mede contra ele. Compara dois cenários (Wi-Fi 5 e Wi-Fi 6E, Wi-Fi e cabo) em rodadas alternadas e confere sozinho em qual rede você está. Funciona com um código de 6 números e só dentro da sua rede. Na linha de comando: `ispbench serve` e `ispbench run --profile lan`.
- **Aviso de DNS lento:** cada medição pergunta também por sites menos visitados, onde a demora aparece. Se o DNS em uso perde por muito, ou deixa perguntas sem resposta, o resultado mostra, e o Início avisa quando se repete. Um botão compara com o Cloudflare, o Google e o Quad9 e mostra como trocar, no roteador ou no computador ([como funciona](https://github.com/Canela-san/isp-benchmark-suite/blob/main/docs/metodologia.md#aviso-do-dns)).
- **Ferramentas:** qual DNS é mais rápido na sua conexão (e se ele inventa resposta para site que não existe), se um site está no ar, o caminho até um servidor, o ping ao vivo e uma calculadora de tempo de download. Na linha de comando: `ispbench tool`.
- Diagnóstico novo: "O roteador responde, mas a internet não", quando o problema está no modem, na linha ou na operadora.
- Política de privacidade no site e página de manual (`man ispbench`).

### Corrigido

- Uma medição inteira sem internet contava zero quedas no histórico e no relatório.
- Com meses de medições o app ficaria lento: com 300 delas, abrir caiu de 2,8 s para 0,3 s, e Comparar de 2,5 s para 0,13 s.
- Desligar o computador no meio de uma medição não perde mais o que já foi medido (Linux).
- Um DNS que falhava em um dos destinos deixava a medição incompleta. O app agora pergunta a um DNS público e registra o que faltou.
- Os campos de número usam vírgula em português.
- `ispbench scenario` aceita o final do ID, como os outros comandos.

### Mudado

- O diagnóstico guiado (versão 4) encontra também o DNS que só é lento fora dos sites famosos.
- O banco passa para a versão 2, com cópia de segurança antes. Os arquivos `.ispbench` das versões anteriores continuam sendo lidos; os novos precisam desta versão.

## [0.2.1] - 2026-12-21

Correções de leitura no tema claro, de resultados errados nas medições e do uso do dia a dia.

### Corrigido

- Listas ilegíveis no tema claro: os itens do seletor de cenário e da duração do teste apareciam em branco sobre branco. Um teste agora mede o contraste de todos os textos e listas na tela, nos dois temas.
- "Igual ao sistema" não reconhecia o tema escuro em desktops que o Qt não conhece, como o COSMIC. O app também passa a acompanhar a troca de tema do sistema enquanto está aberto e usa a janela de arquivos do próprio sistema.
- Uma medição com o teste de velocidade que falhou dizia "Sua conexão está boa para tudo" e dava nota A de bufferbloat. Agora o app diz o que faltou, por quê, e o que fazer.
- NDT7 do M-Lab no perfil Padrão: a autorização vencia antes do teste, que falhava com HTTP 401. E a velocidade saía em degraus, com a mediana longe do valor real nas conexões mais lentas.
- A média da velocidade somava bytes recebidos depois do fim do teste.
- Ping e rota no Ubuntu, Pop!_OS e Mint: o sistema não deixa programas comuns enviarem ping, e o `.deb` agora libera isso (só o *echo*; veja o [ADR 0010](https://github.com/Canela-san/isp-benchmark-suite/blob/main/docs/adr/0010-icmp-proprio.md)).
- Rolar a página com o mouse sobre uma lista ou um campo de velocidade trocava o valor, até do idioma.
- O campo de velocidade do plano não aceitava digitação depois de um clique.
- "Testar de novo" mede o cenário da medição aberta, e não o que estiver ativo.
- Quando uma medição termina, o app não tira mais você da tela em que está: avisa na barra lateral. A nota que você estava escrevendo não se perde.
- Trocar o tema ou o idioma durante uma medição passa a valer quando ela termina, como o aviso prometia.
- "Gerar relatório" com um cenário arquivado selecionado não fazia nada.
- Medições feitas pela linha de comando aparecem no app aberto sem precisar reabrir.
- Abrir a pasta dos dados e o relatório passa a usar as bibliotecas do sistema, e não as do pacote.
- Menus de copiar e colar em português.
- Visual: setas nas listas, campos numéricos sem rabiscos, selos arredondados, colunas alinhadas, datas e tempos legíveis nos gráficos, avisos e confirmações no estilo do app.

### Mudado

- Testes em paralelo: a suíte caiu de 110 s para cerca de 30 s. Os pacotes só são montados quando o empacotamento muda ou numa release.

## [0.2.0] - 2026-12-20

A medição de verdade, a análise e o aplicativo completo: o ISP Bench mede a internet, compara cenários, diz onde está o problema e gera relatórios, pela janela ou pela linha de comando.

### Adicionado

- O aplicativo de verdade: assistente de primeiro uso, telas Início, Medindo, Resultado, Cenários, Histórico, Comparar e Configurações. A janela mede chamando a linha de comando num processo separado, pode ser fechada no meio de uma medição e cancela sem perder o que já foi medido.
- Diagnóstico guiado: o botão **Está lento agora?** mede por cerca de um minuto e diz se o problema é o Wi-Fi, a rede local, o cabo, a operadora, o bufferbloat, o DNS, outro programa usando a internet ou a velocidade abaixo do plano, com o que fazer em cada caso.
- Interface em português e inglês, com números e datas no formato de cada idioma. O relatório e a linha de comando seguem em português.
- Gráficos da semana hora a hora, dos últimos 7 dias com a linha do plano, da latência e da velocidade de cada medição e dos pontos de cada cenário na comparação, todos com "Ver como tabela".
- Configurações: idioma, tema, provedor do teste de velocidade (o NDT7 do M-Lab só com consentimento), backup e importação, verificação do computador e "apagar todos os meus dados", que também apaga as cópias de segurança das atualizações do banco.
- Uma janela só: abrir o app de novo traz a janela que já está aberta.
- Ícones Lucide (licença ISC).
- Instalador para Windows 10 e 11 (`ispbench-windows-x64-setup.exe`): instala só para o seu usuário, sem pedir administrador, com atalho no menu Iniciar, o comando `ispbench` no terminal e desinstalador. As versões novas se instalam por cima.
- `ispbench run`: mede latência, perda, jitter, velocidade, latência sob carga (bufferbloat), DNS, abertura de sites e rota, nos perfis Rápido, Padrão e Estabilidade. Ping sem administrador no Linux e no Windows, com TCP quando o ping não está disponível.
- Contexto de cada medição: cabo ou Wi-Fi, padrão, banda, canal e sinal do Wi-Fi, VPN, tráfego de outros programas, IPv6, CGNAT, NAT duplo e tipo de NAT para jogos. O nome da rede Wi-Fi fica numa tabela separada e nunca é exportado; o IP público nunca é gravado.
- Quedas detectadas e observações quando algo pode ter afetado a medição (VPN, banda errada, tráfego de fundo, ping limitado pelo destino).
- Teste de velocidade da Cloudflare e, só com consentimento, o NDT7 do M-Lab.
- `ispbench history`, `show`, `verdict`, `compare` e `report`: veredictos por uso (navegação, vídeo, chamadas, jogos, trabalho remoto), nota de chamada, comparação com intervalo de confiança e por período do dia, indicadores no estilo da Anatel e relatório HTML.
- `ispbench export` e `import`: arquivo `.ispbench` para backup e troca, CSV no formato do Excel brasileiro ou internacional e JSON com esquema publicado. Arquivos adulterados são recusados inteiros.
- `ispbench scenario add`, `show`, `edit`, `archive` e `remove`.
- Site do projeto com a página de metodologia, em https://canela-san.github.io/isp-benchmark-suite/.

### Mudado

- Identidade visual nova: ícone amarelo com uma linha de pontos, versão simplificada para 16 e 24 px.
- O aplicativo, o site e o relatório usam a fonte Instrument Sans (licença OFL), que vai junto no pacote e no próprio arquivo do relatório. As cores do aplicativo seguem a identidade, nos temas claro e escuro.
- Banner novo no README e imagem de prévia para links do GitHub e do site, em `assets/brand/`.
- O perfil Rápido também mede o DNS e a abertura de sites, para o diagnóstico guiado.
- Os veredictos dizem "de manhã" em vez de "à manhã".
- A release não traz mais o `.msix`: ele só instala pela Microsoft Store e fica guardado para o envio à loja.

## [0.1.0] - 2026-12-18

A base do aplicativo: instala, abre, verifica o computador e importa as medições da ferramenta antiga. O teste de internet chega na próxima versão.

### Adicionado

- Base do novo ISP Bench em Python 3.15, com PySide6 6.12.
- Banco SQLite com o esquema completo da versão 1 (cenários, medições, latência, velocidade, rotas, eventos, campanhas e alvos), migrações automáticas e backup antes de migrar.
- `ispbench import-legacy`: importa as medições do `net_analyzer.sh` sem IP, coordenadas, nome da máquina nem distância até o servidor. Falhas continuam falhas: alvo sem resposta não vira 0 ms e speedtest vazio não vira 0 Mbps. Importar de novo só acrescenta as medições novas.
- `ispbench doctor`: verifica pasta de dados, SQLite, ping sem administrador, ferramentas de Wi-Fi e de rota, agendador e a forma de instalação.
- `ispbench scenario list`.
- Janela do aplicativo com tema claro e escuro, mostrando a verificação do computador.
- Pacote `.deb` para Debian 12 e 13 e Ubuntu 22.04, 24.04 e 26.04, com repositório APT assinado, e MSIX da Microsoft Store com a linha de comando pelo *alias* `ispbench.exe`, construídos e testados pela CI.

### Mudado

- A ferramenta antiga (`net_analyzer.sh` e `analise_redes.py`) foi para `legacy/`; o estado dela está na tag `legacy-bash`.

### Removido

- Os dados de medição (`datasets/` e `relatórios/`) saíram de todo o histórico do Git, porque tinham IP público, coordenadas e o nome da máquina.

[Não lançado]: https://github.com/Canela-san/isp-benchmark-suite/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/Canela-san/isp-benchmark-suite/compare/v0.9.1...v1.0.0
[0.9.1]: https://github.com/Canela-san/isp-benchmark-suite/compare/v0.9.0...v0.9.1
[0.9.0]: https://github.com/Canela-san/isp-benchmark-suite/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/Canela-san/isp-benchmark-suite/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/Canela-san/isp-benchmark-suite/compare/v0.5.0...v0.7.0
[0.5.0]: https://github.com/Canela-san/isp-benchmark-suite/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/Canela-san/isp-benchmark-suite/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/Canela-san/isp-benchmark-suite/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/Canela-san/isp-benchmark-suite/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/Canela-san/isp-benchmark-suite/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/Canela-san/isp-benchmark-suite/releases/tag/v0.1.0
