"""Campaigns: measuring a scenario by itself, at set times, for days
(docs/plano/05-arquitetura.md, 5.3, and docs/adr/0007).

- ``plan``: what should happen and what happened. Only dates and numbers, no system.
- ``schedule``: the timers of the system (systemd, Task Scheduler).
- ``service``: both together with the database: create, pause, remove, and decide what to do when
  a timer fires.
- ``notify``: a desktop notification at the end.
"""
