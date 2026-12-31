# 7. Empacotamento e distribuição

## 7.1 O que "instalar pelo apt" significa na prática

Existem três caminhos, e eles servem a momentos diferentes do projeto:

| Caminho | Como o usuário instala | Esforço | Quando |
|---|---|---|---|
| **Repositório APT próprio** | adiciona o repositório uma vez (ou instala um `.deb` baixado do site, que já configura o repositório) e depois `sudo apt install ispbench`; atualizações chegam pelo `apt upgrade` normal | médio, fica sob seu controle | **1.0** |
| PPA no Launchpad | `sudo add-apt-repository ppa:...` e `apt install` | médio; o Launchpad compila a partir do código-fonte, sem internet, então só funciona onde o PySide6 está no repositório da distribuição (Ubuntu 26.04 em diante) | opcional, depois da 1.0 |
| **Debian oficial** | `sudo apt install ispbench` direto, sem configurar nada; chega ao Ubuntu automaticamente | alto: empacotamento nos padrões do Debian, um patrocinador (Debian Developer) e revisão | objetivo de longo prazo |

Ou seja: `apt install ispbench` funcionando numa instalação limpa, sem passo extra, só acontece com o app dentro do Debian. O plano faz a 1.0 com repositório próprio e escreve o código desde já dentro das regras do Debian, para essa porta ficar aberta.

**PySide6 nos repositórios:** existe no Debian 13 (6.8) e no Ubuntu 26.04 LTS (6.10), mas **não no Ubuntu 24.04 LTS**, que é a base do seu Pop!_OS 24.04. Por isso o `.deb` da 1.0 leva o Python e o Qt dentro do pacote.

## 7.2 Linux: o pacote `.deb` da 1.0

**Construção**

1. **PyInstaller** (modo pasta) gera o app com Python, Qt e dependências embutidos (`packaging/build.sh`). O build é feito no Ubuntu 22.04 (glibc 2.35), a mais antiga que as rodas do PySide6 6.12 aceitam; assim o mesmo pacote roda em Debian 12 e 13 e em Ubuntu 22.04, 24.04 e 26.04. O Python vem do `uv` (build independente da distribuição).
2. **`dpkg-deb`** monta o `.deb` a partir dessa pasta (`packaging/linux/deb.py`, no mesmo formato do SH-Analyzer). Nenhuma ferramenta extra: `dpkg-deb` vem em qualquer Debian ou Ubuntu.
3. Arquiteturas: `amd64` na 1.0; `arm64` depois (Raspberry Pi como medidor 24 horas).

Na Fase 1 o `pyside6-deploy` (baseado em Nuitka) foi testado e não funciona com o Python 3.15; ficou o PyInstaller ([ADR 0009](../adr/0009-pyinstaller.md)).

**Conteúdo do pacote**

| Caminho | O quê |
|---|---|
| `/opt/ispbench/` | o app empacotado |
| `/usr/bin/ispbench` e `/usr/bin/ispbench-gui` | scripts que chamam os executáveis em `/opt/ispbench` |
| `/usr/share/keyrings/ispbench.gpg` e `/etc/apt/sources.list.d/ispbench.sources` | a chave e a fonte do repositório APT, para as atualizações virem pelo sistema |
| `/usr/share/applications/io.github.canela_san.ISPBench.desktop` | entrada no menu |
| `/usr/share/metainfo/io.github.canela_san.ISPBench.metainfo.xml` | AppStream: descrição, capturas, notas de versão |
| `/usr/share/icons/hicolor/*/apps/` | ícones |
| `/usr/share/man/man1/ispbench.1.gz` | manual da linha de comando |
| completações de bash, zsh e fish | escritas pelo próprio programa: `ispbench completion bash` |

**Dependências declaradas:** as bibliotecas de sistema que o PyInstaller deixa de fora de propósito (OpenGL, EGL, xcb, Wayland, `libfontconfig1` e `libxcb-cursor0`, que o Qt 6.5+ exige e que costuma faltar). Recomendadas: `iw` (dados do Wi-Fi) e `mtr-tiny` (rotas). Sugeridas: `iperf3`.

**Repositório APT**

- Gerado com `apt-ftparchive` (`packaging/linux/apt_repo.py`) a cada release publicada e publicado na raiz do GitHub Pages do projeto (grátis). Guarda as três últimas versões. Quando o site da documentação existir, os dois saem no mesmo Pages.
- Assinado com uma chave GPG só para isso, guardada nos *secrets* do GitHub.
- Configuração moderna: arquivo `.sources` (formato deb822) com `Signed-By:` apontando para o chaveiro do projeto. Nada de `apt-key`, que está obsoleto.
- Para o leigo: um `.deb` para baixar no site e abrir com dois cliques (abre na loja de aplicativos do sistema). Ele instala o app **e** o repositório, como o Chrome e o VS Code fazem, para as atualizações virem pelo sistema. A página de download diz isso claramente.
- Para quem usa terminal, quatro linhas na documentação, iguais às do SH-Analyzer:

```bash
sudo wget -qO /usr/share/keyrings/ispbench.gpg https://canela-san.github.io/isp-benchmark-suite/ispbench.gpg
sudo wget -qO /etc/apt/sources.list.d/ispbench.sources https://canela-san.github.io/isp-benchmark-suite/ispbench.sources
sudo apt update
sudo apt install ispbench
```

**Testes do pacote no CI:** instalar o `.deb` no sistema mais antigo e no mais novo que o app aceita (Ubuntu 22.04 e Debian 13), em contêineres limpos e ao mesmo tempo (`packaging/linux/check.sh`), rodar `ispbench --version`, `ispbench doctor` e abrir a interface em modo *offscreen*. Rodar o `lintian` e não ter erros.

## 7.3 Linux: caminho para o Debian oficial

O que precisa ser verdade para o app entrar no Debian:

- todas as dependências no Debian (a lista do [capítulo 5](05-arquitetura.md#55-dependências) foi escolhida para isso);
- nada embutido: o pacote oficial usa o Python e o PySide6 do sistema, com empacotamento `dh-python` e `pybuild-plugin-pyproject`;
- build e testes sem acesso à internet (os testes usam os adaptadores falsos e as respostas gravadas);
- licenças documentadas no formato DEP-5, página de manual, `lintian` sem avisos, testes `autopkgtest`.

Passos: preparar o diretório `debian/` num ramo próprio, publicar no mentors.debian.net, pedir patrocínio à equipe Python do Debian. Uma vez no Debian *testing*, o pacote entra no Ubuntu na versão seguinte.

**Flatpak (Flathub)** é um bônus que cobre Fedora, Arch, Mint e o resto, com o PySide6 vindo de uma base comum do Flathub. Fica para depois da 1.0.

## 7.4 Windows: Microsoft Store

Até a primeira versão na Store, e depois dela para quem não usa a Store, a release traz um instalador `.exe` comum, feito com o Inno Setup ([ADR 0014](../adr/0014-instalador-windows.md)).

**Conta.** Desde setembro de 2025 o [cadastro de desenvolvedor individual na Microsoft Store é gratuito](https://blogs.windows.com/windowsdeveloper/2025/09/10/free-developer-registration-for-individual-developers-on-microsoft-store/). A conta é criada no Partner Center, onde também se reserva o nome do app.

**Formato: MSIX.** A Store aceita MSIX ou instaladores MSI/EXE. MSIX é o recomendado: a [própria Store assina o pacote](https://learn.microsoft.com/en-us/windows/apps/publish/publish-your-app/msix/app-package-requirements), hospeda o arquivo e entrega as atualizações. Com MSI/EXE, você teria que comprar um certificado de assinatura de código, hospedar o instalador e cuidar das atualizações.

**Construção**

1. PyInstaller num runner Windows do GitHub Actions, com o *bootloader* compilado na hora ([ADR 0009](../adr/0009-pyinstaller.md)).
2. `packaging/windows/msix.py` escreve o `AppxManifest.xml`, gera os ícones e roda `makepri` e `makeappx pack`. São duas aplicações no mesmo pacote: a interface e a linha de comando (*alias* `ispbench.exe`).
3. A CI assina uma cópia com um certificado descartável, instala com `Add-AppxPackage`, roda pelos *aliases* e pelo Agendador de Tarefas, e remove (`test_msix.ps1`).
4. **Windows App Certification Kit (WACK)** rodando no CI, para pegar antes da Store os mesmos problemas que a certificação pegaria.

**O que vai no manifesto**

| Item | Para quê |
|---|---|
| `runFullTrust` | app desktop comum (Win32), com acesso normal à rede |
| `internetClient` | testes pela internet |
| `privateNetworkClientServer` | modo parceiro na rede local |
| `location` (capacidade de dispositivo) | dados do Wi-Fi no Windows 11 24H2 em diante |
| `AppExecutionAlias` (`ispbench.exe`) | linha de comando no PATH e execução pelo Agendador de Tarefas |
| regras de firewall (`desktop2:FirewallRules`) | o modo servidor de teste não dispara o aviso do firewall |
| imagens em várias escalas | ícone no menu Iniciar, na barra de tarefas e na Store |

**Requisitos da Store que já estão no plano**

- Política de privacidade com URL pública (`PRIVACY.md`, publicada no site da documentação).
- Classificação etária (questionário IARC).
- Página da loja em português e inglês, com capturas de tela e descrição.
- Nada que exija administrador: ICMP via `IcmpSendEcho2`, Wi-Fi via WlanAPI e agendamento no nível do usuário.

**Publicação automática:** a CLI oficial da Microsoft Store (`msstore`) envia o MSIX ao Partner Center a partir do fluxo de lançamento. Apps da Store também ficam disponíveis pelo `winget install` sem trabalho extra.

**Antes da versão pública:** a Store permite publicar para um grupo restrito (voo de pacote, *package flight*). Assim dá para testar com conhecidos antes de abrir para todos.

## 7.5 Fluxo de lançamento

```mermaid
flowchart LR
    T["tag v1.2.0"] --> CI["testes Linux + Windows"]
    CI --> BL["build Linux<br/>PyInstaller + dpkg-deb"]
    CI --> BW["build Windows<br/>PyInstaller + MSIX"]
    BL --> SL["teste de instalação<br/>Ubuntu 22.04 e Debian 13"]
    BW --> SW["WACK + instalação<br/>em Windows limpo"]
    SL --> GH["GitHub Release<br/>.deb, MSIX, checksums, SBOM"]
    SW --> GH
    GH --> APT["repositório APT<br/>assinado"]
    GH --> MS["Partner Center<br/>(msstore)"]
    GH --> DOC["site da documentação"]
```

- A versão sai da tag; o CHANGELOG é gerado a partir dos commits (ver [engenharia](08-engenharia.md)).
- Cada release tem checksums SHA-256 e uma SBOM (lista de componentes) gerada automaticamente.
- Nada é publicado se algum teste de instalação falhar.

## 7.6 Sistemas suportados na 1.0

| Sistema | Versões | Como |
|---|---|---|
| Debian | 12 e 13 | `.deb` com Qt embutido |
| Ubuntu e derivados (Pop!_OS, Mint, Zorin) | 24.04 e 26.04 | `.deb` com Qt embutido |
| Windows | 10 (22H2) e 11 | Microsoft Store |
| Outras distribuições | — | linha de comando via `pipx`/`uv tool`; Flatpak depois da 1.0 |
