# 13. Conforto e beleza

Os capítulos anteriores dizem o que o app mede e como analisa. Este trata de como é **usar** o app todo dia: menos cliques, menos susto, nada perdido e telas que dão gosto de abrir. As versões estão no [roteiro](09-roteiro.md#o-caminho-até-a-090).

## 13.1 O que foi visto na versão 0.5.0

Cada tela foi fotografada nos temas claro e escuro, com dados de exemplo, e conferida no código. Em ordem de importância:

| # | O que acontece | O que muda | Versão |
|---|---|---|---|
| 1 | O resultado diz **"Sua conexão está boa para tudo"** com o download em **14% do plano**. As duas coisas são verdade, mas a segunda só aparece bem abaixo | a frase principal passa a dizer as duas: "Dá para tudo o que você faz, mas chega só 14% do que o plano promete" | 0.6.0 |
| 2 | O Histórico não mostra se a medição foi por **cabo ou Wi-Fi** | coluna Conexão, com ícone, e o seletor de [meio de conexão](12-analise-e-graficos.md#meio-de-conexão-cabo-ou-wi-fi) | 0.6.0 |
| 3 | O mesmo número se chama **Ping** no Início e no resultado, e **Latência** na comparação | um nome só em todas as telas; o outro fica na explicação | 0.6.0 |
| 4 | **Apagar** fica ao lado de "Ver o resultado completo", com a mesma cor e o mesmo peso | vai para o menu da medição, em cor discreta | 0.6.0 |
| 5 | Nada é copiado sozinho: o banco só ganha uma cópia de segurança quando o app muda de versão | cópia semanal automática, com as últimas guardadas e um botão para voltar a uma delas | 0.6.0 |
| 6 | O computador pode dormir no meio de uma medição | o app pede ao sistema para esperar o fim | 0.6.0 |
| 7 | Um teste de velocidade de campanha pode começar no meio de uma chamada de vídeo | veja [Sem atrapalhar](#133-sem-atrapalhar) | 0.6.0 |
| 8 | Exportar, importar e salvar abrem uma **janela só para dizer que deu certo** | um aviso curto no canto, que some sozinho, com o próximo passo ("Abrir pasta") | 0.7.0 |
| 9 | Só o editor do mapa tem **Desfazer** | desfazer para mover, desconsiderar, apagar, trocar o cômodo e renomear | 0.7.0 |
| 10 | Comparar repete "poucos dados" em cada linha, e a tabela deixa mais da metade da largura vazia | a frase aparece uma vez, e o espaço vira gráfico | 0.7.0 |
| 11 | As telas trocam de uma vez, sem nenhuma transição | movimento curto e com função ([13.5](#135-mais-bonito)) | 0.7.0 |
| 12 | Configurações é uma página comprida, sem busca | seções na lateral e busca | 0.9.0 |
| 13 | Quem instalou no Windows não fica sabendo de uma versão nova | aviso opcional de atualização, perguntado uma vez | 0.9.0 |

## 13.2 Menos cliques

- **Ir para qualquer lugar com Ctrl+K:** uma busca única por telas, medições, cenários, cômodos, gráficos e ações ("testar agora", "só cabo", "exportar").
- **O app lembra:** a última tela, os filtros, a posição da lista e o que estava aberto. Voltar de uma medição devolve a lista como estava, com a tecla **Alt+←** ou o botão do mouse.
- **Medir de novo igual:** no menu de qualquer medição, repete com o mesmo cômodo, teste e conexão daquela.
- **Colunas à escolha** no Histórico: mostrar, esconder, reordenar, com três conjuntos prontos (essencial, Wi-Fi, completo). Medições agrupadas por dia, com o resumo de cada um.
- **Arrastar um arquivo** `.ispbench` para a janela importa, depois de mostrar o que ele tem.
- **Menu do botão direito** em medições, gráficos e cenários, com as mesmas ações dos botões.
- **Editar várias de uma vez:** título, notas e etiquetas das medições marcadas, como já dá para fazer com o cômodo.
- **Ícone perto do relógio** (opcional): última medição, próxima da campanha, testar agora e pausar. Onde o sistema não mostra esse ícone, tudo continua disponível no app.
- **Janela pequena** (opcional), sempre à vista, com o ping de agora e o estado da conexão.

## 13.3 Sem atrapalhar

O app mede a internet da pessoa enquanto ela a usa. Ele precisa ser educado.

- **Pausar as campanhas** por 1 hora, até amanhã ou até eu voltar, com um clique. Elas retomam sozinhas.
- **Adiar quando a rede está em uso.** Se este computador está baixando muito ou numa chamada, o teste de velocidade espera alguns minutos e tenta de novo. A latência é medida mesmo assim, com a marca de rede ocupada. O adiamento fica registrado, para o horário de pico não sumir dos dados.
- **Horários proibidos:** "nunca medir velocidade das 9h às 12h nos dias úteis".
- **Limite de internet por mês** para os testes, com o gasto à vista. Ao chegar perto, a campanha segue só com a latência.
- **Conexão limitada** (o celular como modem): sem teste de velocidade, a não ser que a pessoa peça.
- **Na bateria:** escolher entre medir normal, só latência ou esperar a tomada.
- **Avisos na medida:** um resumo por dia em vez de um aviso por queda, se a pessoa preferir, e silêncio à noite.

## 13.4 Organizar

- **Etiquetas** livres nas medições ("chuva", "antes da troca", "técnico em casa"), usadas como filtro, cor e agrupamento nos gráficos.
- **Favoritos:** cenários, painéis e medições importantes no topo.
- **Sugestões de limpeza:** o app aponta medições que parecem erradas (VPN ligada, computador sem folga, rede ocupada) e propõe desconsiderar. Nada é tirado sem a pessoa confirmar, e o motivo fica escrito.
- **Juntar e dividir cenários**, para quem começou a organizar de um jeito e mudou de ideia.
- **Medições antigas mais leves:** depois de um ano, guardar só o resumo e as curvas, se a pessoa quiser liberar espaço.
- **Exportar só o que está filtrado**, e não o banco inteiro.

## 13.5 Mais bonito

- **Início que conta uma história.** Uma frase do dia no topo ("Hoje está como sempre" ou "Mais lento que o normal para uma segunda à noite"), a próxima coisa a fazer e uma linha pequena com a tendência em cada número. A pessoa escolhe e ordena os blocos.
- **Movimento com função:** o número conta até o valor no fim do teste, a barra do gráfico cresce ao trocar o filtro, a tela nova surge em até 0,2 s. Tudo desligado quando o sistema pede menos movimento.
- **Tela de medição** que dá gosto de olhar: a grade de pontos da identidade acende conforme os dados chegam, com o ping ao vivo.
- **Vazio que ensina.** Em vez de um quadro em branco, um exemplo desenhado e apagado do que vai aparecer ali, com o botão para começar. Sempre escrito que é um exemplo.
- **Carregando sem pular:** o contorno dos blocos aparece primeiro, e nada muda de lugar quando os dados chegam.
- **Alinhamento e respiro:** revisão tela por tela de margens, colunas, cabeçalhos e quebras de linha, nos dois temas e em 980, 1.200 e 1.900 pixels de largura. Em telas largas, o conteúdo usa o espaço em vez de esticar.
- **Mapa da casa** com um editor de planta de verdade e textos que se escondem ([cap. 14](14-planta-e-mapa.md)).
- **Relatório e imagens** com o mesmo cuidado das telas.

## 13.6 Do seu jeito

| O que | Opções |
|---|---|
| **Tema** | claro, escuro, preto para telas OLED, alto contraste; trocar por horário |
| **Cor de destaque** | o amarelo da identidade ou uma de seis, todas com contraste conferido |
| **Texto** | quatro tamanhos, além do que o sistema já pede |
| **Densidade** | confortável ou compacta, para ver mais linhas |
| **Unidades** | Mbps ou MB/s; hora em 24 h ou 12 h; semana que começa no domingo ou na segunda |
| **Tela inicial** | qual tela abre e quais blocos aparecem |
| **Menu lateral** | aberto ou só ícones; esconder o que não se usa |
| **Nível de detalhe** | simples (frases e notas) ou técnico (p95, intervalos, amostras); muda o que aparece primeiro, nunca o resultado |
| **Limites dos veredictos** | ajustar o que é "bom" para cada uso, com volta ao padrão |

**O que entrou na 0.9.0:** os temas preto e de alto contraste; cinco tamanhos, que valem para tudo na tela e por isso também fazem o papel da densidade (o menor deixa ver mais); a escolha dos blocos do Início; e o menu recolhido.

**O que ficou de fora, e por quê:**

- **MB/s no lugar de Mbps.** O plano é vendido em Mbps, e o app compara com ele o tempo todo. Dois números para a mesma coisa confundiriam mais do que ajudariam. A conversão está em Ferramentas.
- **Nível simples ou técnico.** Cada tela já começa pela frase e deixa o detalhe a um clique. Um modo à parte dobraria o que precisa ser conferido em cada mudança.
- **Cor de destaque, relógio de 12 horas e limites dos veredictos** esperam alguém pedir.

## 13.7 Ajuda que aparece na hora

- **Próximo passo** no Início: "faltam 2 dias para a comparação ficar firme", "você ainda não tem medições no cabo".
- **Termos explicados** ao passar o mouse, com os números da pessoa: "seu jitter é 2 ms; chamadas começam a sofrer perto de 30".
- **O que mudou** ao abrir uma versão nova: três linhas e um botão "me mostre".
- **Dados de exemplo** com um clique, num cenário marcado como exemplo, para explorar os gráficos antes de ter os próprios. Eles nunca se misturam com os dados da pessoa e saem com um clique.
- **Tour curto** das telas novas, que se pula com uma tecla.
- **Erro que ajuda:** o que houve, o que fazer e um botão que faz.
- **Relatório e linha de comando em inglês.**

**O que entrou na 0.9.0:** o próximo passo, as novidades da versão, os dados de exemplo, o relatório e o terminal em inglês, e a ajuda pela tecla F1. Ela abre com as perguntas da tela em que a pessoa está, tem busca, e as mesmas perguntas aparecem no Ctrl+K. O tour das telas novas deu lugar a ela: ajuda que a pessoa chama atrapalha menos do que a que aparece sozinha.

## 13.8 Sem susto

- **Cópia de segurança** semanal e antes de qualquer ação grande, com a opção de guardar numa pasta que a pessoa já sincroniza.
- **Voltar a uma cópia** pelo app, vendo antes o que cada uma tem.
- **Conferência do banco** ao abrir depois de um desligamento brusco. Se ele estiver danificado, o app oferece recuperar o que der, voltar à última cópia ou começar do zero, e nunca apaga o arquivo original.

## 13.9 Como saber que ficou bom

- **Tarefas cronometradas** com três pessoas: medir, achar a medição de ontem, comparar só no cabo e salvar uma imagem. Cada uma sem ajuda, em menos de um minuto.
- **Contagem de cliques** das dez ações mais comuns, antes e depois.
- **Fotos de todas as telas** nos temas, nas larguras e nos dois idiomas, comparadas a cada mudança por um teste automático.
- **Nenhuma ação destrutiva sem volta**, conferida por teste.
- **Teclado e leitor de tela** em tudo o que for novo.

**O que não entra:** conta de usuário, anúncios, sons por padrão, conquistas e pontos, e qualquer enfeite que atrase a tela ou dispute atenção com os números.
