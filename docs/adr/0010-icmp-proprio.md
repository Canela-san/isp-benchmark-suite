# 0010. Ping com código próprio, sem `icmplib` nem o comando `ping`

**Situação:** aceita (dezembro de 2026).

## Contexto

O ping é a sonda principal (capítulo 3 do plano). Ele precisa funcionar sem administrador no Linux e no Windows, mandar muitas sondas ao mesmo tempo, medir o tempo com precisão e ler as respostas "tempo esgotado" dos roteadores para descobrir a rota.

## Alternativas

| | Prós | Contras |
|---|---|---|
| Chamar o comando `ping` | Existe em todo sistema | Saída diferente em cada sistema e idioma; um processo por sonda; não serve para a rota |
| `icmplib` | Pronto | No Windows precisa de administrador para socket bruto; sem a marcação de horário do kernel; pouco mantido |
| Código próprio | Ping sem privilégio nos dois sistemas; horário de chegada do kernel no Linux; rota com a mesma sonda | Código de rede de baixo nível para manter |

## Decisão

Código próprio em `src/ispbench/probes/`:

- **Linux:** socket ICMP sem privilégio (`SOCK_DGRAM` com `IPPROTO_ICMP`), liberado por `net.ipv4.ping_group_range`. O Debian 13 e o Fedora já vêm assim. O Ubuntu e os sistemas baseados nele não, então o `.deb` instala `/usr/lib/sysctl.d/60-ispbench-ping.conf` com essa mesma linha. Ela só permite o *echo* do ping, e quem administra o computador pode mudar a escolha com um arquivo do mesmo nome em `/etc/sysctl.d`. O horário de chegada vem do kernel (`SO_TIMESTAMPNS`), e as mensagens "tempo esgotado" da rota chegam pela fila de erros (`IP_RECVERR` e `MSG_ERRQUEUE`).
- **Windows:** `IcmpSendEcho2` e `Icmp6SendEcho2` da `iphlpapi.dll`, que não pedem administrador, por `ctypes`.

Sem ICMP (um Linux com `ping_group_range` fechado, por exemplo), a medição usa TCP e marca isso; o `ispbench doctor` explica como liberar.

## Consequências

- Os testes rodam o ping de verdade no `127.0.0.1` nos dois sistemas da CI; o resto é testado na rede simulada.
- Uma mudança de API no Windows ou no kernel aparece primeiro aqui.
