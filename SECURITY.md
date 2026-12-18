# Segurança

## Como relatar uma vulnerabilidade

Não abra uma issue pública. Use o relato privado do GitHub: aba **Security** → **Report a vulnerability** neste repositório. A resposta inicial vem em até 7 dias.

Ajuda muito incluir a versão (`ispbench --version`), o sistema e os passos para reproduzir.

## O que conta como vulnerabilidade

- Arquivo `.ispbench` ou `.jsonl` que, importado, executa código, corrompe o banco ou lê arquivos fora do esperado.
- Dados pessoais (IP público, coordenadas, nome da rede Wi-Fi, nome do computador) gravados ou exportados quando não deveriam.
- Pacotes `.deb` ou MSIX que instalam algo além do descrito, ou que se atualizam de uma origem que não é a do projeto.

## Versões atendidas

Só a versão mais recente recebe correções.
