# 0020. Uma nota de estabilidade, metade média e metade pior item

- **Situação:** aceita
- **Data:** 2026-12-30

## Contexto

Quem compara dois cômodos, dois meios ou duas operadoras quer saber se dá para contar com a conexão. A resposta estava espalhada em perda, jitter, p95, microcortes e constância do download: cinco números, cada um na sua unidade, e ninguém deveria precisar saber o que é jitter para escolher onde pôr a mesa de trabalho.

Também faltava dizer quando o problema é o cabo. Uma porta que cai de gigabit para 100 Mbps tem um defeito físico, e nenhum número de velocidade conta isso sozinho.

## Decisão

- **Uma nota de 0 a 100 por medição,** com o nome do que pesou ao lado. Cada item vira uma nota por uma escala fixa, escrita na [metodologia](../metodologia.md#estabilidade).
- **Metade da nota é a média dos itens e metade é o pior deles.** Uma chamada cai com 3% de perda, mesmo com o resto perfeito.
- **A porta do cabo entra quando caiu,** e não soma nada quando está bem: uma conexão por Wi-Fi não pode perder pontos por não ter cabo.
- **A nota é calculada ao mostrar, nunca gravada.** Se um limite mudar, as medições antigas e as novas mudam juntas e continuam comparáveis.
- **O lado de uma comparação vale a média dos dias,** e não a mediana: o que estraga uma conexão é raro, e a mediana esconderia.

## Alternativas

- **Só a média dos itens.** Fácil de explicar, mas uma conexão com 5% de perda e o resto perfeito tiraria 80, "estável".
- **Só o pior item.** Trata igual quem tem um problema e quem tem quatro.
- **A nota de chamada (MOS), que já existe.** É feita para voz: ignora os microcortes, a constância do download e o cabo.
- **Comparar cada conexão com as outras do banco.** A nota de hoje mudaria quando alguém medisse outra casa.

## Consequências

- As escalas são uma escolha, não uma medida. Por isso cada item aparece ao lado da nota, com o seu número.
- Uma medição sem perda nem jitter não tem nota, em vez de ganhar uma pela metade.
- Nas medições curtas do mapa, que não medem perda, a nota usa o que há: jitter, picos e constância.
