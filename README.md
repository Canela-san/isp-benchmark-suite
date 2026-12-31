<h1 align="center">
  <img src="assets/brand/banner.svg" width="100%" alt="ispbench: meça e compare a qualidade da sua internet.">
</h1>

<p align="center">
  <strong>ISP Bench</strong> mede a qualidade da sua internet ao longo do tempo e compara operadoras, planos e meios de conexão.
</p>

<p align="center">
  <a href="https://github.com/Canela-san/isp-benchmark-suite/actions/workflows/ci.yml"><img src="https://github.com/Canela-san/isp-benchmark-suite/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://github.com/Canela-san/isp-benchmark-suite/actions/workflows/packages.yml"><img src="https://github.com/Canela-san/isp-benchmark-suite/actions/workflows/packages.yml/badge.svg" alt="Pacotes"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licen%C3%A7a-MIT-blue" alt="Licença MIT"></a>
</p>

> **Em desenvolvimento.** O aplicativo já mede, sozinho se você quiser, analisa, compara, diagnostica e gera relatórios, em português e inglês. Site: [canela-san.github.io/isp-benchmark-suite](https://canela-san.github.io/isp-benchmark-suite/). O plano completo está em [`docs/plano/`](docs/plano/README.md).

## O que ele faz

- **Cenários com título e descrição.** "Claro · Casa" é um cenário; cada medição pertence a um, diz em que cômodo foi feita e pode ter notas próprias. Assim dá para comparar operadoras (Claro × Vivo), planos e cômodos.
- **Planta da casa de verdade:** desenhe com as medidas da trena, ao milímetro, com zoom, portas, janelas, móveis, andares e, se quiser, a planta do imóvel ao fundo. Dá para rabiscar e acertar depois.
- **Mapa que ajuda a decidir:** meça em cada lugar e veja onde dá para chamada, 4K e jogo, qual é o pior canto e por quê, o que mudou depois de mexer no roteador e uma estimativa de como ficaria com ele em outro lugar.
- **Canais e mesh:** quais canais estão cheios em volta, se vale trocar o seu e quanto a conexão para ao passar de um aparelho para outro.
- **Cabo e cada Wi-Fi no mesmo cenário,** descobertos sozinhos e com os números separados. Com o cabo e o Wi-Fi ligados ao mesmo tempo, o app mede por um, depois pelo outro, e mostra quanto se perde.
- **Medição honesta:** latência com a rede parada e durante o download, rajadas de perda, quedas, DNS e velocidade, separando o trecho até o roteador, até a operadora e até a internet. Falha fica registrada como falha, nunca como zero.
- **Veredictos por uso:** navegação, vídeo em 4K, chamadas, jogos e trabalho remoto, de ótimo a ruim, dizendo o que pesou.
- **Está lento agora?** Um teste de um minuto diz se o problema é o Wi-Fi, o cabo, a operadora, o DNS ou outro programa usando a internet, e o que fazer.
- **Em que condições foi medido:** cada medição guarda o computador, a placa de rede, o roteador e o estado do Wi-Fi. Dá para filtrar e comparar por eles, e o app avisa quando a conexão de um cenário mudou.
- **Histórico que se arruma:** etiquetas, favoritos e colunas à escolha; apagar com desfazer e lixeira, desconsiderar uma medição ruim ou passá-la para outro cenário.
- **Campanhas:** o computador mede sozinho em horários marcados, por uma semana ou um mês, mesmo com o app fechado, e um mapa mostra o que foi medido e o que falta.
- **Vigia de quedas:** opcional, olha a internet a cada segundo com o app fechado e anota cada queda, quanto durou e se foi a operadora ou a rede de casa. É o que responde "quanto tempo a internet ficou no ar este mês?".
- **Microcortes e serviços:** acha os cortes de um décimo de segundo que travam chamadas e jogos, e mostra se o YouTube, o WhatsApp e o que você mais usa atendem de perto ou de longe.
- **Eventos:** anote "Troquei o roteador" e veja nos gráficos, e em números, como a internet era antes e como ficou depois.
- **Rede local:** mede o Wi-Fi contra outro computador da casa, sem a operadora no meio, e compara Wi-Fi 5, Wi-Fi 6E e cabo em rodadas alternadas.
- **DNS lento, sem precisar saber o que é DNS:** cada medição confere se ele atrasa a abertura dos sites. Quando atrasa, o app avisa, compara com os públicos e ensina a trocar.
- **Ferramentas:** qual DNS é mais rápido na sua conexão, se um site está no ar, o caminho até um servidor e o ping ao vivo.
- **Análise sem misturar as coisas:** uma aba para uma conexão sozinha, outra para comparar operadoras, outra para cabo e Wi-Fi e outra para os cômodos. Latência, download e upload ao longo do dia, com até seis linhas no mesmo gráfico, e dezesseis tipos de gráfico para ajustar, filtrar e guardar. A conclusão sai em palavras, com margem de erro, e só quando há dados para isso.
- **Estabilidade em uma nota:** de 0 a 100, a partir de perda, jitter, picos, microcortes e constância. Serve para comparar cômodos, meios e operadoras.
- **O cabo que cai para 100 Mbps:** o app percebe quando a porta deixa de ser gigabit, diz desde quando e o que fazer.
- **Leve para onde quiser:** PDF, imagem, planilha ou uma página que abre em qualquer navegador.
- **Relatório HTML** para guardar ou anexar numa reclamação, com indicadores no estilo da Anatel. Como cada número é calculado está na [metodologia](docs/metodologia.md).
- **[Privacidade](docs/privacidade.md):** os dados ficam no seu computador. IP público e coordenadas não são guardados; o nome da rede Wi-Fi nunca é exportado. Sem telemetria.

## Instalar

**Linux (Debian 12 e 13, Ubuntu 22.04, 24.04 e 26.04, Pop!_OS, Mint).** A partir da primeira versão publicada, num terminal:

```bash
sudo wget -qO /usr/share/keyrings/ispbench.gpg https://canela-san.github.io/isp-benchmark-suite/ispbench.gpg
sudo wget -qO /etc/apt/sources.list.d/ispbench.sources https://canela-san.github.io/isp-benchmark-suite/ispbench.sources
sudo apt update
sudo apt install ispbench
```

Depois o ISP Bench aparece no menu de aplicativos, e as versões novas chegam pelo atualizador do sistema.

**Windows 10 e 11:** baixe o instalador [`ispbench-windows-x64-setup.exe`](https://github.com/Canela-san/isp-benchmark-suite/releases/latest/download/ispbench-windows-x64-setup.exe) e abra. Ele instala só para o seu usuário, sem pedir administrador. O instalador ainda não tem assinatura digital, então o Windows pode avisar que protegeu o computador: clique em **Mais informações** e depois em **Executar assim mesmo**. Para atualizar, baixe e abra a versão nova. A versão da Microsoft Store vem depois.

## Usar pela linha de comando

```bash
ispbench doctor                                    # verifica se este computador está pronto para medir
ispbench scenario add "Casa" --isp Claro --plan-down 500
ispbench run --profile standard                    # mede (cerca de 4 minutos)
ispbench run --via all                             # cabo e Wi-Fi ligados: mede por um e depois pelo outro
ispbench run --room Quarto                         # diz em que cômodo o computador está
ispbench room list                                 # os cômodos, do mais rápido ao mais lento
ispbench campaign add --template week              # mede sozinho, 5 vezes por dia, por uma semana
ispbench campaign add --at "a cada 30 min"         # o dia inteiro, de madrugada também
ispbench watch on                                  # vigia as quedas, mesmo com o app fechado
ispbench event add "Troquei o roteador"            # marca os gráficos, para comparar antes e depois
ispbench history                                   # as medições, da mais nova para a mais antiga
ispbench history --computer notebook               # só as de um computador (ou --adapter, --network)
ispbench delete 7f3a91c2                           # vai para a lixeira; ispbench trash restore traz de volta
ispbench verdict                                   # serve para vídeo, chamadas, jogos?
ispbench compare "Casa"                            # cabo ou Wi-Fi: qual é melhor, com margem de erro
ispbench compare "Casa" "Escritório"               # dois cenários
ispbench analyze operadoras --connection cabo      # os painéis da tela Análise, no terminal
ispbench analyze casa --days 30 --out casa.pdf     # ou em PDF, página, imagem, CSV e JSON
ispbench report relatorio.html                     # relatório para abrir em qualquer navegador
ispbench backup save tudo.ispbackup                # tudo num arquivo pequeno; volta com backup load
ispbench export dados.ispbench                     # para mandar a alguém; também .csv e .jsonl
ispbench serve                                     # no computador do cabo: vira o parceiro
ispbench run --profile lan --code 482913           # no outro: mede o Wi-Fi contra o parceiro
ispbench tool dns                                  # qual DNS é mais rápido aqui
ispbench tool channels                             # vale trocar o canal do Wi-Fi?
ispbench import-legacy Dataset_*.jsonl             # importa as medições do net_analyzer.sh
```

`ispbench run --simulate --db teste.db` mede uma rede simulada, sem internet, para experimentar.

## Desenvolver

Precisa só do [uv](https://docs.astral.sh/uv/); ele baixa o Python 3.15 sozinho.

```bash
git clone https://github.com/Canela-san/isp-benchmark-suite.git
cd isp-benchmark-suite
uv sync --all-extras
uv run ispbench-gui
```

`scripts/check.sh` roda as mesmas verificações da CI. Convenções e como gerar os pacotes estão em [CONTRIBUTING.md](CONTRIBUTING.md).

## Onde está cada coisa

| Pasta | O quê |
|---|---|
| `src/ispbench/` | o aplicativo: domínio, banco, sondas, medição, análise, relatórios, linha de comando e interface |
| `tests/` | testes; os dados de exemplo em `tests/fixtures/` são anonimizados |
| `packaging/` | PyInstaller, `.deb`, repositório APT e MSIX da Microsoft Store |
| `site/` | o site do projeto, gerado com `uv run --group site python site/build.py SAIDA` |
| `assets/brand/` | logo, banner, imagem de prévia e a fonte; `uv run --group brand python packaging/brand.py` redesenha tudo |
| `docs/metodologia.md`, `docs/privacidade.md` | como o app mede e o que ele guarda, as mesmas páginas do site |
| `docs/plano/` | avaliação do projeto antigo e plano completo da reestruturação |
| `docs/adr/` | decisões de arquitetura, uma por arquivo |
| `legacy/` | a ferramenta antiga em Bash, até a 1.0 (também na tag [`legacy-bash`](https://github.com/Canela-san/isp-benchmark-suite/tree/legacy-bash)) |

## Licença

[MIT](LICENSE). O pacote leva o Qt (PySide6) sob a LGPL-3.0, a fonte [Instrument Sans](https://github.com/Instrument/instrument-sans) sob a [SIL Open Font License 1.1](assets/brand/fonts/OFL.txt) e os ícones [Lucide](https://lucide.dev) sob a [licença ISC](src/ispbench/gui/resources/icons/LICENSE).
