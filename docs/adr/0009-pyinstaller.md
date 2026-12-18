# 0009. PyInstaller para empacotar, em vez do `pyside6-deploy`

**Situação:** aceita (dezembro de 2026). Rever quando o `pyside6-deploy` suportar o Python 3.15.

## Contexto

O `.deb` e o MSIX levam o app com Python e Qt embutidos. O plano mandava comparar, no esqueleto da Fase 1, o PyInstaller com o `pyside6-deploy` (o empacotador oficial do Qt for Python, que compila com o Nuitka).

## O que o teste mostrou

| | PyInstaller 6.22.3 | `pyside6-deploy` (PySide6 6.12.1) |
|---|---|---|
| Python 3.15 | funciona | não funciona: ele fixa o Nuitka 4.1.1, que para com `AssertionError: math.integer` (o módulo novo do 3.15) |
| Tempo de construção | ~40 s | (não chegou a compilar) |
| Tamanho | ~145 MB a pasta, ~50 MB o `.deb` | — |
| Dois executáveis (interface e linha de comando) numa pasta | sim, com um `Analysis` e dois `EXE` | não: um executável por projeto |
| Mesmo processo no Linux e no Windows | sim | sim |

## Decisão

PyInstaller, em modo pasta, com dois executáveis (`ispbench` de console e `ispbench-gui` de janela) dividindo as mesmas bibliotecas (`packaging/pyinstaller/ispbench.spec`). O que os hooks juntam e o app não usa sai na construção (`trim.py`): plataformas sem janela, a rede do Qt, o tema GTK e formatos de imagem. A construção para se uma biblioteca que fica precisar de uma que saiu.

No Linux, a pilha gráfica e as bibliotecas básicas (X11, xcb, xkbcommon, Wayland, gbm, fontconfig, GLib, D-Bus, libstdc++) também saem e vêm do sistema, declaradas no `Depends` do `.deb`. Elas funcionam em par com bibliotecas que sempre vêm do sistema: a `libxkbcommon` do Ubuntu 22.04 dentro do pacote, ao lado da `libxkbcommon-x11` do Ubuntu 26.04, derrubava o app ao fechar. Como o pacote é construído na distribuição mais antiga atendida, todas as outras têm essas bibliotecas na mesma versão ou mais novas. O teste em contêiner roda `ldd` em cada biblioteca do pacote.

No Windows, o *bootloader* do PyInstaller é compilado na CI a partir do código-fonte: o pré-compilado é o que os antivírus mais marcam.

## Consequências

- A pasta tem cerca de 145 MB; o `.deb` comprimido, 50 MB.
- O app abre um pouco mais devagar do que um binário do Nuitka abriria, porque descompacta os módulos Python na primeira importação.
- `packaging/build.sh` confere o app empacotado por dentro (versão, `doctor`, migrações, janela) antes de gerar qualquer pacote.
