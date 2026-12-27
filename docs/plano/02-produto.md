# 2. Visão do produto

## 2.1 Em uma frase

Um aplicativo para Linux e Windows que mede a qualidade da sua internet e da sua rede de casa ao longo do tempo, organiza cada medição com título e descrição e compara operadoras, roteadores e tipos de conexão de forma honesta, em linguagem que qualquer pessoa entende.

## 2.2 Para quem

| Perfil | O que quer | O que o app precisa oferecer |
|---|---|---|
| **Leigo insatisfeito** | "Minha internet está ruim ou é impressão?" "Tenho como provar para a operadora?" | Um botão de testar, veredictos em português claro, comparação com o plano contratado, relatório para anexar numa reclamação |
| **Quem está decidindo** | "Qual operadora é melhor aqui em casa?" "Vale trocar o roteador, comprar mesh, passar cabo?" | Cenários com título e descrição, medições agendadas ao longo de dias, comparação lado a lado que diz quando a diferença é real |
| **Entusiasta ou técnico** | Dados brutos, rotas, SQL, automação | Linha de comando, banco SQLite aberto, exportação CSV/JSON, configuração de alvos |

O leigo é quem define o padrão: tudo tem que funcionar sem terminal. O técnico ganha atalhos, mas nunca às custas da clareza para o leigo.

Depois da 1.0, o app cresce para atender também gamers, quem trabalha de casa, famílias, quem vai reclamar, pequenas empresas e provedores regionais. As ferramentas de cada grupo estão no [capítulo 11](11-expansao.md).

## 2.3 Perguntas que o app responde

1. A minha internet entrega o que eu pago? Em que horários não entrega?
2. A operadora A é melhor que a B na minha casa? Para quê (jogos, chamadas de vídeo, streaming, trabalho)?
3. Wi-Fi 5, Wi-Fi 6E ou cabo: quanto muda, e em qual cômodo?
4. Quando a conexão piora, o problema está no Wi-Fi, no roteador, na rede da operadora ou mais longe?
5. A conexão caiu esta semana? Quantas vezes e por quanto tempo?

## 2.4 Conceitos

Estes nomes aparecem na interface, no código e na documentação, sempre com o mesmo significado.

| Conceito (interface) | Nome no código | O que é |
|---|---|---|
| **Cenário** | `Scenario` | O que está sendo avaliado. Tem **título** e **descrição** e fixa as condições: operadora, plano contratado, meio (cabo, Wi-Fi, celular), padrão e banda do Wi-Fi, roteador, casa. Ex.: "Claro · Casa". Um cenário novo só para outra operadora ou outra casa. |
| **Medição** | `Run` | Uma execução de testes dentro de um cenário. Guarda o que foi observado (sinal, banda real, servidor usado), diz em que **cômodo** foi feita e pode ter **título e notas próprios** ("depois de trocar o canal para 36"). |
| **Planta** | `FloorPlan` | O desenho da casa: paredes, portas, nomes dos cômodos e roteador. O mapa pinta sobre ela o que foi medido em cada ponto. |
| **Perfil de medição** | `Profile` | Receita do teste: Rápido (~1 min), Padrão (~5 min), Estabilidade (15–60 min), Rede local. |
| **Campanha** | `Campaign` | Agendamento de várias medições de um cenário ao longo de dias, em horários distribuídos. |
| **Alvo** | `Target` | Um destino medido: o roteador, um DNS público, um data center em São Paulo, um servidor nos EUA. |
| **Comparação** | `Comparison` | Dois a quatro cenários lado a lado, com veredicto e grau de confiança. |
| **Relatório** | `Report` | Documento gerado a partir dos dados (HTML), para guardar ou mandar para alguém. |

Assim, "cada medida tem título e descrição" funciona em dois níveis: o cenário explica *o que* está sendo testado, e cada medição pode ter uma anotação sobre *aquele* momento.

## 2.5 Princípios

1. **Honestidade estatística.** O app diz quando não sabe. Com 3 medições ele mostra "poucos dados, faça pelo menos 10 em horários diferentes", e não um gráfico bonito que sugere uma conclusão.
2. **Falha não é zero.** Um teste que falhou fica registrado como falha, com o motivo. Nunca vira 0 ms ou 0 Mbps.
3. **Privacidade por padrão.** IP público, coordenadas, nome da rede Wi-Fi e nome do computador não são exportados. Nada sai da máquina sem você pedir. Sem telemetria.
4. **Os dados são seus.** Formato aberto (SQLite), exportação em CSV e JSON, importação de dados de outra pessoa para comparar.
5. **Metodologia pública e versionada.** Cada número tem uma definição documentada. Se o jeito de medir mudar, a versão da metodologia muda junto e o app avisa antes de misturar dados de versões diferentes.
6. **Linguagem simples, detalhe sob demanda.** Primeiro o veredicto ("Bom para jogos"), depois o número (p95 de 28 ms), depois o dado bruto, para quem quiser.
7. **Mesmo comportamento no Linux e no Windows.** Mesmas métricas, mesmas telas, mesmos arquivos.

## 2.6 Objetivos, não objetivos e antiobjetivos

**Objetivos da versão 1.0**

- Medir latência, jitter, perda, quedas, DNS, velocidade de download e upload e latência sob carga.
- Coletar automaticamente o contexto da conexão (cabo ou Wi-Fi, banda, canal, padrão, sinal).
- Cenários com título e descrição, campanhas agendadas, comparação entre cenários.
- Modo de rede local, para comparar Wi-Fi sem a operadora atrapalhar.
- Assistente de primeiro uso; nenhuma etapa exige terminal.
- Instalação por `apt` no Linux e pela Microsoft Store no Windows.
- Interface em português do Brasil e inglês.

**Não objetivos (ficam para depois da 1.0)**

- macOS (o Qt permite, mas não entra no escopo inicial).
- Aplicativo de celular.
- Mapa colaborativo ou ranking público de operadoras.
- Sincronização em nuvem.
- Monitorar outros dispositivos da casa.

**Antiobjetivos (o que faria o projeto fracassar mesmo funcionando)**

- Mostrar conclusões que os dados não sustentam.
- Enviar dados do usuário para qualquer servidor sem consentimento explícito.
- Exigir administrador ou `sudo` para uso normal.
- Virar mais um "velocímetro" que só mostra Mbps; a proposta é qualidade ao longo do tempo.
- Interface que só um técnico entende.
