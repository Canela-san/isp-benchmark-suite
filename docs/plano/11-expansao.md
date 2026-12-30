# 11. Expansão: mais ferramentas para mais gente

Os capítulos anteriores descrevem a 1.0: medir bem, organizar em cenários e comparar. Isso responde à pergunta central ("a minha internet é boa?"). Só que cada pessoa chega ao app com outra pergunta. O gamer quer saber por que deu lag ontem à noite. Quem trabalha de casa quer saber se a reunião vai travar. O técnico quer as ferramentas soltas. A pequena empresa quer mostrar que o link não cumpriu o contrato.

Este capítulo organiza as funções que levam o projeto nessas direções e diz em que versão cada uma entra.

## 11.1 Regras para crescer

1. **Cada ferramenta responde à pergunta de alguém.** Se a pergunta não cabe numa frase em português simples, a ferramenta não entra.
2. **Mesmo motor e mesmo banco.** Uma ferramenta nova usa as sondas, o runner e o banco que já existem. Sempre que fizer sentido, o resultado dela é uma medição (`Run`) com um perfil próprio: aparece no histórico, entra nas comparações e nos relatórios.
3. **A tela inicial continua simples.** As ferramentas ficam numa área própria, **Ferramentas**. Na tela inicial elas aparecem como perguntas ("Está lento agora?"), nunca pelo nome técnico.
4. **Os [princípios do produto](02-produto.md#25-princípios) valem para tudo:** falha não é zero, privacidade por padrão, nada exige administrador, todo número tem definição documentada. Uma ferramenta que precise quebrar um deles fica de fora.
5. **Todo limite tem fonte.** "Bom para jogos" ou "bom para chamadas" vêm do arquivo de limites, com a referência de cada número ([3.13](03-metodologia.md#313-veredictos-por-uso)).

## 11.2 Quem passa a ser atendido

Os três perfis do [capítulo 2](02-produto.md#22-para-quem) continuam valendo. Estes são os grupos que a expansão alcança, com o que cada um pergunta e onde está a resposta.

| Grupo | O que pergunta | Onde está a resposta |
|---|---|---|
| **Quem só quer saber se está bom** | "Está lento agora ou é impressão?" "É o Wi-Fi ou a operadora?" | [Diagnóstico guiado](#diagnóstico-guiado), [Resumo do mês](#resumo-do-mês) |
| **Gamer** | "Por que deu lag ontem?" "Meu NAT atrapalha?" "Dá para jogar na nuvem?" | [Prontidão para jogos](#prontidão-para-jogos), [Modo sessão](#modo-sessão), [Conexão por dentro](#conexão-por-dentro) |
| **Trabalho remoto e estudo** | "A reunião vai travar?" "A VPN da empresa piora a conexão?" | [Prontidão para chamadas](#prontidão-para-chamadas), [Teste com e sem VPN](#teste-com-e-sem-vpn) |
| **Família** | "Quantas pessoas assistem em 4K ao mesmo tempo?" "Pago por mais do que preciso?" "Por que o quarto não pega?" | [Planejador de plano](#planejador-de-plano), [Wi-Fi da casa](#114-wi-fi-da-casa) |
| **Quem vai reclamar** | "Como provo que a operadora não entrega?" | [Diário da reclamação](#diário-da-reclamação), [Relatório para reclamação](#relatório-para-reclamação) |
| **Técnico e entusiasta** | "Quero as ferramentas soltas e os números no meu painel" | [Caixa de ferramentas](#caixa-de-ferramentas), [Integrações](#integrações) |
| **Pequena empresa e escritório** | "O link cumpriu o contrato?" "Qual andar tem a pior rede?" | [Relatório de SLA](#relatório-de-sla), [Vários pontos de medição](#vários-pontos-de-medição) |
| **Provedor regional e seu técnico** | "O problema está na casa do cliente ou na nossa rede?" | [Pacote de suporte](#pacote-de-suporte) |

## 11.3 Diagnóstico: "por que está ruim?"

### Diagnóstico guiado

É a função mais útil para quem não é técnico: um botão **Está lento agora** na tela inicial. Em cerca de um minuto, o app mede os três trechos da conexão ([3.1](03-metodologia.md#31-separar-os-trechos-da-conexão)), o DNS, o sinal do Wi-Fi e o tráfego do próprio computador. Depois segue uma árvore de decisão documentada:

| O que o teste vê | O que o app diz | O que sugere |
|---|---|---|
| Perda ou latência alta já até o roteador, com sinal fraco | "O problema está no Wi-Fi deste cômodo." | Aproximar-se do roteador, usar 5 GHz, passar cabo, repetidor ou mesh |
| Roteador bom, primeiro salto da operadora ruim | "O problema começa na operadora." | Reiniciar o modem; se continuar, abrir chamado com o [pacote de suporte](#pacote-de-suporte) |
| Tudo bom até a internet, DNS lento | "As páginas demoram para começar a abrir por causa do DNS." | [Verificador de DNS](#verificador-de-dns) |
| Latência dispara durante o download | "A conexão engasga quando alguém baixa algo (bufferbloat)." | Ligar o controle de fila (SQM/QoS) do roteador, com passo a passo |
| Muito tráfego saindo deste computador | "Este computador está usando a internet enquanto testa." | Pausar atualizações e downloads e repetir |
| Cabo negociado a 100 Mbps numa porta gigabit | "O cabo ou a porta parecem ruins." | Trocar o cabo ou a porta do roteador |
| Tudo bom | "Agora a conexão está boa." | Se o problema volta em certos horários, agendar uma campanha |

O texto diz "provavelmente" quando a evidência não é forte e mostra os números que levaram à conclusão. A árvore tem versão, como a metodologia, e é testada com os cenários da rede simulada ([8.3](08-engenharia.md#83-testes)).

### Verificador de DNS

Compara o DNS da operadora com Cloudflare, Google e Quad9 **na sua conexão**: tempo mediano de consultas a nomes famosos e a sites menos visitados. Também verifica se a operadora redireciona endereços inexistentes para uma página própria e se DNS criptografado (DoH) funciona. O app não muda a configuração do sistema: mostra o resultado e explica como trocar.

### Conexão por dentro

Uma tela com o que costuma explicar problemas difíceis de entender:

| Verificação | Como | Por que importa |
|---|---|---|
| **IPv6** | tem? funciona? é mais rápido ou mais lento que o IPv4? | sites e jogos escolhem um dos dois; um IPv6 quebrado deixa tudo lento |
| **CGNAT** | saltos na faixa `100.64.0.0/10` ([RFC 6598](https://www.rfc-editor.org/rfc/rfc6598)) logo depois do roteador | IP compartilhado com outros clientes impede abrir portas, hospedar partidas e acessar câmeras de fora |
| **NAT duplo** | dois roteadores em cascata (endereço privado depois do roteador) | atrapalha jogos e chamadas |
| **Tipo de NAT para jogos** | consulta dois servidores STUN e compara a porta que cada um vê: mesma porta indica NAT que facilita; portas diferentes indicam NAT simétrico, o mais restritivo | é o "NAT estrito" que consoles e jogos reclamam |
| **MTU do caminho** | maior pacote que passa sem ser quebrado | detecta o limite de 1492 do PPPoE e equipamentos que descartam pacotes grandes |

O endereço público que o STUN devolve só existe na memória durante o teste e nunca é gravado ([4.7](04-dados.md#47-privacidade-campo-a-campo)).

### Velocidade por destino

Mede a velocidade a partir de vários servidores e redes de entrega (CDNs) para descobrir se a operadora é pior para alguns destinos, por interconexão ruim ou por limitação. É o tipo de medição que engana fácil, porque cada servidor tem capacidade diferente. Antes de virar função, precisa de um estudo de metodologia com repetições e um critério para dizer "não dá para concluir".

## 11.4 Wi-Fi da casa

### Mapa por cômodo

Um passeio guiado: "Vá para a sala e toque em **Medir aqui**." Em cada ponto, o app faz um teste curto (sinal, banda, taxa do link, latência até o roteador e, com o [modo parceiro](03-metodologia.md#37-comparar-wi-fi-do-jeito-certo), a velocidade da rede local). O resultado é uma lista de cômodos do melhor ao pior, com cor e explicação. Quem quiser pode carregar a planta da casa e marcar os pontos nela. A imagem fica só no computador.

**Situação: implementado em dezembro de 2026**, com a planta rabiscada no próprio app em vez de uma imagem ([ADR 0018](../adr/0018-comodos-e-mapa-da-casa.md)). Na 0.8.0 vieram o passeio guiado, os andares, a planta do imóvel ao fundo e a velocidade contra o parceiro em cada ponto ([capítulo 14](14-planta-e-mapa.md)).

### Canais e vizinhança

Lista as redes Wi-Fi por perto agrupadas por canal, mostra quais canais estão congestionados em cada banda e sugere um canal mais livre, com o passo a passo para trocar no roteador. No Linux, os dados vêm do NetworkManager, sem administrador. No Windows, da WlanAPI, que pede a permissão de localização ([R6](10-riscos-e-decisoes.md#101-riscos)). **Os nomes das redes vizinhas não são guardados:** eles não saem da leitura, que devolve só o canal, a força e se a rede é desta casa.

**Situação: implementado na 0.8.0**, na janela **Canais e aparelhos** e em `ispbench tool channels`. A varredura no Windows foi testada só com dados simulados.

### Roaming e mesh

Durante o passeio, registra as trocas de ponto de acesso (o BSSID fica em `run_private`) e quanto tempo a conexão ficou parada em cada troca. Detecta o aparelho "grudado" num ponto de acesso distante quando há outro mais perto.

**Situação: implementado na 0.8.0**, na mesma janela e em `ispbench tool mesh`. As trocas são mostradas na hora e não ficam gravadas.

## 11.5 Jogos

### Prontidão para jogos

Um veredicto por tipo de jogo: tiro competitivo, MOBA, MMO e jogo na nuvem. Leva em conta latência e jitter até os data centers da região, rajadas de perda, latência sob carga, tipo de NAT e estabilidade da rota. O app diz o que mais atrapalha: "o que pesa é a latência sob carga: alguém baixando algo faz o jogo travar."

Muitos servidores de jogos não respondem a ping (Riot e Valve tiveram 100% de perda nos dados antigos). Por isso o app mede data centers da mesma região e avisa que é uma estimativa. Protocolos próprios de cada jogo só entram quando forem documentados publicamente.

### Modo sessão

Botões **Vou jogar** e **Vou entrar numa reunião**. O app passa a medir de forma leve até a pessoa parar ou até um tempo máximo: uma sonda por segundo ao roteador, à operadora e à região escolhida, e o sinal do Wi-Fi a cada poucos segundos. Não há teste de velocidade, para não atrapalhar. No fim, mostra uma linha do tempo com picos e quedas e explica cada um: "às 21h14 a latência até o roteador subiu: o problema foi no Wi-Fi, não na operadora." Fica gravado como uma medição com perfil `session`.

### Jogos na nuvem

Um teste de velocidade sustentado, de pelo menos um minuto, na taxa que o serviço pede, medindo jitter e travadas. A comparação usa os requisitos que cada serviço publica, guardados no arquivo de limites com a fonte.

## 11.6 Trabalho remoto e estudo

### Prontidão para chamadas

Uma estimativa da qualidade de voz e vídeo, numa nota de 1 a 5 no estilo do E-model ([ITU-T G.107](https://www.itu.int/rec/T-REC-G.107)), calculada a partir de latência, jitter e perda. Envio e recebimento são avaliados separados, porque o upload costuma ser o gargalo. Veredictos para chamada de voz, vídeo em grupo e compartilhamento de tela.

### Teste com e sem VPN

O app já detecta VPN ativa ([3.8](03-metodologia.md#38-contexto-coletado-automaticamente)). Aqui ele guia uma comparação: medir, ligar a VPN, medir de novo. Mostra quanto a VPN acrescenta de latência e tira de velocidade, para responder "é a VPN da empresa ou a minha internet?".

### Comprovante para o trabalho

Um relatório curto que diz se a conexão atende aos requisitos de trabalho remoto que a pessoa informar (velocidade mínima, latência máxima), com os dados das campanhas.

## 11.7 Família e escolha de plano

### Planejador de plano

Um questionário curto: quantas pessoas, quantas telas, o que cada uma faz (vídeo 4K, jogos, chamadas, backup na nuvem). O app compara essa necessidade com o que a conexão entrega **nos horários em que a casa usa**, a partir das campanhas. Responde coisas como "o seu plano sobra" ou "falta upload para backup e chamada ao mesmo tempo". Nunca recomenda uma operadora específica.

### Resumo do mês

Para quem tem campanhas: um relatório gerado sozinho no começo de cada mês, com a porcentagem do tempo dentro do contratado, os piores horários, as quedas e a comparação com o mês anterior. Uma notificação avisa que ficou pronto.

### Horário nobre

Um mapa de calor de hora do dia × dia da semana com velocidade e latência, a partir das campanhas. Mostra de relance que "às 21h de domingo a internet cai para 40% do plano".

## 11.8 Direitos do consumidor

### Diário da reclamação

Registra cada contato com a operadora: data, canal, número de protocolo, o que foi prometido. Os relatórios de medição ficam anexados a cada contato. O app lembra o próximo passo (primeiro a operadora, com protocolo; depois a Anatel) e aponta para as páginas oficiais. Não dá orientação jurídica. Números de protocolo são dados pessoais: ficam fora das exportações, a não ser que a pessoa escolha incluí-los.

### Relatório para reclamação

O relatório do [capítulo 6](06-aplicativo.md#relatórios) ganha uma versão própria para reclamação: período escolhido, os indicadores no formato da [regra da Anatel](03-metodologia.md#314-referência-da-anatel), a metodologia anexada e um aviso claro de que não é a medição oficial da agência.

## 11.9 Técnicos e entusiastas

### Caixa de ferramentas

Cada ferramenta funciona sozinha, no app e na linha de comando (`ispbench tool <nome>`). Guardar o resultado é opcional.

| Ferramenta | O que faz |
|---|---|
| Ping contínuo | gráfico ao vivo, percentis, rajadas de perda |
| Rota | traceroute visual, estilo `mtr`, com a rede (ASN) e a operadora de cada salto |
| DNS | consulta qualquer registro em qualquer servidor, com o tempo |
| Porta TCP | "o servidor X responde na porta 443?", com o tempo de conexão |
| HTTP | tempo de DNS, conexão, TLS e primeiro byte de um endereço |
| MTU | maior pacote que passa sem ser quebrado |
| Velocidade avulsa | escolhe provedor, servidor e número de fluxos |
| Calculadora | Mbps ↔ MB/s, tempo para baixar um arquivo, consumo de dados de uma campanha |

Descobrir a rede (ASN) de cada salto envia o endereço dos roteadores do caminho a um serviço público de consulta. São endereços da operadora, não do usuário, e a função pode ser desligada.

### Integrações

- **Prometheus e MQTT (Home Assistant):** as últimas métricas e as quedas num endereço local ou num servidor MQTT da própria pessoa. Desligado por padrão; o endereço local só escuta no próprio computador, a menos que a pessoa escolha outra coisa.
- **Avisos de queda** para um destino que a pessoa configura (ntfy, e-mail pelo servidor dela). O projeto não tem servidor e não recebe nada.
- **Modo sem tela** para um Raspberry Pi medir 24 horas por dia, com as mesmas campanhas.
- **Consultas SQL prontas** na documentação e exportação JSON para scripts.

### Pontos de extensão

Alvos e limites em arquivos TOML, provedores de velocidade atrás de uma interface comum e modelos de relatório em Jinja2. Plugins com código Python executam qualquer coisa no computador de quem instala, então ficam de fora até existir um desenho de segurança para eles. Até lá, a extensão é declarativa.

## 11.10 Pequenas empresas e escritórios

### Relatório de SLA

Disponibilidade do mês (porcentagem do tempo sem queda), cada queda com início, fim e duração, latência p95 no horário de expediente e a comparação com o contrato, a partir dos valores que a empresa digitar. O horário de expediente é configurável.

### Dois links

Monitora o link principal e o reserva e guia um teste de troca: "desligue o cabo do link principal". O app mede quanto tempo a rede leva para passar a usar o reserva. Medir por cada link exige escolher a interface de saída das sondas, e como fazer isso sem administrador em cada sistema precisa ser investigado antes.

### Vários pontos de medição

Vários computadores do escritório rodam o app e gravam as exportações `.ispbench` numa pasta compartilhada da própria empresa (na rede ou na nuvem dela). Um painel junta tudo e compara andares, salas e horários. Sem servidor do projeto: os IDs globais ([4.1](04-dados.md#41-princípios)) já permitem juntar dados de várias máquinas sem duplicar.

### Pacote de suporte

Um botão gera um arquivo anonimizado com o último diagnóstico, a rota, o contexto do Wi-Fi sem SSID e BSSID e a linha do tempo, para mandar ao técnico da operadora. O app mostra o conteúdo antes, e a pessoa envia pelo canal que quiser. Serve aos dois lados: o cliente explica o problema com dados, e o provedor regional recebe um relato que consegue analisar.

## 11.11 Comunidade

- **Cartão para compartilhar:** uma imagem gerada no computador com o resumo de uma comparação ("Wi-Fi 6E × cabo no meu apartamento"), sem nenhum dado pessoal, pronta para mandar por mensagem. É a forma mais barata de o projeto ser conhecido.
- **Comparação comunitária anônima** por região, já listada no [roteiro](09-roteiro.md#depois-da-10): continua dependendo de um desenho de privacidade próprio antes de qualquer código.

## 11.12 O que muda no resto do projeto

| Área | Mudança |
|---|---|
| Navegação ([6.2](06-aplicativo.md#62-mapa-de-navegação)) | nova área **Ferramentas**; a tela inicial ganha perguntas: "Está lento agora?", "Vou jogar", "Vou entrar numa reunião", "O meu plano serve?" |
| Assistente ([6.3](06-aplicativo.md#63-assistente-de-primeiro-uso)) | pergunta o que a pessoa mais faz na internet, para ordenar veredictos e atalhos; nada fica escondido |
| Perfis ([3.3](03-metodologia.md#33-perfis)) | novos: `diagnose` (~1 min), `session` (até a pessoa parar) e `survey` (um ponto do mapa da casa) |
| Banco ([4.4](04-dados.md#44-tabelas-principais)) | tabelas novas: `diagnosis` (conclusão e regra aplicada), `wifi_channel_scan` (contagem por canal), `complaint` e `complaint_contact` (privadas, como `run_private`), `site` (ponto de medição de um escritório) |
| Metodologia ([3.15](03-metodologia.md#315-versão-da-metodologia)) | cada sonda nova (STUN, MTU, comparação de DNS) entra documentada, e a `method_version` sobe |
| Privacidade ([4.7](04-dados.md#47-privacidade-campo-a-campo)) | redes vizinhas não são gravadas por nome; o endereço do STUN fica só na memória; protocolos de reclamação ficam fora das exportações |
| Linha de comando ([6.10](06-aplicativo.md#610-linha-de-comando)) | `ispbench diagnose`, `ispbench session`, `ispbench tool <nome>` |

## 11.13 Prioridade e versões

A ordem segue o valor para muita gente dividido pelo esforço. Em dezembro de 2026 ela foi refeita: quase tudo o que ia para as versões 1.x entra **antes da 1.0**, porque comparar operadoras depende disso. O [roteiro](09-roteiro.md#o-caminho-até-a-090) tem os blocos e os critérios de pronto.

| Função | Para quem | Esforço | Versão |
|---|---|---|---|
| Diagnóstico guiado; IPv6, CGNAT e NAT duplo; veredictos de jogos e chamadas | todos | M | pronto |
| Caixa de ferramentas, verificador de DNS, mapa da casa | técnicos, famílias | M | pronto |
| Horário nobre (semana em calor, com qualquer métrica), cartão para compartilhar | todos | P | pronto |
| [Editor de planta e mapa que decide](14-planta-e-mapa.md) | famílias, técnicos | G | 0.8.0 |
| Canais, roaming e mesh, vários andares | famílias | M | 0.8.0 |
| Resumo do mês, planejador de plano | quem tem campanhas, famílias | M | 0.9.0 |
| Diário da reclamação, relatório para reclamação | quem vai reclamar | M | 0.9.0 |
| Modo sessão, teste com e sem VPN | gamers, trabalho remoto | M | 0.9.0 |
| Aviso de queda no celular | todos | P | 0.9.0 |
| Modo sem tela, Home Assistant, Prometheus | técnicos | M | 1.1 |
| Relatório de SLA, vários pontos, pacote de suporte | empresas, provedores | M | 1.2 |
| Dois links, velocidade por destino, jogos na nuvem, MTU | empresas, gamers | G, com pesquisa antes | 1.3 |
| Comparação comunitária | todos | G | 2.0, com desenho de privacidade |

Cada versão segue o mesmo processo das fases: critério de "pronto", testes na rede simulada e documentação da metodologia antes de lançar. A ordem pode mudar com o retorno de quem usa.
