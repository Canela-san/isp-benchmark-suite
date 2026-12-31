# 0018. O cenário é a operadora numa casa, e o cômodo é um detalhe de cada medição

- **Situação:** aceita; o desenho da planta mudou no [0021](0021-planta-estruturada.md)
- **Data:** 2026-12-27

## Contexto

O cômodo ficava no título do cenário ("Claro 500 Mega · Escritório"). Para comparar o quarto com a sala, era preciso criar um cenário para cada um, repetir a operadora e o plano, e trocar o cenário ativo a cada mudança de lugar. Quem anda pela casa com o notebook pensa de outro jeito: a internet é a mesma, só o lugar mudou. Um cenário novo só faz sentido em outra casa ou com outra operadora.

Faltava também a pergunta que vem logo depois: em que lugares da casa o Wi-Fi é bom? Uma lista de cômodos não mostra que o problema é a parede entre eles.

## Decisão

- **O cômodo é da medição** (`run.room`), um texto livre. O app oferece os nomes já usados no cenário e trata "quarto" e "Quarto" como o mesmo. Ele pode ser dito antes de medir ou corrigido depois, em várias medições de uma vez.
- **A planta é um desenho em metros** (`floor_plan`): paredes, portas, nomes dos cômodos e roteador, num JSON. Cenários da mesma casa podem dividir uma planta, para comparar duas operadoras no mesmo lugar.
- **O ponto é da medição** (`run.spot_x`, `run.spot_y`, `run.plan_id`). Uma medição que só diz o cômodo também entra no mapa, no nome dele na planta.
- **Só o Wi-Fi tem cômodo nas contas.** O cabo é igual na casa toda. A medição por cabo guarda o cômodo que a pessoa anotou, e o filtro a encontra por ele, mas ela não entra no mapa nem em comparação entre cômodos (`homemap.places`, `services.room_sides` e `Table.groups`).
- **Um perfil curto, a varredura** (`sweep`), de cerca de 20 segundos: 5 s de latência e 5 s de velocidade em cada sentido, com o sinal do Wi-Fi lido o tempo todo. Mapear uma casa pede dezenas de pontos, e com o teste de 1 minuto ninguém termina.
- **O mapa é calculado pela distância andando, não em linha reta.** O caminho passa de graça pelas portas, e cada parede atravessada conta como 4 metros a mais. O valor de um lugar é a média dos pontos medidos, pesando menos os mais distantes. Longe de todos, a cor some: ali o app não sabe.
- **Sem dependência nova.** O cálculo é Python puro numa grade de 12,5 cm ou mais, e leva menos de 0,1 s numa casa grande.

## Alternativas

- **Carregar uma imagem da planta.** Pouca gente tem uma, e uma imagem não diz ao app onde estão as paredes. Rabiscar leva um ou dois minutos.
- **Prever o sinal a partir do roteador**, com um modelo de propagação. Pede o material das paredes e a potência do roteador, e mostraria um número que ninguém mediu.
- **Interpolar em linha reta.** Mais simples, mas pinta o quarto com a cor da sala do outro lado da parede, que é justamente o que se quer descobrir.
- **Um cenário por cômodo, agrupados por casa.** Mantém a repetição e a troca de cenário, que eram o problema.

## Consequências

- Uma média da casa toda depende de onde se mediu mais. Por isso o Início mostra os números do cômodo escolhido, e a comparação avisa quando os dois lados foram medidos em cômodos diferentes.
- A varredura tem sondas de menos para medir a perda, então ela fica vazia. O resto entra nos números do cenário como qualquer medição.
- O banco passa para a versão 4. A planta e os cômodos são coisas que a pessoa escreveu: na exportação, vão ou ficam junto com os títulos e as notas.
- Uma casa de dois andares precisa, por enquanto, de um desenho ao lado do outro na mesma planta.
