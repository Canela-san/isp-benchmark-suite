# 0005. Repositório APT próprio na 1.0, Debian oficial depois

**Situação:** aceita (dezembro de 2026)

## Contexto

O app deve ser instalável com `apt install`. O PySide6 não está no Ubuntu 24.04 (base do Pop!_OS 24.04), então um pacote que dependa do Python e do Qt do sistema não serve à 1.0. Entrar no Debian oficial exige patrocinador e revisão.

## Decisão

- O `.deb` leva o app com Python e Qt em `/opt/ispbench` (a pilha gráfica e as bibliotecas básicas vêm do sistema, [0009](0009-pyinstaller.md)), montado com `dpkg-deb` por `packaging/linux/deb.py` e construído no Ubuntu 22.04, a glibc mais antiga atendida.
- Um repositório APT assinado, montado com `apt-ftparchive` por `packaging/linux/apt_repo.py` e publicado na raiz do GitHub Pages do projeto. A chave de assinatura fica no secret `APT_GPG_KEY`; a pública, em `packaging/linux/apt/ispbench.asc`.
- O `.deb` instala também a chave e o arquivo `.sources` (deb822): quem instala um `.deb` baixado recebe as atualizações pelo sistema.
- A instalação é a mesma do SH-Analyzer: baixar a chave e o `.sources` com `wget`, `apt update`, `apt install ispbench`.

## Alternativas

- **nfpm, aptly ou reprepro:** funcionam, mas são mais uma ferramenta a instalar; `dpkg-deb` e `apt-ftparchive` já vêm em qualquer Debian ou Ubuntu.
- **PPA no Launchpad:** compila sem internet, então só funciona onde o PySide6 está na distribuição.
- **Flatpak:** cobre outras distribuições, mas não é `apt`; fica para depois da 1.0.

## Consequências

- Um só pacote para Debian 12 e 13 e Ubuntu 22.04 a 26.04, testado em contêineres limpos a cada mudança.
- O pacote é grande e as bibliotecas embutidas não recebem as correções de segurança da distribuição; cada lançamento as atualiza.
- O código segue as regras do Debian (dependências disponíveis, nada que exija internet nos testes) para a entrada no Debian oficial continuar possível.
