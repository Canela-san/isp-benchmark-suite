"""The whole backup on the screen: making one, opening one, and the copies the app makes by itself
(``exchange.whole``, ``storage.copies``)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from html import escape
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QCoreApplication, QObject, QStandardPaths, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QFileDialog,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from ispbench import textfmt
from ispbench.config import Config
from ispbench.domain.clock import parse_utc
from ispbench.exchange import whole
from ispbench.exchange.whole import SUFFIX, Joined, Opened, Saved
from ispbench.gui import desktop, dialogs
from ispbench.gui.away import Away
from ispbench.gui.context import AppContext
from ispbench.gui.pages.copies_dialog import CopiesDialog
from ispbench.gui.widgets import (
    CARD_MARGINS,
    Card,
    PathLabel,
    button,
    column,
    hline,
    label,
    link,
    row,
)
from ispbench.i18n import tr, trn
from ispbench.storage import Database, copies
from ispbench.storage.archive import Inside
from ispbench.storage.copies import Kind

if TYPE_CHECKING:
    from ispbench.gui.pages.settings import SettingsPage

type Job = Callable[[Database], Callable[[], object]]
"""Something to do away from the screen, and what to do on the screen with what came of it."""


def in_words(inside: Inside) -> str:
    """``2 cenários, 228 medições e 1 planta``."""
    scenarios = trn("{n} cenário", "{n} cenários", inside.scenarios).format(n=inside.scenarios)
    plans = trn("{n} planta", "{n} plantas", inside.plans).format(n=inside.plans)
    return tr("{scenarios}, {runs} e {plans}").format(
        scenarios=scenarios, runs=textfmt.runs(inside.runs), plans=plans
    )


class BackupDialog(QDialog):
    """What a backup has, and what to do with it."""

    JOIN, REPLACE, PLANS = range(3)

    def __init__(self, parent: QWidget, opened: Opened, here: Inside) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Abrir backup"))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(12)
        made = opened.inside.made_at
        when = textfmt.when(parse_utc(made).astimezone(), year=True) if made else opened.path.name
        layout.addWidget(label(tr("Backup de {when}").format(when=when), "h2"))
        layout.addWidget(label(tr("Tem {what}.").format(what=in_words(opened.inside))))
        layout.addWidget(label(tr("Aqui há {what}.").format(what=in_words(here)), "muted"))
        layout.addSpacing(4)
        self.group = QButtonGroup(self)
        self.settings = QCheckBox(tr("Trazer também as configurações do app"))
        self.settings.setChecked(True)
        empty = not (here.scenarios or here.runs or here.plans)
        choices = [
            (self.JOIN, tr("Juntar com o que há aqui"),
             tr("Traz o que falta. O que já está aqui não muda.")),
            (self.REPLACE, tr("Trocar tudo pelo backup"),
             tr("Fica igual ao dia do backup. O que há agora vira uma cópia antes, então dá para "
                "desfazer.")),
        ]  # fmt: skip
        if opened.inside.plans:
            text = tr("Com a imagem ao fundo. O Mapa a oferece a um cenário sem planta.")
            choices.append((self.PLANS, tr("Trazer só a planta da casa"), text))
        for number, title, text in choices:
            choice = QRadioButton(title)
            choice.setAccessibleDescription(text)
            self.group.addButton(choice, number)
            layout.addWidget(choice)
            hint = label(text, "small")
            hint.setContentsMargins(26, 0, 0, 4)
            layout.addWidget(hint)
            if number == self.REPLACE and opened.config is not None:
                aside = row(self.settings)
                aside.setContentsMargins(26, 0, 0, 6)
                layout.addLayout(aside)
        self.group.idToggled.connect(self._changed)
        first = self.REPLACE if empty else self.JOIN
        self.group.button(first).setChecked(True)
        self._changed()
        layout.addStretch(1)
        layout.addLayout(row(
            None, button(tr("Cancelar"), on_click=self.reject),
            button(tr("Continuar"), "primary", on_click=self.accept),
        ))  # fmt: skip
        self.ensurePolished()
        self.setMinimumWidth(520)
        self.setMinimumHeight(layout.totalHeightForWidth(520))

    def _changed(self, *_: object) -> None:
        self.settings.setEnabled(self.way == self.REPLACE)

    @property
    def way(self) -> int:
        return self.group.checkedId()


class Backups(QObject):
    """The part of Configurações that looks after the data."""

    changed = Signal()
    """The card has something else to say."""

    def __init__(self, ctx: AppContext, page: SettingsPage) -> None:
        super().__init__(page)
        self.ctx = ctx
        self.page = page
        self.doing = ""
        """What is going on, in words; empty when nothing is."""
        self.broke = False
        self.away: Away[Job, Callable[[], object]] = Away(
            ctx.db_path, lambda db, job: job(db), self, name="ispbench-backup"
        )
        self.away.answered.connect(self._done)
        self.away.failed.connect(self._failed)

    def shut_down(self) -> None:
        self.away.close()

    def settled(self) -> bool:
        """Waits for what is being done. False when it did not work: whoever asked for a backup
        before erasing must not lose the data because of a full pen drive."""
        while self.doing:
            self.away.wait()
            QCoreApplication.processEvents()
        return not self.broke

    def _start(self, doing: str, job: Job) -> None:
        self.doing, self.broke = doing, False
        self.away.ask(job)
        self.changed.emit()

    def _done(self, then: Callable[[], object]) -> None:
        self.doing = ""
        self.changed.emit()
        then()

    def _failed(self, why: str) -> None:
        self.doing, self.broke = "", True
        self.changed.emit()
        dialogs.inform(self.page, tr("Não deu certo"),
                       tr("Nada mudou nos seus dados: {reason}").format(reason=escape(why)),
                       error=True)  # fmt: skip

    # --- the card -------------------------------------------------------------------------------

    def card(self) -> Card:
        ctx = self.ctx
        card = Card(margins=(22, 18, 22, 18))
        card.add(label(tr("Backup"), "h3"))
        card.add(label(tr(
            "Tudo num arquivo só, pequeno e conferido: medições, a planta com a imagem, painéis, "
            "filtros, contatos, preços e configurações. É para você guardar. Para mandar a alguém, "
            "use Exportar, que deixa de fora o que é particular."
        ), "muted"))  # fmt: skip
        make = button(self.doing or tr("Fazer backup…"), "primary", on_click=self.save)
        bring = button(tr("Abrir um backup…"), on_click=lambda: self.open())
        for each in (make, bring):
            each.setEnabled(not self.doing and not ctx.example)
        card.add(self.page.fold(row(make, bring, None), inside=CARD_MARGINS))
        card.add(hline())
        folder = ctx.db.copies_folder
        found = copies.copies(folder)
        if found:
            text = tr("Uma por semana, sozinha. A última: {when}, com {runs}. Ocupam {size}.")
            text = text.format(
                when=textfmt.ago(found[0].made_at.astimezone()), runs=textfmt.runs(found[0].runs),
                size=textfmt.file_size(copies.size(folder)),
            )  # fmt: skip
        else:
            text = tr("Uma por semana, sozinha; as quatro últimas ficam neste computador.")
        back = button(tr("Voltar a uma cópia…"), on_click=self.go_back)
        back.setEnabled(bool(found) and not self.doing)
        line = row(back)
        line.insertLayout(
            0, column(label(tr("Cópias automáticas"), "label"), label(text, "muted"), spacing=2), 1
        )
        card.add(self.page.fold(line, inside=CARD_MARGINS))
        card.add(self._elsewhere())
        return card

    def _elsewhere(self) -> QWidget:
        """Also in a pen drive or in the folder of a cloud."""
        chosen = self.ctx.config.copies_to
        holder = QWidget()
        words = column(label(tr("Também em outra pasta"), "label"), spacing=2)
        choose = button(tr("Trocar pasta…") if chosen else tr("Escolher pasta…"),
                        on_click=self.choose_folder)  # fmt: skip
        choose.setEnabled(not self.ctx.example)
        line = row(choose)
        if chosen:
            words.addWidget(PathLabel(chosen))
            there = Path(chosen).is_dir()
            words.addWidget(label(
                tr("A cópia da semana também vai para lá.") if there
                else tr("Ela não está ligada agora. A cópia vai quando ela voltar."), "small",
            ))  # fmt: skip
            line.addWidget(link(tr("Parar"), lambda: self._send_to("")))
        else:
            words.addWidget(label(tr(
                "Um pendrive ou uma pasta da nuvem, para o caso de o computador falhar."
            ), "muted"))  # fmt: skip
        line.insertLayout(0, words, 1)
        holder.setLayout(self.page.fold(line, inside=CARD_MARGINS))
        return holder

    # --- making ---------------------------------------------------------------------------------

    def save(self) -> None:
        documents = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.DocumentsLocation
        )
        name = f"ISP Bench {datetime.now().astimezone():%Y-%m-%d}{SUFFIX}"
        chosen, _ = QFileDialog.getSaveFileName(
            self.page, tr("Fazer backup"), str(Path(documents or Path.home()) / name),
            tr("Backup do ISP Bench (*{suffix})").format(suffix=SUFFIX),
        )  # fmt: skip
        if chosen:
            self.save_to(Path(chosen))

    def save_to(self, path: Path) -> None:
        def job(db: Database) -> Callable[[], object]:
            saved = whole.save(db, path)
            return lambda: self._saved(saved)

        self._start(tr("Fazendo e conferindo…"), job)

    def _saved(self, saved: Saved) -> None:
        self.ctx.say(
            tr("Backup pronto e conferido: {what}, em {size}.").format(
                what=in_words(saved.inside), size=textfmt.file_size(saved.size)
            ),
            tr("Abrir a pasta"), lambda: desktop.open_path(saved.path.parent),
        )  # fmt: skip

    # --- opening --------------------------------------------------------------------------------

    def open(self, path: Path | None = None) -> None:
        if self.doing or self.page.busy():
            return
        if path is None:
            documents = QStandardPaths.writableLocation(
                QStandardPaths.StandardLocation.DocumentsLocation
            )
            chosen, _ = QFileDialog.getOpenFileName(
                self.page, tr("Abrir backup"), documents,
                tr("Backup do ISP Bench (*{suffix})").format(suffix=f"{SUFFIX} *.db"),
            )  # fmt: skip
            if not chosen:
                return
            path = Path(chosen)
        file = path

        def job(_: Database) -> Callable[[], object]:
            opened = whole.open_backup(file)
            return lambda: self._ask(opened)

        self._start(tr("Conferindo o arquivo…"), job)

    def _ask(self, opened: Opened) -> None:
        from ispbench.storage import archive

        dialog = BackupDialog(self.page, opened, archive.count(self.ctx.db.conn))
        if dialog.exec() != BackupDialog.DialogCode.Accepted or self.page.busy():
            opened.close()
            return
        way = dialog.way
        settings = dialog.settings.isChecked() and opened.config is not None

        def job(db: Database) -> Callable[[], object]:
            """The copy to go back to is what takes time: it is made away from the screen."""
            try:
                undo = copies.make(db.conn, db.copies_folder, Kind.UNDO)
                if way == BackupDialog.REPLACE:
                    return lambda: self._replace(opened, undo, settings=settings)
                if way == BackupDialog.JOIN:
                    joined = whole.join(db, opened)
                else:
                    joined = Joined(plans=len(whole.bring_plans(db, opened)))
            except BaseException:
                opened.close()
                raise
            opened.close()
            return lambda: self._joined(joined, undo)

        self._start(tr("Trazendo os dados…"), job)

    def _replace(self, opened: Opened, undo: Path, *, settings: bool) -> None:
        mine = self.ctx.config
        with opened:
            self.ctx.go_back_to(opened.database, undo=undo)
        if settings and opened.config is not None:
            self.page.take_config(opened.config.with_(copies_to=mine.copies_to, onboarded=True))
        self.ctx.did(tr("O backup está no lugar"), lambda: self._undo(undo, mine))

    def _undo(self, undo: Path, mine: Config) -> None:
        self.ctx.go_back_to(undo)
        self.page.take_config(mine)

    def _joined(self, joined: Joined, undo: Path) -> None:
        self.ctx.db.forget()
        self.ctx.data_changed.emit()
        if joined == Joined():
            self.ctx.say(tr("Tudo o que o backup tem já estava aqui."))
            return
        what = in_words(Inside(scenarios=joined.scenarios, runs=joined.runs, plans=joined.plans))
        self.ctx.did(tr("Vieram do backup: {what}").format(what=what),
                     lambda: self.ctx.go_back_to(undo))  # fmt: skip

    # --- the automatic ones ---------------------------------------------------------------------

    def go_back(self) -> None:
        if self.page.busy():
            return
        dialog = CopiesDialog(self.ctx, self.page)
        if dialog.exec() != CopiesDialog.DialogCode.Accepted or dialog.chosen is None:
            return
        try:
            self.ctx.go_back_to(dialog.chosen.path)
        except (copies.BadCopyError, OSError) as exc:
            dialogs.inform(self.page, tr("Não deu para voltar a esta cópia"), str(exc), error=True)
            return
        self.ctx.say(tr(
            "O app voltou a ter {runs}. O que havia antes também ficou guardado como cópia."
        ).format(runs=textfmt.runs(dialog.chosen.runs)))  # fmt: skip

    def choose_folder(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self.page, tr("Pasta para as cópias"),
                                                  self.ctx.config.copies_to)  # fmt: skip
        if chosen:
            self._send_to(chosen)

    def _send_to(self, folder: str) -> None:
        self.ctx.save_config(self.ctx.config.with_(copies_to=folder))
        self.changed.emit()
        if not folder:
            return

        def job(db: Database) -> Callable[[], object]:
            """The first one goes now: whoever chose the folder wants to see it there."""
            if not any(c.kind is Kind.AUTO for c in copies.copies(db.copies_folder)):
                copies.make(db.conn, db.copies_folder, Kind.AUTO)
            sent = copies.send(db.copies_folder, Path(folder))
            text = tr("A cópia já está lá: {name}").format(name=sent.name) if sent else ""
            return lambda: self.ctx.say(text) if text else None

        self._start(tr("Copiando…"), job)


__all__ = ["BackupDialog", "Backups", "in_words"]
