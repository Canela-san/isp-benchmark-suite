# 0013. Traduções num catálogo JSON por idioma, com o texto em português como chave

**Situação:** aceita (dezembro de 2026). Substitui o que o [capítulo 6.8 do plano](../plano/06-aplicativo.md#68-idiomas) previa (arquivos `.ts` do Qt e `gettext`).

## Contexto

O app sai em português do Brasil e inglês. Os textos não ficam só na interface. Os veredictos, a comparação, os avisos sobre as medições e o diagnóstico guiado são montados em `ispbench.analysis`, que não depende do Qt e também gera o relatório e a saída da linha de comando.

## Alternativas

- **Sistema do Qt (`.ts` e `.qm`):** só traduz o que passa pelo Qt. A análise teria de ganhar um segundo sistema, e o `lupdate` e o `lrelease` entram no processo de build.
- **`gettext` (`.po` e `.mo`):** serve para tudo, mas precisa compilar os `.mo`, e as ferramentas de extração não entendem os marcadores que os dicionários de rótulos usam.
- **Um catálogo JSON por idioma:** `src/ispbench/data/locale/en.json` liga cada texto em português ao texto traduzido. Funções pequenas em `ispbench.i18n` fazem a troca: `tr()`, `trn()` para plurais e `N_()` para marcar rótulos guardados em dicionários.

## Decisão

Catálogo JSON. O código é escrito em português, e o texto em português é a chave. Um texto sem tradução aparece em português, nunca vazio nem como identificador.

- `scripts/i18n.py` lê o código (pela árvore sintática do Python) e os rótulos de `thresholds.toml`, e confere o catálogo. Com `--update`, ele acrescenta os textos novos e remove os que o código não usa mais.
- `tests/unit/test_i18n.py` falha se faltar uma tradução, se sobrar uma, ou se um campo como `{n}` for diferente entre os dois idiomas.
- Números e datas seguem o idioma: `486,2 Mbps` e `17/12 às 22:14` em português, `486.2 Mbps` e `Dec 17, 22:14` em inglês (`ispbench.textfmt`).
- O relatório HTML e a linha de comando continuam em português por enquanto. O relatório é gerado com `i18n.using("pt_BR")`, para sair igual em qualquer idioma do app.

## Consequências

- Um idioma novo é um arquivo JSON, sem ferramenta de build. Tradutores podem trabalhar no Weblate, que lê JSON.
- Mudar um texto em português muda a chave: a tradução antiga sai do catálogo e o teste aponta o texto novo sem tradução. Para uma frase longa isso é o certo, porque a tradução antiga também estaria desatualizada.
- Só textos literais são encontrados. Um texto montado em tempo de execução precisa passar por `N_()` onde é escrito, ou o extrator não o vê.
