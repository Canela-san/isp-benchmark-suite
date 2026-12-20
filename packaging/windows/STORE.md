# Microsoft Store

O que a CI já faz e o que só o dono do projeto pode fazer, por ser cadastro ou envio no nome dele.

## O que a CI faz a cada mudança

O workflow **Pacotes** monta o MSIX (`msix.py`), assina uma cópia com um certificado descartável, instala, roda pelos *aliases* `ispbench.exe` e `ispbench-gui.exe`, confere que o app sabe que veio do pacote, importa dados de teste na pasta privada do pacote, roda a linha de comando pelo Agendador de Tarefas e remove (`test_msix.ps1`). O `.msix` sem assinatura fica no artefato `store`.

## Uma vez, com o cadastro

1. Cadastre-se em <https://storedeveloper.microsoft.com> como **Individual developer**. Desde setembro de 2025 é gratuito; pede uma conta Microsoft, um documento com foto e uma selfie.
2. No [Partner Center](https://partner.microsoft.com/dashboard), crie o aplicativo (**MSIX or PWA app**) e reserve o nome **ISP Bench**.
3. Em **Product identity**, copie os três valores para as variáveis do repositório (Settings → Secrets and variables → Actions → **Variables**):

   | No Partner Center | Variável |
   |---|---|
   | Package/Identity/Name | `ISPBENCH_STORE_NAME` |
   | Package/Identity/Publisher (`CN=…`) | `ISPBENCH_STORE_PUBLISHER` |
   | Package/Properties/PublisherDisplayName | `ISPBENCH_STORE_PUBLISHER_DISPLAY` |

4. Rode o workflow **Pacotes** (Run workflow) e baixe o artefato `store`: o `.msix` já sai com essa identidade.

## A cada versão

Uma nova *submission* com o `.msix` do artefato `store` do workflow **Pacotes** da tag. A release não leva o `.msix`: sem a assinatura da Store ele não instala, e quem baixa da release usa o instalador (`setup.py`, [ADR 0014](../../docs/adr/0014-instalador-windows.md)). Na primeira, a Store pergunta por que o pacote usa `runFullTrust`. Resposta sugerida:

> ISP Bench is a desktop network measurement application (Python and Qt). It sends ICMP echo requests through the Windows IP Helper API, reads Wi-Fi details through the WLAN API and registers its own measurements in the Task Scheduler, which requires a full-trust desktop process.

**Página da loja:** categoria **Utilities & tools**, gratuito, textos em português e inglês, capturas da interface, e a política de privacidade (o `PRIVACY.md`, publicado junto com a documentação; ainda por escrever, antes do primeiro envio).

## Capacidades que entram nas próximas fases

| Capacidade | Quando | Para quê |
|---|---|---|
| `location` | Fase 2 | ler banda, canal e sinal do Wi-Fi no Windows 11 24H2 ou mais novo |
| `privateNetworkClientServer` e regras de firewall | Fase 5 | modo parceiro na rede local |
