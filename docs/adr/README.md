# Decisões de arquitetura

Cada arquivo registra uma decisão importante: o contexto, o que foi decidido, as alternativas e as consequências. Uma decisão mudada ganha um ADR novo, que substitui o antigo; o antigo fica, marcado como substituído.

| # | Decisão | Situação |
|---|---|---|
| [0001](0001-python-pyside6.md) | Python com PySide6 (Qt Widgets) | aceita |
| [0002](0002-sqlite.md) | SQLite como armazenamento único, fora do repositório | aceita |
| [0003](0003-medicao-em-processo-separado.md) | Medição sempre num processo separado da interface | aceita |
| [0004](0004-cloudflare-padrao.md) | Cloudflare como provedor padrão de velocidade | aceita |
| [0005](0005-repositorio-apt-proprio.md) | Repositório APT próprio na 1.0, Debian oficial depois | aceita |
| [0006](0006-msix-microsoft-store.md) | MSIX na Microsoft Store | aceita |
| [0007](0007-agendamento-pelo-sistema.md) | Agendamento pelo sistema operacional, sem processo residente | aceita, com a exceção do [0019](0019-vigia-de-quedas.md) |
| [0008](0008-python-recente.md) | Python 3.15 e dependências recentes, sem versões antigas | aceita |
| [0009](0009-pyinstaller.md) | PyInstaller para empacotar, em vez do `pyside6-deploy` | aceita |
| [0010](0010-icmp-proprio.md) | Ping com código próprio, sem `icmplib` nem o comando `ping` | aceita |
| [0011](0011-estatistica-sem-numpy.md) | Estatística em Python puro e gráficos em SVG, sem NumPy nem Matplotlib | aceita |
| [0012](0012-site-gerado-pelo-projeto.md) | Site gerado por um script do projeto, junto do repositório APT | aceita |
| [0013](0013-traducoes-em-json.md) | Traduções num catálogo JSON por idioma, com o texto em português como chave | aceita |
| [0014](0014-instalador-windows.md) | Instalador Inno Setup na release, além do MSIX da Store | aceita |
| [0015](0015-modo-parceiro.md) | Modo parceiro com protocolo próprio, código de pareamento e busca por UDP | aceita |
| [0016](0016-condicoes-da-medicao.md) | Cada medição guarda o computador, a placa e a rede; apagar passa pela lixeira | aceita |
| [0017](0017-varias-conexoes.md) | Um cenário guarda várias conexões, e o app escolhe por qual medir | aceita |
| [0018](0018-comodos-e-mapa-da-casa.md) | O cenário é a operadora numa casa, e o cômodo é um detalhe de cada medição | aceita |
| [0019](0019-vigia-de-quedas.md) | O vigia de quedas é um processo residente, pequeno e opcional | aceita |
| [0020](0020-nota-de-estabilidade.md) | Uma nota de estabilidade, metade média e metade pior item | aceita |
| [0021](0021-planta-estruturada.md) | A planta guarda a estrutura da casa, em milímetros | aceita |
| [0022](0022-tela-primeiro.md) | A tela vem primeiro, com milhares de medições | aceita |
| [0023](0023-simulacao-do-wifi.md) | O Wi-Fi da casa pode ser simulado, e a casa corrige a conta | aceita |
| [0024](0024-o-que-a-planta-nao-mostra.md) | As medições dizem o que a planta não mostra, e escolhem o lugar do roteador | aceita |
| [0025](0025-escolher-a-operadora.md) | Uma tela para escolher a operadora, com notas que dizem a própria dúvida | aceita |
| [0026](0026-acompanhar-qualquer-medicao.md) | Toda medição conta o que está fazendo, num arquivo ao lado da trava | aceita |
| [0027](0027-de-onde-a-1-0-parte.md) | A 1.0 parte dos dados da 0.9 | aceita |
| [0028](0028-ler-quando-precisa.md) | Os módulos são lidos quando precisam, e a tela se prepara no tempo livre | aceita |
| [0029](0029-arquivos-longe-da-janela.md) | Arquivos são feitos longe da janela, e só o desenho volta a ela | aceita |
