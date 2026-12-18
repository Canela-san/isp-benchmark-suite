# ISP Benchmark Suite

> **Em reestruturação.** O projeto está sendo refeito como **ISP Bench**: um app de desktop para Linux e Windows que mede a qualidade da sua internet, guarda cada medição com título e descrição e compara operadoras, planos e meios (cabo, Wi-Fi 5, Wi-Fi 6E…). A avaliação do que existia e o plano completo estão em [`docs/plano/`](docs/plano/README.md).

## O que muda

- **Medição honesta:** latência com a rede ociosa e durante o download, falha registrada como falha (nunca como zero), servidor de teste estável entre medições.
- **Cenários com título e descrição:** "Claro 500 Mega · Wi-Fi 6E · Escritório" é um cenário; cada medição pertence a um e pode ter notas próprias.
- **Comparações com estatística:** por operadora, por meio, por horário, com aviso quando há poucos dados.
- **Privacidade:** os dados ficam no seu computador, fora do repositório; IP público e coordenadas não são guardados.
- **Instalação sem terminal:** Microsoft Store no Windows e `apt` no Debian, Ubuntu e derivados.

## A ferramenta antiga

Os scripts originais (`net_analyzer.sh` e `analise_redes.py`) estão em [`legacy/`](legacy/README.md) e na tag [`legacy-bash`](https://github.com/Canela-san/isp-benchmark-suite/tree/legacy-bash). Eles continuam funcionando até a versão 1.0, e as medições feitas com eles poderão ser importadas pelo app novo.

## Licença

[MIT](LICENSE).
