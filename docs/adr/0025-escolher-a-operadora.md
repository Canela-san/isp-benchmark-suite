# 0025. Uma tela para escolher a operadora, com notas que dizem a própria dúvida

- **Situação:** aceita
- **Data:** 2026-12-31

## Contexto

A Análise responde qualquer pergunta sobre os números, e é grande demais para a pergunta que quase todo mundo faz: qual operadora é melhor, e a comparação é justa? Faltavam o preço, o que fazer a seguir e um caminho para reclamar.

Uma nota resume bem, e engana fácil. Um "8,2" contra "7,9" parece uma vitória, mesmo quando mais uma semana de medições trocaria os dois de lugar.

## Decisão

- **Cinco perguntas, cinco notas,** de 0 a 10: Entrega, Constância, Resposta, Quedas, Chamadas e jogos. Cada nota é a média simples de números que o app já mede, cada um com uma escala escrita no código e na [metodologia](../metodologia.md#placar-da-operadora).
- **Nenhuma nota geral por conta do app.** Ela só aparece quando a pessoa diz o que importa para ela.
- **Toda nota mostra até onde pode mudar.** A dúvida vem de refazer a conta sem um dia de cada vez. Duas notas só ficam diferentes quando a distância passa da dúvida das duas.
- **O dia é a unidade,** como na comparação da Análise: 30 medições numa tarde dizem menos do que 10 dias.
- **O cabo tem preferência.** Com 3 dias por cabo ou mais, o Wi-Fi sai da conta da operadora, porque ele muda com o cômodo e os vizinhos.
- **O app diz o próximo passo,** e um só: medir tal lado por mais tantos dias. A outra casa recebe um arquivo com o cenário e os mesmos horários.
- **O preço e os hábitos da casa não saem do computador.** Ficam fora dos relatórios e dos arquivos exportados.
- **A reclamação sai pronta para colar,** só com o que é ruim e pode ser mostrado, e com os protocolos.

## Alternativas

- **Uma nota só, com pesos do app.** Mais simples de mostrar, e quem joga e quem baixa filmes discordariam dela com razão.
- **Intervalos por sorteio (bootstrap).** Dão quase o mesmo, com respostas que mudam a cada vez que se abre a tela.
- **Usar as metas da Anatel como nota.** As metas conhecidas, de 40% e 80%, são de uma resolução revogada, e só falam de velocidade.

## Consequências

- O banco passa a guardar preço, instalação, fidelidade, usos da casa e contatos com a operadora.
- As contas leem o histórico inteiro, então rodam fora da tela e são lembradas enquanto nada muda.
- As escalas são escolhas. Mudar uma muda as notas de todos, e isso pede uma linha nas Novidades.
