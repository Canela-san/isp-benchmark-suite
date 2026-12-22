# 0015. Modo parceiro com protocolo próprio, código de pareamento e busca por UDP

**Situação:** aceita (dezembro de 2026)

## Contexto

Comparar Wi-Fi 5, Wi-Fi 6E e cabo pela internet esbarra no plano: se o plano é de 500 Mbps, tudo o que passa disso empata em 500. É preciso medir dentro de casa, entre dois computadores, um deles no cabo ([metodologia, 3.7](../plano/03-metodologia.md#37-comparar-wi-fi-do-jeito-certo)).

O computador que serve de parceiro abre uma porta na rede. Isso não pode virar uma brecha: alguém no mesmo Wi-Fi não pode usar esse computador, nem descobrir como.

## Alternativas

- **iperf3:** é o padrão da área, mas é outro programa para instalar nos dois lados, não tem versão oficial para Windows e não tem autenticação simples.
- **mDNS (`zeroconf`) para achar o parceiro:** é o que o plano previa. Acrescenta uma dependência e disputa a porta 5353 com o Avahi e com o Windows, para responder a uma pergunta só: "tem algum ISP Bench aí?".
- **TLS entre os dois:** cifraria dados que são aleatórios, gastaria processador justamente na medição de velocidade e ainda precisaria do código para saber quem é quem.

## Decisão

- **Protocolo próprio sobre TCP**, com três operações: `echo` (um byte vai e volta: latência), `download` e `upload`. O upload é contado por quem recebe, para não medir a fila de quem envia. O teste de velocidade usa a mesma interface dos provedores da internet, então aquecimento, amostras e resumo são iguais.
- **Código de 6 números** mostrado na tela do parceiro. Ele nunca passa pela rede: cada lado prova que o conhece com HMAC-SHA256 sobre números sorteados na hora.
- **Limites do parceiro:** só aceita endereços da rede local, atende um computador por vez, desliga depois de 5 códigos errados ou de 30 minutos sem uso, e fecha junto com a janela.
- **Busca por UDP:** quem procura pergunta por *broadcast* e o parceiro responde com o nome e se está no cabo. Sem resposta, dá para digitar o endereço.
- **Métricas separadas.** As medições têm o perfil `lan` e campos próprios. Não entram nos veredictos, nos gráficos nem nos indicadores da internet; só a comparação entre dois cenários as usa.

## Consequências

- Nenhuma dependência nova. O limite do próprio teste, medido no computador de desenvolvimento, passa de 9 Gbps, bem acima de qualquer Wi-Fi.
- Um código de 6 números protege contra quem tenta adivinhar, não contra quem grava o tráfego e testa um milhão de códigos depois. O que essa pessoa ganharia é medir a velocidade daquele computador enquanto a janela estiver aberta, então o risco foi aceito.
- No Windows, o firewall pergunta na primeira vez se o ISP Bench pode receber conexões da rede privada. Redes de convidados costumam isolar os aparelhos, e nelas o modo parceiro não funciona.
