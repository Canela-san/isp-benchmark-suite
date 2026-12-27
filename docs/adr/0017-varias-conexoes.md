# 0017. Um cenário guarda várias conexões, e o app escolhe por qual medir

- **Situação:** aceita
- **Data:** 2026-12-27

## Contexto

Cada meio de conexão pedia o seu cenário: um para o cabo, outro para o Wi-Fi 5, outro para o Wi-Fi 6. Quem só queria saber quanto o Wi-Fi tira da velocidade tinha que criar dois cenários iguais, lembrar de trocar entre eles e tirar o cabo na hora certa. E um notebook com o cabo e o Wi-Fi ligados ao mesmo tempo só era medido pelo cabo, que é por onde o sistema prefere sair.

## Decisão

- **Conexão "todas" (`any`) no cenário, e ela é o padrão.** O app descobre por onde está medindo; a pessoa não escolhe. Um cenário ainda pode ser de uma conexão só, e aí as medições por outra ficam marcadas.
- **Os números nunca se misturam.** Dentro de um cenário, as medições são separadas pelo meio, pelo padrão e pela banda observados. Início, veredictos, comparação e relatório tratam cada conexão como um lado. Uma medição em que a placa não disse o padrão entra na única conexão que ela pode ser; uma medição sem rede entra na conexão da medição anterior.
- **Medir por uma placa escolhida**, amarrando a ela cada soquete da medição:
  - no Linux, `SO_BINDTODEVICE`, que não pede privilégio desde o kernel 5.7;
  - no Windows, `IP_UNICAST_IF`, e o endereço da placa no ping, que não tem soquete.
- **Um lugar só para isso** (`egress.py`): a conexão viaja numa variável de contexto, e o laço de eventos amarra cada soquete antes de conectar, inclusive os das bibliotecas de HTTP e DNS. As sondas não sabem que existe uma escolha.
- **Com mais de uma ligada, o app mede por uma e depois pela outra.** Uma de cada vez: ao mesmo tempo, as duas dividiriam a mesma internet. As medições levam o mesmo código de coleta (`collection`, no contexto), para o resultado mostrar as duas lado a lado. Numa campanha, contam como um horário só.

## Alternativas

- **Desligar uma placa para medir pela outra.** Pede administrador e derruba o que a pessoa estiver fazendo.
- **Mudar a rota padrão durante a medição.** Os mesmos problemas, e uma queda no meio deixaria a rede da pessoa alterada.
- **Usar só o endereço de origem.** No Linux, o endereço não decide a placa: sem regras de rota, o tráfego do Wi-Fi pode sair pelo cabo.
- **Criar os cenários sozinho, um por conexão.** Os cenários se multiplicariam, e a comparação mais comum continuaria exigindo escolher dois na lista.

## Consequências

- Com uma VPN ligada, medir por uma placa escolhida vai por fora da VPN. Sem escolha, tudo continua como antes.
- Com o filtro de caminho reverso do Linux no modo estrito (`rp_filter=1`), a resposta pela segunda placa seria jogada fora; o app percebe e mede só pela principal.
- Arquivos `.ispbench` com um cenário "todas" precisam desta versão para serem lidos.
