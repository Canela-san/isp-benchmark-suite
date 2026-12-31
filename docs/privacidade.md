# Privacidade

O ISP Bench mede a sua internet no seu computador, para você. Não há conta, não há servidor do projeto e não há telemetria: ninguém recebe as suas medições, nem quem faz o app.

## O que fica guardado no seu computador

- Os números de cada medição, a data e a hora.
- O tipo de conexão: cabo ou Wi-Fi, padrão, banda, canal e força do sinal, e se havia uma VPN.
- O computador que mediu: fabricante, modelo, processador, memória e sistema, e o nome que você der a ele. Um código, calculado a partir do identificador do sistema, serve para reconhecer o mesmo computador depois; dele não dá para voltar ao identificador.
- O estado do computador na hora: tomada ou bateria, modo de energia e uso do processador.
- A placa de rede: modelo, driver e firmware. E o fabricante e o modelo do roteador, quando ele informa.
- Quantas redes Wi-Fi havia em volta e quantas dividiam o canal. Só a contagem: os nomes delas não são guardados. A janela **Canais e aparelhos** mostra também a força com que chegam, na hora, e não grava nada.
- O nome da operadora, como a internet a identifica, e os endereços dos equipamentos do caminho.
- Com o vigia ligado: quando a internet caiu e voltou, de que lado foi, por quanto tempo ele olhou e quando a porta do cabo baixou de velocidade.
- O que você escreve: cenários, títulos, notas, etiquetas, eventos, painéis e filtros com nome, campanhas, a lista de serviços e o cômodo de cada medição.
- A planta da casa, se você desenhar uma, e o ponto dela em que cada medição foi feita.
- A imagem da planta do imóvel, se você puser uma ao fundo do desenho. O app guarda só os pontos coloridos, sem os dados escondidos da foto, como o lugar em que foi tirada.
- O nome e o endereço da rede Wi-Fi e o endereço físico (MAC) do roteador, numa tabela à parte. Servem para uma campanha saber se o computador está na rede certa e para o app perceber que o roteador foi trocado.

## O que nunca é guardado

- O seu endereço IP público.
- A sua localização. No Windows 11, ler o sinal do Wi-Fi exige a permissão de Localização, porque o sistema juntou as duas coisas; o app não pede nem lê a sua posição.
- O número de série, o endereço MAC da placa e o nome do computador na rede.
- O nome e o endereço do computador parceiro de um teste da rede local.

## O que sai do computador

| Quando | Para onde | O quê |
|---|---|---|
| Em cada medição | Cloudflare, Google, Quad9, NIC.br, Amazon e Steam | sondas que só medem o tempo de resposta. Como em qualquer site, eles veem o seu IP |
| Em cada medição | o DNS que você usa e o da Cloudflare | o nome de alguns sites famosos e de 10 sorteados de uma lista fixa do app. Nunca os sites que você visita |
| Em cada medição | o seu roteador | uma pergunta sobre a marca e o modelo dele, que não sai da sua casa |
| No fim de cada medição | o seu roteador, Cloudflare e Google | 25 sondas por segundo durante 20 segundos, para achar microcortes. Cerca de 170 KB de internet |
| No fim de cada medição, se você não desligar | YouTube, Netflix, WhatsApp, Instagram, Twitch e Steam, ou os sites da sua lista | uma conexão aberta e fechada, sem dados e sem entrar em conta nenhuma. Eles veem o seu IP, e o DNS vê os nomes. Dá para trocar a lista ou desligar em Configurações |
| Com o vigia de quedas ligado (ele vem desligado) | Cloudflare, Google e Quad9, um de cada vez, e o seu roteador | uma sonda por segundo, cerca de 20 MB de internet por dia |
| No teste de velocidade | Cloudflare | dados aleatórios |
| Ao criar um cenário, quando o app preenche a operadora | Cloudflare e o seu roteador | uma pergunta sem dados seus: a resposta diz qual é a operadora e o modelo do roteador. Não acontece se você usa outro teste de velocidade |
| No teste de velocidade do M-Lab, só se você aceitar antes | M-Lab | dados aleatórios. **O M-Lab publica cada resultado com o IP de quem testou** |
| Ao saber o tipo de NAT | servidores STUN públicos | uma pergunta sem conteúdo |
| Em "Vou jogar" e "Vou entrar numa reunião" | o seu roteador, a Cloudflare e a Steam (jogo) ou o Google (reunião) | uma sonda por segundo enquanto durar, menos de 2 MB por hora. O app não sabe qual jogo é, nem com quem você fala |
| Em Operadoras, Caminho, quando você clica em Conferir | o DNS que você usa, a Cloudflare, o Gmail e o GitHub | nomes inventados, para ver se o DNS mente, e conexões abertas e fechadas sem dados, para ver quais portas passam. A rota até a Steam, o Google e a Amazon também é traçada, com as mesmas sondas de uma medição |
| Na mesma conferência | Team Cymru, pelo DNS que você usa | os endereços públicos dos equipamentos do caminho, para saber de que empresa é cada um. O seu IP não é perguntado |
| Com os avisos no celular ligados (eles vêm desligados) | ntfy.sh, ou o servidor que você escolher | o texto do aviso, que pode ter o nome da campanha, e o seu tópico. O servidor guarda o aviso por algumas horas. Quem souber o nome do tópico lê os avisos, por isso ele é sorteado |
| Uma vez por dia, só se você aceitar e nunca em quem instala pelo apt ou pela Store | GitHub | a pergunta de qual é a última versão, sem nada seu |
| Nas Ferramentas | o endereço que você digitar e os DNS comparados | a consulta que você pediu |
| No teste da rede local | o seu outro computador | dados aleatórios, sem sair da sua casa |

**Fica só no computador:** quanto você paga e o que a casa usa, os contatos com a operadora e os protocolos, as sessões de jogo e de reunião, e as conferências do caminho. Destas, o app guarda o nome das empresas por onde os dados passam, e nunca um endereço.

## O que vai numa exportação

Um arquivo `.ispbench`, CSV ou JSON leva os cenários e as medições. O `.ispbench` leva também as quedas que o vigia viu, da internet e da porta do cabo. Os modelos do computador, da placa e do roteador vão junto. **O nome da rede Wi-Fi e o MAC do roteador nunca vão.** Os endereços dos primeiros equipamentos públicos do caminho, que podem indicar a sua região, são removidos. Você decide se os títulos, as notas, as etiquetas, os eventos, os cômodos, a planta da casa e o nome que deu ao computador vão junto. A imagem ao fundo da planta nunca vai, nem em arquivo, nem em imagem, nem no relatório: ela costuma ter endereço. O que está na lixeira não vai. Nada é enviado a lugar nenhum: o arquivo fica onde você salvar.

**O backup (`.ispbackup`) é diferente: ele leva tudo,** inclusive o nome da rede Wi-Fi, a imagem ao fundo da planta, os preços e os contatos com a operadora. É para você guardar, e não para mandar a alguém. Se você escolher uma pasta da nuvem para as cópias da semana, elas vão para esse serviço, e a escolha é sua.

## Como apagar

Uma medição: no **Histórico**, marque a caixa e clique em **Apagar**. Ela fica 30 dias na lixeira, de onde dá para restaurar ou apagar de vez, e depois some sozinha.

Tudo: em **Configurações > Privacidade**, "Apagar todos os meus dados" remove cenários, medições, quedas, eventos, campanhas e as cópias de segurança do banco, desliga o vigia e tira os agendamentos do sistema. As plantas da casa só saem se você desmarcar "Manter a planta". Os backups que você salvou e as cópias numa outra pasta escolhida por você ficam. Desinstalar o app não apaga as medições.

## Dúvidas

Abra uma [issue no GitHub](https://github.com/Canela-san/isp-benchmark-suite/issues). O código é aberto, então tudo o que está aqui pode ser conferido.
