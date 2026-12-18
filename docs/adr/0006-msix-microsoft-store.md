# 0006. MSIX na Microsoft Store

**Situação:** aceita (dezembro de 2026)

## Contexto

No Windows, o app deve ser instalável pela Microsoft Store. A Store aceita MSIX ou instaladores MSI/EXE.

## Decisão

MSIX, montado por `packaging/windows/msix.py` com `makeappx` e `makepri` do Windows SDK, com duas aplicações no mesmo pacote: a interface, no menu Iniciar, e a linha de comando, sem entrada no menu e acessível pelo *alias* `ispbench.exe`. A identidade vem do Partner Center por variáveis do repositório; sem elas, uma identidade de teste.

## Alternativas

- **MSI ou EXE na Store:** exigiria comprar um certificado de assinatura de código, hospedar o instalador e cuidar das atualizações.
- **Só `winget` ou download direto:** sem loja, sem atualização automática, e com o aviso do SmartScreen.

## Consequências

- A Store assina, hospeda e atualiza; o cadastro de desenvolvedor individual é gratuito desde 2025.
- O app roda em contêiner MSIX: os dados ficam na pasta privada do pacote, que o Windows remove junto com o app.
- O CI assina uma cópia com um certificado descartável, instala, roda pelos *aliases* e pelo Agendador de Tarefas, e remove, a cada mudança.
- `runFullTrust` precisa de justificativa na primeira submissão (`packaging/windows/STORE.md`).
