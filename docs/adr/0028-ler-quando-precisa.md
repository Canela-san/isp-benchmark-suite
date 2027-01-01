# 0028. Os módulos são lidos quando precisam, e a tela se prepara no tempo livre

- **Situação:** aceita
- **Data:** 2026-12-31

## Contexto

O app tem uns 290 módulos. Abrir a janela lia dois terços deles, e qualquer comando do terminal, 400, a maioria sem uso: `ispbench --version` levava 0,8 s no pacote instalado. Do outro lado, a primeira vez em cada tela esperava a leitura dos módulos dela, a montagem e as medições do banco, até 340 ms com 6 mil medições.

Ler tarde tem um defeito pior do que a demora. Uma atualização troca os arquivos do app aberto, e um módulo lido depois disso sai quebrado. Aconteceu com uma campanha, ao instalar a 0.9.1.

Medindo as paradas da janela, apareceu também um erro na [regra da tela primeiro](0022-tela-primeiro.md). As contas pesadas param enquanto a tela trabalha, e quem diz isso são os sinais `awake` e `aboutToBlock` do laço de eventos do Qt. No Linux, o Qt usava o laço da GLib, que desenha e atende os cliques entre esses dois sinais, na ordem contrária. As contas corriam justo nessa hora, e a janela parava por até 150 ms.

## Decisão

- **Importações preguiçosas do Python 3.15** (PEP 810), ligadas num lugar só, o `__init__` do pacote, e só para os módulos do app. Cada um é lido no primeiro uso. A exceção é `ispbench.cli`, em que importar um módulo é o que registra os comandos dele.
- **A janela se prepara no tempo livre.** Depois de abrir, ela lê o resto dos módulos, monta as telas e traz as medições para a memória, em fatias de 8 ms. Para se alguém mexe o mouse ou se há uma medição em andamento, que não pode ter concorrência.
- **Uma medição agendada lê tudo antes de medir.** Depois dela, nada mais vem do disco.
- **O laço de eventos é o do próprio Qt** (`QT_NO_GLIB`), no Linux.
- **As listas de medições ficam guardadas enquanto ninguém escreve no banco.** O SQLite diz quando alguém escreveu, daqui ou de outro processo.

## Alternativas

- **`lazy` escrito em cada importação.** Fica explícito, e seriam umas 1.500 linhas para manter em dia. A regra num lugar só vale igual no app, no terminal e nos testes.
- **Preparar tudo numa thread.** O Python roda uma de cada vez, e criar classes do Qt fora da thread principal é pedir problema.
- **Uma tela de abertura.** Esconde a demora em vez de tirá-la.

## Consequências

Com 6 mil medições, antes e depois, neste computador de teste:

| | Antes | Depois |
|---|---|---|
| Abrir o app instalado | 1,04 s | 0,85 s |
| `ispbench --version`, instalado | 0,80 s | 0,38 s |
| Abrir o Histórico pela primeira vez | 340 ms | menos de 100 ms |
| Cada letra na busca do Histórico | 220 ms | menos de 1 ms, e a lista 0,1 s depois |
| Maior parada enquanto o mapa recalcula | 150 ms | 30 ms |

- Um erro de importação aparece no primeiro uso, e não ao abrir. Um teste lê todos os módulos e confere que nada ficou para trás.
- Um módulo que só existe para causar um efeito ao ser importado precisa entrar na lista de exceções.
