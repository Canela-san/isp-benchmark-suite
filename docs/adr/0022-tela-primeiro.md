# 0022. A tela vem primeiro, com milhares de medições

- **Situação:** aceita
- **Data:** 2026-12-31
- **Atualiza:** [0018](0018-comodos-e-mapa-da-casa.md) e [0021](0021-planta-estruturada.md)

## Contexto

Com poucas medições, o app era rápido. Com 6 mil, 2 mil delas na planta, abrir o Mapa prendia a janela por 8 segundos, sair da edição por 17 e abrir o Histórico por 7. Arrastar uma parede ficava em menos de 20 quadros por segundo mesmo sem medição nenhuma.

Três causas somavam:

- **A conta do mapa crescia com o quadrado.** Cada pedaço do chão ouvia todos os pontos, e o teste do próprio mapa repetia tudo tirando um ponto de cada vez.
- **Tudo era refeito a cada passo.** Mover uma cadeira redesenhava a casa inteira e procurava lugar para todos os textos. O Histórico criava uma célula de tela para cada número de cada medição, à vista ou não.
- **Python só roda uma linha de execução por vez.** Mesmo a conta que já saía da janela atrasava cada traço do desenho: uma imagem de 17 ms levava 270.

## Decisão

- **Cada lugar do mapa ouve os 8 pontos mais próximos,** pelo caminho que passa por portas e paredes. Os outros já quase não pesavam. Tirando um ponto por vez, o erro nunca aumentou, e em casas com muitos pontos caiu até um terço.
- **O chão da casa é guardado** enquanto as paredes não mudam: caminhos, cômodos e distâncias.
- **O que se move é desenhado; o resto é uma foto.** Ao puxar algo, `plan_edit.redrawn` diz o que muda. Só isso é refeito a cada passo, com os textos dos cômodos tocados.
- **O Histórico só escreve o que está à vista** (`gui/runs_model.py`), e ordena os valores, não as células.
- **As contas longas cedem a vez** (`calm.py`). Elas chamam `breathe()` a cada passo e esperam enquanto a janela tem o que fazer, por no máximo um quarto de segundo. No terminal, ninguém espera por nada.
- **Os testes contam trabalho, não tempo.** Quantas vezes a casa inteira foi desenhada, quantas células foram escritas, quantos pontos cada lugar ouviu. Um computador ocupado não reprova o teste, e uma conta que volte a crescer reprova.

## Alternativas

- **NumPy.** Resolveria a conta do mapa, e aumentaria bastante o instalador. Também não ajudaria no desenho nem na tabela.
- **Outro processo para o mapa.** Tira a disputa pelo Python, mas a planta e os pontos teriam de ser copiados a cada mudança, e um segundo processo com o app dentro pesa na memória de um computador simples.
- **Juntar os pontos próximos em um só na tela.** Esconde o que a pessoa mediu. Os pontos ficam, só que menores quando são muitos.

## Consequências

- Com 6 mil medições, num notebook comum: arrastar um móvel leva 6 ms por quadro e uma parede, 20. Sair da edição devolve a janela em 28 ms, e o mapa aparece em menos de 0,3 s.
- O erro típico que o mapa informa pode mudar um pouco em relação à 0.8.0, para melhor.
- Uma conta nova que demore precisa chamar `breathe()`. Sem isso, ela funciona, mas a janela engasga enquanto ela roda.
- **Em 1º de janeiro de 2027,** uma bateria com 6 mil medições achou três pontos em que a regra não valia. As listas vinham do banco linha por linha, e a cada linha a janela disputava o Python com a conta ao lado: agora vêm numa resposta só (`storage/whole_list.py`). A Análise não chamava `breathe()` em lugar nenhum, e seguia por até 345 ms sem ceder a vez; o maior trecho passou a 48 ms. E a conta passou a devolver o Python em 0,2 ms, e não em 1. Com uma análise rodando sem parar, o Início se refaz em 0,3 s depois de uma medição nova. Antes, levava mais de 1 s.
- O banco passa para a versão 8, que inclui um índice das medições feitas em cada planta.
