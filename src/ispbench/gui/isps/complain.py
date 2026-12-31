"""Reclamar: what there is to show, the way to go, and each time the person talked to someone."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime
from functools import partial

from PySide6.QtCore import QDate, QDateTime, Qt
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QDateEdit,
    QDialog,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from ispbench import complaint, textfmt
from ispbench.complaint import ANATEL_PAGE, CHANNELS, WHO, Evidence, Step
from ispbench.deciding import News, Side
from ispbench.domain import Contact
from ispbench.domain.clock import parse_utc
from ispbench.gui import icons
from ispbench.gui.context import AppContext
from ispbench.gui.isps.lately import month_name
from ispbench.gui.theme import Tokens
from ispbench.gui.widgets import (
    Card,
    Combo,
    DateBox,
    button,
    column,
    dots,
    hline,
    label,
    row,
)
from ispbench.i18n import language, tr


class ContactDialog(QDialog):
    """Who, when, by which way, and what came out of it."""

    def __init__(self, ctx: AppContext, parent: QWidget, scenario_id: str,
                 old: Contact | None = None, who: str = "isp") -> None:  # fmt: skip
        super().__init__(parent)
        self.ctx, self.scenario_id, self.old = ctx, scenario_id, old
        self.made: Contact | None = None
        name = tr("Mudar o contato") if old else tr("Anotar um contato")
        self.setWindowTitle(name)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(14)
        layout.addWidget(label(name, "h2"))
        layout.addWidget(label(tr(
            "Fica só neste computador, e entra no relatório da reclamação quando você pedir."
        ), "muted"))  # fmt: skip
        form = QFormLayout()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        self.who = self._combo(tr("Com quem"), WHO, old.who if old else who)
        self.channel = self._combo(tr("Por onde"), CHANNELS, old.channel if old else "phone")
        self.when = DateBox(ctx.tokens)
        now = QDateTime.currentDateTime()
        self.when.setMaximumDateTime(now)
        self.when.setDateTime(
            QDateTime.fromSecsSinceEpoch(round(parse_utc(old.at).timestamp())) if old else now
        )
        self.when.setAccessibleName(tr("Quando"))
        self.protocol = QLineEdit(old.protocol if old else "")
        self.protocol.setMaxLength(complaint.MOST_PROTOCOL)
        self.protocol.setPlaceholderText(tr("O número que eles dão"))
        self.protocol.setAccessibleName(tr("Protocolo"))
        self.notes = QPlainTextEdit(old.notes if old else "")
        self.notes.setPlaceholderText(tr("Ex.: prometeram um técnico na quinta"))
        self.notes.setAccessibleName(tr("O que disseram"))
        self.notes.setTabChangesFocus(True)
        self.notes.setFixedHeight(84)
        self.promised = QCheckBox(tr("Deram um prazo"))
        self.until = QDateEdit()
        self.until.setCalendarPopup(True)
        self.until.setDisplayFormat("dd/MM/yyyy" if language() == "pt_BR" else "MMM d, yyyy")
        self.until.setAccessibleName(tr("Prazo"))
        known = QDate.fromString(old.promised_for, Qt.DateFormat.ISODate) if (
            old and old.promised_for) else QDate.currentDate().addDays(5)  # fmt: skip
        self.until.setDate(known)
        self.promised.setChecked(bool(old and old.promised_for))
        self.until.setEnabled(self.promised.isChecked())
        self.promised.toggled.connect(self.until.setEnabled)
        self.solved = QCheckBox(tr("Isso resolveu o problema"))
        self.solved.setChecked(bool(old and old.solved))
        form.addRow(tr("Com quem"), self.who)
        form.addRow(tr("Por onde"), self.channel)
        form.addRow(tr("Quando"), self.when)
        form.addRow(tr("Protocolo"), self.protocol)
        form.addRow(tr("O que disseram"), self.notes)
        form.addRow("", row(self.promised, self.until, None))
        form.addRow("", self.solved)
        layout.addLayout(form)
        layout.addStretch(1)
        self.save = button(tr("Salvar"), "primary", on_click=self._save)
        self.save.setDefault(True)
        layout.addLayout(row(None, button(tr("Cancelar"), on_click=self.reject), self.save))
        self.resize(560, max(layout.totalHeightForWidth(560), layout.sizeHint().height()))

    def _combo(self, name: str, options: Sequence[tuple[str, str]], now: str) -> Combo:
        combo = Combo()
        combo.setAccessibleName(name)
        for value, text in options:
            combo.addItem(tr(text), value)
        combo.setCurrentIndex(max(0, combo.findData(now)))
        return combo

    def _save(self) -> None:
        until: date | None = None
        if self.promised.isChecked():
            until = date.fromisoformat(self.until.date().toString(Qt.DateFormat.ISODate))
        self.made = complaint.write(
            self.ctx.db, self.scenario_id,
            datetime.fromtimestamp(self.when.dateTime().toSecsSinceEpoch(), UTC),
            who=str(self.who.currentData()), channel=str(self.channel.currentData()),
            protocol=self.protocol.text(), notes=self.notes.toPlainText(), promised_for=until,
            solved=self.solved.isChecked(), old=self.old,
        )  # fmt: skip
        self.accept()


def ask_contact(ctx: AppContext, parent: QWidget, scenario_id: str, old: Contact | None = None,
                who: str = "isp") -> bool:  # fmt: skip
    dialog = ContactDialog(ctx, parent, scenario_id, old, who)
    dialog.exec()
    made = dialog.made
    dialog.deleteLater()
    return made is not None


def _picture(icon_name: str, color: str, size: int = 18) -> QLabel:
    picture = QLabel()
    picture.setPixmap(icons.pixmap(icon_name, color, size))
    picture.setFixedWidth(size + 4)
    return picture


def _sentence(t: Tokens, icon_name: str, color: str, text: str, role: str | None = None):  # type: ignore[no-untyped-def]
    del t
    picture = _picture(icon_name, color)
    line = row(picture, spacing=8)
    line.setAlignment(picture, Qt.AlignmentFlag.AlignTop)
    line.addWidget(label(text, role), 1)
    return line


def evidence_card(
    ctx: AppContext,
    side: Side,
    news: News,
    found: Evidence,
    contacts: Sequence[Contact],
    *,
    report: Callable[[], object],
) -> Card:
    t = ctx.tokens
    card = Card(margins=(22, 18, 22, 18))
    month = month_name(news.month.month) if news.month else ""
    if not found.facts:
        card.add(label(tr("Ainda não há o que mostrar"), "h3"))
        for text in found.weak:
            card.add(_sentence(t, "info", t.text_muted, text, "muted"))
        return card
    title = (tr("O que dá para mostrar em {month}") if found.any_bad
             else tr("Em {month}, não há motivo para reclamar"))  # fmt: skip
    card.add(label(title.format(month=month), "h3"))
    for fact in found.facts:
        icon_name, color = ("triangle-alert", t.warning) if fact.bad else ("circle-check", t.ok)
        card.add(_sentence(t, icon_name, color, fact.text))
    if found.weak:
        card.add(label(tr("O que a operadora pode responder"), "label"))
        for text in found.weak:
            card.add(_sentence(t, "info", t.text_muted, text, "muted"))

    def copy() -> None:
        text = complaint.letter(side, news, contacts, month=month)
        QGuiApplication.clipboard().setText(text)
        ctx.say(tr("Texto copiado: cole no site da operadora ou da Anatel."))

    make = button(tr("Fazer o relatório"), icon_name="file-text", tokens=t, on_click=report)
    if found.any_bad:
        card.add(row(button(tr("Copiar o texto da reclamação"), "primary", icon_name="copy",
                            tokens=t, on_click=copy), make, None))  # fmt: skip
    else:
        card.add(row(make, None))
    return card


def steps_card(ctx: AppContext, found: Sequence[Step], note: Callable[[str], object]) -> Card:
    t = ctx.tokens
    card = Card(margins=(22, 18, 22, 18))
    card.add(label(tr("O caminho da reclamação"), "h3"))
    for number, step in enumerate(found, start=1):
        mark = QLabel("✓" if step.done else str(number))
        mark.setFixedSize(28, 28)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        back = t.accent if step.now else (t.surface_alt if not step.done else t.ok)
        ink = t.accent_text if step.now else (t.text_muted if not step.done else t.surface)
        mark.setStyleSheet(f"background: {back}; color: {ink}; border-radius: 14px;"
                           " font-weight: 700;")  # fmt: skip
        mark.setAccessibleName(tr("Feito") if step.done else tr("Passo {n}").format(n=number))
        words = column(label(step.title, "strong"), label(step.text, "small"), spacing=1)
        if step.now and step.key != "answer":
            go = [button(tr("Anotar que reclamei"), icon_name="pencil", tokens=t,
                         on_click=partial(note, step.key))]  # fmt: skip
            if step.key == "regulator":
                go.append(button(tr("Abrir a página da Anatel"), icon_name="external-link",
                                 tokens=t, on_click=partial(QDesktopServices.openUrl,
                                                            ANATEL_PAGE)))  # fmt: skip
            words.addSpacing(4)
            words.addLayout(row(*go, None))
        line = row(mark, spacing=12)
        line.setAlignment(mark, Qt.AlignmentFlag.AlignTop)
        line.addLayout(words, 1)
        card.add(line)
    return card


def diary_card(ctx: AppContext, contacts: Sequence[Contact], *, edit: Callable[[Contact], object],
               delete: Callable[[Contact], object], add: Callable[[], object]) -> Card:  # fmt: skip
    t = ctx.tokens
    card = Card(margins=(22, 18, 22, 18))
    card.add(row(label(tr("Contatos"), "h3", wrap=False), None,
                 button(tr("Anotar um contato"), icon_name="plus", tokens=t,
                        on_click=add)))  # fmt: skip
    if not contacts:
        card.add(label(tr("Anote aqui cada ligação ou conversa, com o protocolo."), "muted"))
        return card
    today = datetime.now().astimezone().date()
    for index, contact in enumerate(contacts):
        if index:
            card.add(hline())
        when = textfmt.when(parse_utc(contact.at).astimezone())
        head = f"{complaint.who_text(contact.who)} · {complaint.channel_text(contact.channel)}"
        words = column(label(head, "strong"), spacing=1)
        details = [when]
        if contact.protocol:
            details.append(tr("protocolo {number}").format(number=contact.protocol))
        words.addWidget(label(" · ".join(details), "small", selectable=True))
        if contact.notes:
            words.addWidget(label(contact.notes))
        if contact.solved:
            words.addLayout(_sentence(t, "circle-check", t.ok, tr("Resolveu."), "small"))
        elif contact.promised_for:
            until = date.fromisoformat(contact.promised_for)
            late = until < today
            text = (tr("O prazo venceu em {day}.") if late else tr("Prazo: {day}.")).format(
                day=textfmt.day(until))  # fmt: skip
            icon_name, color = ("triangle-alert", t.warning) if late else ("info", t.text_muted)
            words.addLayout(_sentence(t, icon_name, color, text, "small"))
        menu = QMenu()
        menu.addAction(tr("Mudar…"), partial(edit, contact))
        menu.addAction(tr("Apagar"), partial(delete, contact))
        line = row(spacing=10)
        line.addLayout(words, 1)
        line.addWidget(dots(menu, tr("Mais ações do contato de {when}").format(when=when), t), 0,
                       Qt.AlignmentFlag.AlignTop)  # fmt: skip
        card.add(line)
    return card


__all__ = ["ContactDialog", "ask_contact", "diary_card", "evidence_card", "steps_card"]
