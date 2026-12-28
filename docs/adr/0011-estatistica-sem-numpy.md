# 0011. Estatística em Python puro e gráficos do relatório em SVG, sem NumPy nem Matplotlib

**Situação:** aceita (dezembro de 2026).

## Contexto

A análise precisa de percentis, mediana, jitter, bootstrap da diferença de medianas e alguns gráficos no relatório HTML. NumPy e Matplotlib fariam isso, mas somam dezenas de MB ao pacote, que já leva o Qt.

## Decisão

- Estatística em Python puro (`src/ispbench/analysis/`). Os volumes são pequenos: uma medição tem alguns milhares de sondas, e uma comparação tem dezenas de medições. O bootstrap de 2.000 reamostras de 60 medições leva milissegundos. (Desde a 0.6.0, o intervalo vem do teste t sobre as medianas diárias, ainda mais leve.)
- Gráficos do relatório gerados como SVG pelo próprio app (`src/ispbench/reports/charts.py`): o relatório continua um arquivo só, sem nada carregado de fora, imprime bem e não depende de bibliotecas de gráfico.
- Os gráficos do app (Fase 4) usam o próprio Qt.

## Consequências

- O pacote não cresce com a análise.
- Se um dia a análise precisar de algo pesado (regressão, séries temporais longas), este ADR é revisto.
