# Como contribuir

Obrigado pelo interesse. Este guia cobre o ambiente, as convenções e como gerar os pacotes.

## Ambiente

Só é preciso o [uv](https://docs.astral.sh/uv/). Ele baixa o Python certo (3.15) e cria o ambiente:

```bash
uv sync --all-extras
uv run ispbench --version
uv run ispbench-gui
```

No Linux, os testes da interface rodam sem tela (`QT_QPA_PLATFORM=offscreen`) e precisam das bibliotecas `libegl1 libgl1 libxkbcommon0 libfontconfig1 libdbus-1-3`.

## Verificações

`scripts/check.sh` roda tudo o que a CI roda, tudo ao mesmo tempo (cerca de 40 s). Só os testes: `uv run pytest -n 6`.

| Ferramenta | Para quê |
|---|---|
| `ruff format` e `ruff check` | formatação e lint |
| `typos` | erros de digitação no código (os textos em português ficam de fora) |
| `mypy` estrito, para Linux e para Windows | tipos |
| `pytest`, `pytest-qt`, `hypothesis` | testes |

Para rodar antes de cada commit: `uv tool install pre-commit && pre-commit install`.

## Convenções

- **Idioma:** código, nomes, comentários e docstrings em inglês; textos da interface, documentação e mensagens de commit em português do Brasil.
- **Commits:** [Conventional Commits](https://www.conventionalcommits.org/pt-br/) com prefixo em inglês e texto em português, por exemplo `feat(probes): sonda TCP para alvos que bloqueiam ping`.
- **Dados:** ausência é `None`/`NULL`, nunca 0. A unidade vai no nome do campo (`_ms`, `_mbps`). Horários em UTC.
- **Dados de teste:** só anonimizados, em `tests/fixtures/`. Medições reais nunca entram no Git (o `.gitignore` bloqueia).
- **Banco:** uma mudança de esquema é uma migração nova em `src/ispbench/storage/migrations/`; uma migração já lançada nunca muda.
- **Arquitetura:** o núcleo não importa Qt; a interface nunca mede. As razões estão em [`docs/adr/`](docs/adr/).
- **Textos e traduções:** escreva o texto em português dentro de `tr()` (ou `trn()` para plurais, `N_()` para rótulos guardados em dicionários). Depois rode `uv run python scripts/i18n.py --update` e preencha o inglês em `src/ispbench/data/locale/en.json`; o teste falha enquanto faltar alguma tradução ([ADR 0013](docs/adr/0013-traducoes-em-json.md)).
- **Interface:** a rede simulada mede sem internet. `ISPBENCH_SIMULATE=1 ISPBENCH_SIM_PRESET=weak-wifi uv run ispbench-gui` abre o app com um Wi-Fi fraco simulado; os outros problemas estão em `simnet.PRESETS`. `ISPBENCH_DATA_DIR` aponta para uma pasta de dados de teste.

## Pacotes

O mesmo script constrói o app empacotado no Linux e no Windows (no Git Bash) e o confere por dentro:

```bash
packaging/build.sh ../build                                   # PyInstaller → ../build/dist/ispbench
python3 packaging/linux/deb.py ../build/dist/ispbench ../deb  # o .deb
```

Para testar o `.deb` num sistema limpo:

```bash
docker run --rm -v "$PWD/packaging/linux:/p:ro" -v "$PWD/../deb:/deb:ro" debian:13 /p/test_in_container.sh deb /deb/ispbench_0.1.0_amd64.deb
```

Para rodar todas as conferências do `.deb` ao mesmo tempo, como a CI: `packaging/linux/check.sh NOVO.deb ANTIGO.deb`.

Os pacotes do Windows só saem no Windows: o MSIX da Store (`packaging/windows/msix.py`) e o instalador da release (`packaging/windows/setup.py`, com o [Inno Setup](https://jrsoftware.org/isinfo.php)). Quando o empacotamento muda e a cada release, a CI constrói, instala, roda e remove; o MSIX só entra nas releases.

## Lançar uma versão

1. Atualize `__version__` em `src/ispbench/__init__.py` (sempre três números) e o `CHANGELOG.md`. Só na hora de lançar: o site é montado a partir do `main` e mostra esse número.
2. CI verde no `main`.
3. Rode o workflow **Pacotes** à mão no `main` (`gh workflow run packages.yml`): só assim, ou numa tag, ele também monta e testa o pacote da Store. Espere passar.
4. Crie a tag anotada e envie: `git tag -a v0.2.0 -m "ISP Bench 0.2.0"` e `git push origin v0.2.0`.
5. O workflow **Pacotes** cria um rascunho de release com o `.deb`, o instalador do Windows e o `SHA256SUMS`. Revise e publique.
6. Publicar dispara o workflow **Repositório apt**, que assina e publica o repositório no GitHub Pages e confere a instalação em contêineres limpos.
7. Quando houver o cadastro na Microsoft Store, envie o `.msix` do artefato `store` do workflow da tag ([packaging/windows/STORE.md](packaging/windows/STORE.md)).
