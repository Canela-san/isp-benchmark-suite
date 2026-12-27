"""Ferramentas: one question per card, answered on the spot, nothing kept
(docs/plano/11-expansao.md, 11.1 and 11.9). Each runs ``ispbench tool`` in its own process."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QLineEdit, QVBoxLayout, QWidget

from ispbench import textfmt
from ispbench.gui import charts
from ispbench.gui.context import AppContext
from ispbench.gui.dns_help import HowToDialog
from ispbench.gui.measure import MeasureProcess
from ispbench.gui.widgets import (
    Card,
    Page,
    SpeedBox,
    button,
    clear_layout,
    grid,
    header,
    label,
    row,
)
from ispbench.i18n import N_, tr
from ispbench.tools import calc

SITE_STEPS = (
    ("dns", "dns_ms", N_("Achar o endereço (DNS)")),
    ("connect", "connect_ms", N_("Conectar")),
    ("tls", "tls_ms", N_("Combinar a criptografia")),
    ("http", "first_byte_ms", N_("Receber o primeiro byte")),
)
HOME_HOPS = 2
"""Private addresses up to here are the house (a router behind the modem makes two); ISPs use
them inside their own network too, further on."""
PING_POINTS = 120


class ToolCard(Card):
    """The question, what it needs to know, a button, and room for the answer."""

    def __init__(self, ctx: AppContext, question: str, why: str) -> None:
        super().__init__(margins=(22, 18, 22, 18))
        self.ctx = ctx
        self.process = MeasureProcess()
        self.process.progress.connect(self._event)
        self.process.ended.connect(self._ended)
        self.add(label(question, "h3"))
        self.add(label(why, "muted"))
        self.answer = label("")
        self.answer.hide()
        self.rows = QGridLayout()
        self.rows.setHorizontalSpacing(18)
        self.rows.setVerticalSpacing(6)
        self.rows.setColumnStretch(0, 1)

    def finish(self) -> None:
        """Called at the end of a constructor: the answer goes last."""
        self.add(self.rows)
        self.add(self.answer)
        self.body.addStretch(1)

    def say(self, text: str, role: str | None = None) -> None:
        self.answer.setProperty("role", role or "")
        style = self.answer.style()
        style.unpolish(self.answer)
        style.polish(self.answer)
        self.answer.setText(text)
        self.answer.setVisible(bool(text))

    def clear_rows(self) -> None:
        clear_layout(self.rows)

    def add_row(self, *cells: str, head: bool = False) -> None:
        line = self.rows.rowCount()
        for column, text in enumerate(cells):
            cell = label(text, "label" if head else None, wrap=column == 0)
            if column:
                cell.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.rows.addWidget(cell, line, column)

    def ask(self, *arguments: str) -> None:
        self.clear_rows()
        self.process.start(["tool", *arguments, "--json"])

    def _event(self, event: dict[str, Any]) -> None:
        raise NotImplementedError

    def _ended(self, code: int, errors: str) -> None:
        if code not in (0, 1) and errors:
            text = errors.splitlines()[-1].removeprefix("Erro: ")
            self.say(text[:1].upper() + text[1:], "error")


class DnsCard(ToolCard):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__(
            ctx,
            tr("Qual DNS é mais rápido aqui?"),
            tr(
                "O DNS traduz o nome dos sites em endereços. Compara o que este computador usa com "
                "três públicos."
            ),
        )
        self.go = button(tr("Comparar"), on_click=self.compare)
        self.add(row(self.go, None))
        self.finish()
        self.how = button(tr("Como trocar"), "primary", on_click=self._teach)
        self.how.hide()
        self.body.insertWidget(self.body.count() - 1, self.how, 0, Qt.AlignmentFlag.AlignLeft)
        self._results: list[dict[str, Any]] = []
        self._best: tuple[str, str] | None = None

    def compare(self) -> None:
        if self.process.running:
            return
        self.go.setEnabled(False)
        self.how.hide()
        self._results = []
        self.say(tr("Perguntando a cada um… leva até meio minuto."), "muted")
        self.ask("dns")

    def _event(self, event: dict[str, Any]) -> None:
        if event.get("event") == "row":
            self._results.append(event)
        elif event.get("event") == "done":
            self._show(event)

    def _show(self, done: dict[str, Any]) -> None:
        self.clear_rows()
        missed = any(r.get("new_lost") for r in self._results)
        heads = [tr("Servidor"), tr("Site famoso"), tr("Menos visitado")]
        self.add_row(*heads, *([tr("Sem resposta")] if missed else []), head=True)
        ordered = sorted(
            self._results, key=lambda r: (r["cached_ms"] is None, r["cached_ms"] or 0.0)
        )
        for r in ordered:
            name = str(r["name"])
            if r["system"]:
                kind = tr("Da operadora ou do roteador") if name == "Do sistema" else name
                name = tr("{name} (em uso)").format(name=kind)
            cells = [name, textfmt.ms(r["cached_ms"]), textfmt.ms(r["uncached_ms"])]
            if missed:
                asked = r.get("new_asked")
                share = 100 * r["new_lost"] / asked if asked else None
                cells.append(textfmt.pct(share, 0))
            self.add_row(*cells)
        lies = [r for r in ordered if r["redirects"]]
        if done.get("best"):
            text = tr("Vale trocar para o {name}: {address}.").format(
                name=done["name"], address=done["best"]
            )
            self._best = (str(done["name"]), str(done["best"]))
            self.how.show()
        else:
            text = tr("O DNS em uso está bom: trocar não faria diferença que dê para sentir.")
        if lies:
            text += " " + tr("Atenção: {name} responde até por sites que não existem.").format(
                name=lies[0]["address"]
            )
        self.say(text)

    def _teach(self) -> None:
        if self._best is not None:
            HowToDialog(self.ctx.tokens, *self._best, self).exec()

    def _ended(self, code: int, errors: str) -> None:
        super()._ended(code, errors)
        self.go.setEnabled(True)


class SiteCard(ToolCard):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__(
            ctx,
            tr("Este site está no ar?"),
            tr("Mostra se o problema é o site, a sua internet ou o DNS, e o que demora."),
        )
        self.field = QLineEdit()
        self.field.setPlaceholderText(tr("Ex.: globo.com"))
        self.field.setAccessibleName(tr("Endereço do site"))
        self.field.returnPressed.connect(self._start)
        self.go = button(tr("Conferir"), on_click=self._start)
        line = row(self.go)
        line.insertWidget(0, self.field, 1)
        self.add(line)
        self.finish()

    def _start(self) -> None:
        if not self.field.text().strip() or self.process.running:
            return
        self.go.setEnabled(False)
        self.say(tr("Conferindo…"), "muted")
        self.ask("site", self.field.text().strip())

    def _event(self, event: dict[str, Any]) -> None:
        if event.get("event") != "done":
            return
        failed = event.get("failed_at")
        for step, key, name in SITE_STEPS:
            if step == failed:
                self.add_row(tr(name), "✗")
                break
            if event.get(key) is not None:
                self.add_row(tr(name), textfmt.ms(event[key]))
        if failed is None:
            self.say(
                tr("No ar. Responde em {time}.").format(time=textfmt.ms(event.get("total_ms")))
            )
            return
        text = {
            "dns": tr("O nome não existe, ou o DNS não respondeu. Confira se outros sites abrem."),
            "connect": tr("O endereço existe, mas o servidor não atende. O problema é do site."),
            "tls": tr("O site responde, mas o certificado dele não vale. Não digite senhas nele."),
        }.get(str(failed), tr("O servidor atende, mas não respondeu como um site."))
        self.say(text)

    def _ended(self, code: int, errors: str) -> None:
        super()._ended(code, errors)
        self.go.setEnabled(True)


class PingCard(ToolCard):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__(
            ctx,
            tr("A conexão está estável agora?"),
            tr("Um ping por segundo, ao vivo. Ande pela casa e veja onde o Wi-Fi falha."),
        )
        self.field = QLineEdit("1.1.1.1")
        self.field.setAccessibleName(tr("Endereço para o ping"))
        self.go = button(tr("Começar"), on_click=self._toggle)
        line = row(self.go)
        line.insertWidget(0, self.field, 1)
        self.add(line)
        self.chart = charts.LineChart(
            ctx.tokens,
            "ms",
            x_format=lambda x: textfmt.elapsed(x),
            x_axis=charts.seconds_axis,
            empty_text=tr("O gráfico aparece quando o ping começar."),
            title=tr("Ping ao vivo"),
            min_height=150,
        )
        self.add(self.chart)
        self.finish()
        self.points: list[tuple[float, float | None]] = []

    def _toggle(self) -> None:
        if self.process.running:
            self.stop()
            return
        self.points = []
        self.chart.set_series([])
        self.say("")
        self.go.setText(tr("Parar"))
        self.ask("ping", self.field.text().strip() or "1.1.1.1", "--count", "0")

    def stop(self) -> None:
        self.process.stop()

    def _event(self, event: dict[str, Any]) -> None:
        if event.get("event") != "row":
            return
        self.points.append((float(len(self.points)), event.get("ms")))
        shown = self.points[-PING_POINTS:]
        color = self.ctx.tokens.chart_main
        self.chart.set_series([charts.Series(tr("Ping"), shown, color, dots=len(shown) < 40)])
        lost = sum(1 for _, ms in self.points if ms is None)
        times = sorted(ms for _, ms in self.points if ms is not None)
        middle = times[len(times) // 2] if times else None
        self.say(
            tr("{n} enviados, {lost} sem resposta. Mediana de {ms}.").format(
                n=len(self.points), lost=lost, ms=textfmt.ms(middle)
            ),
            "muted",
        )

    def _ended(self, code: int, errors: str) -> None:
        if not self.points:
            super()._ended(code, errors)
        self.go.setText(tr("Começar"))


class RouteCard(ToolCard):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__(
            ctx,
            tr("Por onde passa o caminho?"),
            tr("Cada equipamento entre este computador e o destino, com o tempo até ele."),
        )
        self.field = QLineEdit("1.1.1.1")
        self.field.setAccessibleName(tr("Destino da rota"))
        self.go = button(tr("Traçar"), on_click=self._start)
        line = row(self.go)
        line.insertWidget(0, self.field, 1)
        self.add(line)
        self.finish()
        self._silent: list[int] = []

    def _start(self) -> None:
        self.go.setEnabled(False)
        self._silent = []
        self.say(tr("Seguindo o caminho…"), "muted")
        self.ask("route", self.field.text().strip() or "1.1.1.1")
        self.add_row(tr("Salto"), tr("Perda"), tr("Média"), head=True)

    def _event(self, event: dict[str, Any]) -> None:
        if event.get("event") == "done":
            self._tell_silent()
            self.say(
                tr("Chegou ao destino.")
                if event.get("reached")
                else tr("O destino não responde a ping, então o fim do caminho fica desconhecido.")
            )
            return
        if event.get("event") != "row":
            return
        if event.get("address") is None:
            self._silent.append(int(event["hop"]))
            return
        self._tell_silent()
        name = f"{event['hop']}. {event['address']}"
        if event.get("kind") == "private" and int(event["hop"]) <= HOME_HOPS:
            name += f" ({tr('sua rede')})"
        elif event.get("kind") in ("private", "cgnat"):
            name += f" ({tr('rede da operadora')})"
        self.add_row(name, textfmt.pct(event["loss_pct"]), textfmt.ms(event["rtt_avg_ms"]))

    def _tell_silent(self) -> None:
        """Silent hops in one line: a screen of dashes looks like a problem, and is not."""
        if not self._silent:
            return
        first, last = self._silent[0], self._silent[-1]
        span = str(first) if first == last else f"{first}-{last}"
        self.add_row(tr("{hops}. não respondem a ping (é normal)").format(hops=span), "", "")
        self._silent = []

    def _ended(self, code: int, errors: str) -> None:
        super()._ended(code, errors)
        self.go.setEnabled(True)


class CalcCard(ToolCard):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__(
            ctx,
            tr("Quanto tempo leva para baixar?"),
            tr("O plano é em megabits, e os arquivos em bytes: 1 MB/s são 8 Mbps."),
        )
        self.speed = SpeedBox(tr("Velocidade, em Mbps"))
        active = ctx.active_scenario()
        self.speed.setValue((active.plan_down_mbps if active else None) or 300)
        self.file = SizeBox()
        self.add(
            row(label(tr("Arquivo"), "small"), self.file, label(tr("a"), "small"), self.speed, None)
        )
        self.speed.valueChanged.connect(self._show)
        self.file.valueChanged.connect(self._show)
        self.finish()
        self._show()

    def _show(self, *_: object) -> None:
        mbps = self.speed.value()
        wait = calc.download_seconds(self.file.value(), mbps)
        if wait is None:
            self.say(tr("Escolha uma velocidade."), "muted")
            return
        per_second = textfmt.number(calc.megabytes_per_second(mbps), 1)
        self.say(
            tr("{time}, a {speed} MB/s. Isso com a conexão toda para o arquivo.").format(
                time=textfmt.seconds(wait), speed=per_second
            )
        )

    def _event(self, event: dict[str, Any]) -> None:
        """Nothing to ask anybody: it is arithmetic."""


class SizeBox(SpeedBox):
    def __init__(self) -> None:
        super().__init__(tr("Tamanho do arquivo, em GB"))
        self.setRange(0.1, 100_000)
        self.setDecimals(1)
        self.setSuffix(" GB")
        self.setSpecialValueText("")
        self.setValue(50)


class ToolsPage(Page):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.cards: list[ToolCard] = []

    def refresh(self) -> None:
        if self.cards:
            return  # what is on screen is the answer to a question: keep it
        ctx = self.ctx
        self.add(
            header(tr("Ferramentas"), tr("Uma pergunta, uma resposta na hora. Nada fica guardado."))
        )
        self.site, self.ping = SiteCard(ctx), PingCard(ctx)
        self.dns, self.route, self.calc = DnsCard(ctx), RouteCard(ctx), CalcCard(ctx)
        self.cards = [self.site, self.dns, self.ping, self.route, self.calc]
        columns = grid(2, 14)
        for index, stack in enumerate(((self.site, self.ping), (self.dns, self.route, self.calc))):
            holder = QWidget()
            layout = QVBoxLayout(holder)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(14)
            for card in stack:
                layout.addWidget(card)
            layout.addStretch(1)
            columns.addWidget(holder, 0, index)
        self.add(columns)
        self.body.addStretch(1)

    def compare_dns(self) -> None:
        """Asked by the notice on another screen: the answer should already be on its way."""
        self.ensureWidgetVisible(self.dns)
        self.dns.compare()

    def shut_down(self) -> None:
        for card in self.cards:
            card.process.blockSignals(True)
            card.process.stop()


__all__ = ["ToolsPage"]
