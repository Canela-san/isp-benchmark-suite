# 0004. Cloudflare como provedor padrão de velocidade

**Situação:** aceita (dezembro de 2026)

## Contexto

O projeto antigo usava o `speedtest-cli` não oficial da Ookla. Ele escolhia o servidor mais próximo a cada medição (que mudava entre medições), falhava sem aviso em 24 de 182 medições e gravava IP e coordenadas.

## Decisão

O padrão é o teste da Cloudflare (`speed.cloudflare.com`): HTTPS, servidor anycast estável, com download e upload em tamanhos crescentes e a latência com carga medida ao mesmo tempo. O M-Lab (NDT7) entra como opção, só depois de o usuário aceitar que o M-Lab publica o IP de quem testa. Ookla só por importação.

## Alternativas

- **Ookla (CLI oficial):** conhecida, mas a licença proíbe redistribuir e exige aceitar termos.
- **M-Lab como padrão:** metodologia aberta e dados públicos, mas a política de privacidade publica o IP.
- **LibreSpeed:** aberto, mas depende de servidores de terceiros de qualidade variável.

## Consequências

- Resultados comparáveis entre medições, sem dado pessoal enviado a terceiros além do inevitável numa conexão HTTPS.
- Uma única empresa como referência; os adaptadores ficam atrás de uma interface comum para trocar de provedor.
