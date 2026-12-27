# 0016. Cada medição guarda o computador, a placa e a rede

- **Situação:** aceita
- **Data:** 2026-12-27

## Contexto

Uma medição mostra o conjunto: a internet, o roteador, o ar em volta, a placa de rede e o computador. Sem saber com o que ela foi feita, não dá para dizer depois se a diferença entre dois números é da operadora ou de uma placa antiga. Também é comum alguém trocar o roteador ou mudar a configuração dele e continuar medindo no mesmo cenário, o que mistura duas conexões numa média só.

## Decisão

- **Coletar sozinho, em toda medição**, sem perguntar nada e sem privilégio de administrador. O que o sistema não informa fica vazio.
- **Computador numa tabela própria**, reconhecido por um HMAC do identificador do sistema (`machine-id` no Linux, `MachineGuid` no Windows) com uma chave fixa do app. Número de série, MAC da placa e nome na rede não são guardados.
- **Placa pelo modelo** (`pci:8086:51f0`), não pela unidade: duas placas iguais são a mesma coisa para comparar.
- **Roteador pelo UPnP**, aceitando só a resposta do próprio gateway, com limite de tamanho e de tempo. O MAC dele fica na tabela que nunca é exportada, para reconhecer a troca por outro igual.
- **Redes em volta só contadas**, sem ler os nomes, no fim da medição, porque a busca ocupa o rádio por alguns segundos.
- **Nunca custar a medição:** uma falha em qualquer dessas leituras não muda o estado dela.
- **Cenário continua sendo a unidade.** Quando a conexão observada muda dentro de um cenário, o app avisa e oferece separar; nunca separa sozinho.
- **Lixeira em vez de confirmação.** Apagar é um clique, com desfazer, e o que foi apagado espera 30 dias. Para uma medição que é real mas não representa a conexão, existe "desconsiderar".

## Alternativas

- **Pedir que a pessoa descreva o equipamento.** O cenário já tem esses campos, e quase ninguém preenche. Continuam lá para quem quer.
- **Identificar pelo nome do computador ou pelo MAC.** São dados pessoais e mudam (o MAC, em toda rede nova).
- **Criar um cenário novo a cada mudança.** O Wi-Fi troca de banda e de canal sozinho; os cenários se multiplicariam.

## Consequências

- O banco passa para a versão 3. As medições antigas ficam "sem registro" nos filtros.
- No Wi-Fi, a medição leva alguns segundos a mais.
- Muitos roteadores não respondem ao UPnP. Nesses, o modelo fica vazio e só a troca é percebida.
