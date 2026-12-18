# 0001. Python com PySide6 (Qt Widgets)

**Situação:** aceita (dezembro de 2026)

## Contexto

O app precisa de uma interface de desktop bonita para Linux e Windows, instalável pelo `apt` e pela Microsoft Store. O código antigo é Bash e Python. A medição usa sockets, ICMP, DNS e HTTP, e a análise usa estatística.

## Decisão

Python com PySide6 e Qt Widgets, com tema próprio em QSS e gráficos com `pyqtgraph` (a partir da Fase 4).

## Alternativas

- **PyQt6:** mesma API, mas GPL; o app distribuído teria de ser GPL.
- **Flet (Flutter):** visual moderno, mas empacotar para `apt` é difícil e o suporte a desktop é menos maduro.
- **GTK4/libadwaita:** o mais nativo no GNOME, mas o Windows e a Store dão muito trabalho.
- **Tauri ou Electron:** interface web; duas linguagens, e o motor de medição ficaria num processo Python à parte.
- **QML (Qt Quick):** animações mais ricas, mas mais difícil de depurar em Python, e o `pyqtgraph` só funciona com Widgets.

## Consequências

- Uma linguagem só, do motor à interface; contribuidores Python entram rápido.
- PySide6 é LGPL: o app continua MIT, e o pacote leva o Qt como biblioteca trocável.
- O pacote fica grande (~55 MB o `.deb`), porque leva Python e Qt.
- O núcleo (`domain`, `storage`, medição, análise) não importa Qt; a linha de comando funciona sem a interface.
