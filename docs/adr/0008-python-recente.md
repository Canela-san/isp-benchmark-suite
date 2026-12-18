# 0008. Python 3.15 e dependências recentes, sem versões antigas

**Situação:** aceita (dezembro de 2026). Substitui a "versão mínima 3.12" do plano original.

## Contexto

O plano previa suportar o Python 3.12 do Ubuntu 24.04. Mas o `.deb` e o MSIX levam o próprio Python ([0005](0005-repositorio-apt-proprio.md), [0006](0006-msix-microsoft-store.md)): o usuário nunca usa o Python do sistema. Suportar versões antigas só custaria código de compatibilidade e uma matriz de testes maior.

## Decisão

- **Python 3.15** (`requires-python = ">=3.15"`), instalado pelo `uv`, em desenvolvimento, na CI e dentro dos pacotes.
- As versões mais novas que funcionam juntas, travadas no `uv.lock`: PySide6 6.12, Typer 0.29, platformdirs 4.16, Rich 15; e, para desenvolvimento, pytest 9, mypy 2 em modo estrito, ruff 0.17 e hypothesis 6.
- O código usa o que o 3.15 traz: `uuid.uuid7()`, `except A, B` sem parênteses (PEP 758), `StrEnum`, `dataclass(slots=True, kw_only=True)` e tipos genéricos nativos.
- O Dependabot propõe atualizações uma vez por mês, num PR só, que só entra com a CI verde.

## Alternativas

- **Python 3.12 ou 3.13:** funcionariam, sem ganho para o usuário e com mais código de compatibilidade.
- **Python do sistema no `.deb`:** exigiria o PySide6 da distribuição, que não existe no Ubuntu 24.04.

## Consequências

- Para entrar no Debian oficial ([0005](0005-repositorio-apt-proprio.md)), o projeto vai precisar aceitar o Python da distribuição da época. Até lá, versões novas do Debian já terão Python 3.15 ou mais novo.
- O PySide6 6.12 tem rodas para o Python até 3.15; uma versão nova do Python só entra quando o PySide6 a suportar.
- As rodas do PySide6 6.12 pedem glibc 2.34 ou mais nova: o `.deb` é construído no Ubuntu 22.04 (glibc 2.35) e roda no Debian 12 e no Ubuntu 22.04 em diante.
