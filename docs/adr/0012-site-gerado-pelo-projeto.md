# 0012. Site gerado por um script do próprio projeto, junto do repositório APT

**Situação:** aceita (dezembro de 2026).

## Contexto

O site precisa de uma página inicial, da página de metodologia (escrita em `docs/metodologia.md`) e do JSON Schema das medições exportadas. O GitHub Pages do projeto já serve o repositório APT, e um Pages só publica um conjunto de arquivos por vez.

## Alternativas

- **Um gerador de sites (MkDocs, Hugo):** mais recursos do que o site precisa, outra ferramenta e outro tema para manter dentro da identidade visual.
- **Um script do projeto:** Jinja2 (que o app já usa no relatório) e o pacote `markdown`, num grupo de dependências separado (`site`).

## Decisão

`site/build.py` gera o site em cima da pasta do repositório APT. O workflow `apt.yml` monta os dois juntos e publica a cada release e a cada mudança do site no `main`. O site não carrega nada de outros servidores: nada de fontes, scripts ou contadores de terceiros.

## Consequências

- Uma mudança no site republica também o repositório APT, assinado de novo com a mesma chave.
- Páginas novas são templates em `site/templates/`.
