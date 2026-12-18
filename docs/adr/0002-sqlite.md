# 0002. SQLite como armazenamento único, fora do repositório

**Situação:** aceita (dezembro de 2026)

## Contexto

O projeto antigo gravava um `.jsonl` por cenário dentro do repositório, sem esquema, com números como texto e com IP e coordenadas. Os dados reais acabaram publicados no GitHub e precisaram sair do histórico.

## Decisão

Um banco SQLite por usuário, na pasta de dados do sistema (`platformdirs`: `~/.local/share/ispbench` no Linux, `%LOCALAPPDATA%` no Windows), com:

- tabelas `STRICT` e chaves estrangeiras ligadas;
- WAL e `busy_timeout`, para a interface ler enquanto uma medição agendada grava;
- migrações numeradas (`PRAGMA user_version`), com backup antes de migrar;
- ids UUIDv7, para juntar bancos de computadores diferentes sem colisão.

## Alternativas

- **JSON Lines ou CSV:** simples, mas sem esquema, sem consultas e sem escrita concorrente segura.
- **DuckDB ou Parquet:** ótimos para análise, mas não para muitas escritas pequenas, e não estão no Debian.
- **Servidor (PostgreSQL):** exagero para um app pessoal.

## Consequências

- Nenhum dado pessoal no repositório; o `.gitignore` bloqueia os formatos antigos.
- Exportar e compartilhar exige um formato próprio (`.ispbench`, um SQLite filtrado), tratado como entrada não confiável.
- Requer SQLite 3.37 ou mais novo (tabelas `STRICT`); o pacote leva o seu.
