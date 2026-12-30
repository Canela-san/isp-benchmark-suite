# 0021. A planta guarda a estrutura da casa, em milímetros

- **Situação:** aceita
- **Data:** 2026-12-30
- **Atualiza:** [0018](0018-comodos-e-mapa-da-casa.md)

## Contexto

A primeira planta era uma lista de riscos soltos, em metros com duas casas, presos a uma grade de 25 cm. Servia para rabiscar, e só. Não dava para dizer que uma parede tem 3,543 m, nem para corrigir uma medida sem apagar e refazer. Uma porta era um risco perto de outro risco, e uma casa de dois andares virava dois desenhos lado a lado, com os sinais misturados.

No mapa, toda parede valia o mesmo, do gesso à laje, e só dava para olhar: o app não dizia onde medir, o que mudou, nem o que fazer.

## Decisão

- **O desenho guarda a estrutura.** Os cantos são divididos entre as paredes, e cada porta ou janela pertence a uma parede. Mover um canto move tudo o que está preso a ele, e um cômodo fechado continua fechado.
- **Milímetros inteiros.** 3,543 m é 3543, no arquivo e na conta. O que foi digitado nunca é corrigido pela grade nem pelo ímã.
- **Editar é trocar uma planta por outra.** Cada operação é uma função em `domain/plan_edit.py` que recebe um andar e devolve outro, sem tela. Desfazer é voltar à anterior, e os testes sorteiam milhares de edições.
- **As plantas antigas são convertidas ao abrir,** e gravadas no formato novo só quando mudam. A trena delas continua medindo pelo meio da parede, para os números serem os de antes. Nas novas, a medida é por dentro, como numa trena de verdade.
- **O material muda o quanto uma parede separa dois pontos,** e nunca o número medido. Os pesos vêm de uma tabela de instaladores, e uma casa não é uma tabela: o app tira cada ponto, prevê pelos outros e só usa os materiais quando eles não pioram o acerto.
- **Uma estimativa, e só uma: o roteador em outro lugar.** O 0018 recusou prever o sinal a partir do roteador, porque mostraria um número que ninguém mediu. Isso continua valendo para o mapa. A estimativa é uma tela à parte, calculada com os pontos daquela casa, testada neles mesmos e escondida quando erra mais de 6 dB. Ela traz escrito que é estimativa e quanto errou.
- **A imagem de fundo não sai do computador.** O app regrava só os pixels, sem os dados escondidos da foto, numa tabela que nenhuma exportação lê.
- **Continua sem dependência nova:** `QPainter` para o desenho e Python puro para as contas.

## Alternativas

- **Usar a cena do Qt (`QGraphicsScene`).** Traz seleção e zoom prontos, mas espalha o estado da planta pelos itens da tela, e as regras da casa (cantos, portas presas) teriam de ser refeitas por cima.
- **Guardar em metros com três casas.** Uma conta com vírgula muda o último dígito, e "3,543" viraria "3,5429999".
- **Prender os textos ao desenho.** Mais simples, e foi o que encheu a tela. Cada texto agora disputa o seu lugar, por ordem de importância, e o que não cabe é contado em vez de cobrir outro.
- **Ler PDF e DWG da planta do imóvel.** Pedem módulos que o app não traz, por uma função que se usa uma vez. Uma imagem com a escala acertada resolve.

## Consequências

- O banco passa para a versão 7: o andar de cada medição (`run.floor`) e a imagem de fundo (`floor_plan_image`).
- Um arquivo `.ispbench` com uma planta nova só abre nesta versão ou nas próximas. Os antigos continuam abrindo.
- A estimativa do roteador foi conferida numa casa de verdade, com 11 pontos: errou 3 dB na maioria e 17 dB no pior. É pouco para uma regra, e por isso cada casa passa pelo próprio teste.
