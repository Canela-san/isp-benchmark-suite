# 0014. Instalador Inno Setup na release, além do MSIX da Store

**Situação:** aceita (dezembro de 2026). Complementa o [ADR 0006](0006-msix-microsoft-store.md).

## Contexto

O MSIX da Microsoft Store só instala com uma assinatura em que o Windows confie. A Store assina o pacote no envio, mas o envio depende do cadastro do dono do projeto no Partner Center. Enquanto isso não acontece, o `.msix` da release não instala, e quem usa Windows fica sem o app. Mesmo depois, há quem não use a Store (contas corporativas, Windows sem a loja).

## Alternativas

- **MSIX com um certificado próprio:** quem instala teria de importar e confiar no certificado antes, um passo técnico demais para o público do app.
- **Uma pasta `.zip` portátil:** funciona, mas sem atalho no menu Iniciar, sem desinstalador e sem o comando no terminal.
- **MSI (WiX):** padrão em empresas, mas pede administrador para instalar em Arquivos de Programas, e a ferramenta é mais pesada de manter.
- **Inno Setup:** um `.exe` comum de instalação, em português ou inglês conforme o Windows, que instala só para o usuário, sem administrador. É gratuito e vem pronto nos runners do GitHub ou pelo Chocolatey.

## Decisão

A release leva `ispbench-windows-x64-setup.exe`, feito pelo Inno Setup a partir da mesma pasta do PyInstaller (`packaging/windows/setup.py` e `ispbench.iss`). O instalador:

- instala em `%LOCALAPPDATA%\Programs\ISP Bench`, sem administrador;
- cria o atalho no menu Iniciar (e, se a pessoa quiser, na área de trabalho) e põe o `ispbench` no PATH do usuário;
- atualiza por cima da versão anterior, com o mesmo identificador, e tem desinstalador em Configurações > Aplicativos. Desinstalar não apaga as medições.

O nome do arquivo não muda entre versões, então `releases/latest/download/ispbench-windows-x64-setup.exe` sempre aponta para a versão mais nova. O site e o README usam esse endereço. O MSIX continua sendo montado e testado a cada mudança e fica no artefato `store` da CI, pronto para o envio.

A CI instala o instalador num Windows limpo, roda os dois programas pelo PATH e pela pasta, cancela uma medição pelo canal de controle, instala de novo por cima e desinstala (`test_setup.ps1`).

## Consequências

- O instalador não tem assinatura de código. Na primeira vez, o SmartScreen do Windows avisa que "protegeu o computador", e a pessoa precisa clicar em "Mais informações" e "Executar assim mesmo". O aviso some com uma assinatura (Azure Trusted Signing ou um certificado de assinatura de código), que custa dinheiro e pede verificação de identidade do dono do projeto.
- As atualizações não chegam sozinhas: a pessoa baixa e abre a versão nova. Pela Store, elas chegarão automaticamente.
