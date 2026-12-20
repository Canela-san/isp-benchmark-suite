# Novidades

Todas as mudanças relevantes, da mais nova para a mais antiga. O formato segue o [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/) e as versões seguem o [SemVer](https://semver.org/lang/pt-BR/).

## [Não lançado]

## [0.2.0] - 2026-12-20

A medição de verdade, a análise e o aplicativo completo: o ISP Bench mede a internet, compara cenários, diz onde está o problema e gera relatórios, pela janela ou pela linha de comando.

### Adicionado

- O aplicativo de verdade: assistente de primeiro uso, telas Início, Medindo, Resultado, Cenários, Histórico, Comparar e Configurações. A janela mede chamando a linha de comando num processo separado, pode ser fechada no meio de uma medição e cancela sem perder o que já foi medido.
- Diagnóstico guiado: o botão **Está lento agora?** mede por cerca de um minuto e diz se o problema é o Wi-Fi, a rede local, o cabo, a operadora, o bufferbloat, o DNS, outro programa usando a internet ou a velocidade abaixo do plano, com o que fazer em cada caso.
- Interface em português e inglês, com números e datas no formato de cada idioma. O relatório e a linha de comando seguem em português.
- Gráficos da semana hora a hora, dos últimos 7 dias com a linha do plano, da latência e da velocidade de cada medição e dos pontos de cada cenário na comparação, todos com "Ver como tabela".
- Configurações: idioma, tema, provedor do teste de velocidade (o NDT7 do M-Lab só com consentimento), backup e importação, verificação do computador e "apagar todos os meus dados", que também apaga as cópias de segurança das atualizações do banco.
- Uma janela só: abrir o app de novo traz a janela que já está aberta.
- Ícones Lucide (licença ISC).
- Instalador para Windows 10 e 11 (`ispbench-windows-x64-setup.exe`): instala só para o seu usuário, sem pedir administrador, com atalho no menu Iniciar, o comando `ispbench` no terminal e desinstalador. As versões novas se instalam por cima.

- `ispbench run`: mede latência, perda, jitter, velocidade, latência sob carga (bufferbloat), DNS, abertura de sites e rota, nos perfis Rápido, Padrão e Estabilidade. Ping sem administrador no Linux e no Windows, com TCP quando o ping não está disponível.
- Contexto de cada medição: cabo ou Wi-Fi, padrão, banda, canal e sinal do Wi-Fi, VPN, tráfego de outros programas, IPv6, CGNAT, NAT duplo e tipo de NAT para jogos. O nome da rede Wi-Fi fica numa tabela separada e nunca é exportado; o IP público nunca é gravado.
- Quedas detectadas e observações quando algo pode ter afetado a medição (VPN, banda errada, tráfego de fundo, ping limitado pelo destino).
- Teste de velocidade da Cloudflare e, só com consentimento, o NDT7 do M-Lab.
- `ispbench history`, `show`, `verdict`, `compare` e `report`: veredictos por uso (navegação, vídeo, chamadas, jogos, trabalho remoto), nota de chamada, comparação com intervalo de confiança e por período do dia, indicadores no estilo da Anatel e relatório HTML.
- `ispbench export` e `import`: arquivo `.ispbench` para backup e troca, CSV no formato do Excel brasileiro ou internacional e JSON com esquema publicado. Arquivos adulterados são recusados inteiros.
- `ispbench scenario add`, `show`, `edit`, `archive` e `remove`.
- Site do projeto com a página de metodologia, em https://canela-san.github.io/isp-benchmark-suite/.

### Mudado

- Identidade visual nova: ícone amarelo com uma linha de pontos, versão simplificada para 16 e 24 px.
- O aplicativo, o site e o relatório usam a fonte Instrument Sans (licença OFL), que vai junto no pacote e no próprio arquivo do relatório. As cores do aplicativo seguem a identidade, nos temas claro e escuro.
- Banner novo no README e imagem de prévia para links do GitHub e do site, em `assets/brand/`.
- O perfil Rápido também mede o DNS e a abertura de sites, para o diagnóstico guiado.
- Os veredictos dizem "de manhã" em vez de "à manhã".
- A release não traz mais o `.msix`: ele só instala pela Microsoft Store e fica guardado para o envio à loja.

## [0.1.0] - 2026-12-18

A base do aplicativo: instala, abre, verifica o computador e importa as medições da ferramenta antiga. O teste de internet chega na próxima versão.

### Adicionado

- Base do novo ISP Bench em Python 3.15, com PySide6 6.12.
- Banco SQLite com o esquema completo da versão 1 (cenários, medições, latência, velocidade, rotas, eventos, campanhas e alvos), migrações automáticas e backup antes de migrar.
- `ispbench import-legacy`: importa as medições do `net_analyzer.sh` sem IP, coordenadas, nome da máquina nem distância até o servidor. Falhas continuam falhas: alvo sem resposta não vira 0 ms e speedtest vazio não vira 0 Mbps. Importar de novo só acrescenta as medições novas.
- `ispbench doctor`: verifica pasta de dados, SQLite, ping sem administrador, ferramentas de Wi-Fi e de rota, agendador e a forma de instalação.
- `ispbench scenario list`.
- Janela do aplicativo com tema claro e escuro, mostrando a verificação do computador.
- Pacote `.deb` para Debian 12 e 13 e Ubuntu 22.04, 24.04 e 26.04, com repositório APT assinado, e MSIX da Microsoft Store com a linha de comando pelo *alias* `ispbench.exe`, construídos e testados pela CI.

### Mudado

- A ferramenta antiga (`net_analyzer.sh` e `analise_redes.py`) foi para `legacy/`; o estado dela está na tag `legacy-bash`.

### Removido

- Os dados de medição (`datasets/` e `relatórios/`) saíram de todo o histórico do Git, porque tinham IP público, coordenadas e o nome da máquina.

[Não lançado]: https://github.com/Canela-san/isp-benchmark-suite/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/Canela-san/isp-benchmark-suite/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/Canela-san/isp-benchmark-suite/releases/tag/v0.1.0
