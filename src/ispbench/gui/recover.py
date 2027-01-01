"""The data does not open: what happened and the ways out, instead of an app that does not start."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QWidget

from ispbench import textfmt, updates
from ispbench.gui import desktop, dialogs
from ispbench.gui.context import AppContext
from ispbench.i18n import tr
from ispbench.storage import (
    Database,
    SchemaTooNewError,
    SchemaTooOldError,
    copies,
    migrations,
    salvage,
)

RESCUE, COPY, CLEAN = "rescue", "copy", "clean"


def open_data(make: Callable[[], AppContext], db_path: Path) -> AppContext | None:
    """The context of the app, after as many tries as the person wants. ``None``: they gave up."""
    if salvage.open_mark(db_path).exists() and not salvage.is_whole(db_path):
        if not repair(None, db_path):
            return None
        salvage.open_mark(db_path).unlink(missing_ok=True)
    while True:
        try:
            return make()
        except SchemaTooNewError:
            _newer()
            return None
        except SchemaTooOldError:
            _older()
            return None
        except sqlite3.OperationalError as exc:
            # A full disk, a folder without permission, a file in use: the data is fine.
            if not _again(str(exc)):
                return None
        except sqlite3.DatabaseError:
            if not repair(None, db_path):
                return None
        except OSError as exc:
            if not _again(str(exc)):
                return None


def _parent() -> QWidget:
    """A dialog needs one, and there is no window yet."""
    return QWidget()


def _newer() -> None:
    parent = _parent()
    choice = dialogs.ask(
        parent, tr("Seus dados são de uma versão mais nova"),
        tr("Este ISP Bench é mais antigo do que o que mediu por último, e não entende os dados. "
           "Nada foi mudado. Instale a versão mais nova para abrir."),
        [(tr("Abrir a página"), "primary"), (tr("Fechar"), None)],
        icon_name="circle-exclamation-point", tone="info",
    )  # fmt: skip
    if choice == 0:
        desktop.open_url(updates.PAGE)


def _older() -> None:
    parent = _parent()
    choice = dialogs.ask(
        parent, tr("Seus dados são de uma versão anterior à 0.9"),
        tr("Nada foi mudado, e nada se perde. Instale a 0.9.1 e abra o app uma vez: ela atualiza "
           "os dados. Depois, instale esta versão de novo."),
        [(tr("Baixar a 0.9.1"), "primary"), (tr("Fechar"), None)],
        icon_name="circle-exclamation-point", tone="info",
    )  # fmt: skip
    if choice == 0:
        desktop.open_url(migrations.BRIDGE)


def _again(reason: str) -> bool:
    parent = _parent()
    return dialogs.ask(
        parent, tr("Não deu para abrir os seus dados"),
        tr("Eles não foram mudados. Pode ser o disco cheio, a pasta sem permissão ou outro "
           "programa usando o arquivo. O sistema disse: {reason}").format(reason=reason),
        [(tr("Tentar de novo"), "primary"), (tr("Fechar"), None)],
        icon_name="circle-x", tone="error",
    ) == 0  # fmt: skip


def repair(parent: QWidget | None, db_path: Path) -> bool:
    """Of a damaged file. Whatever is chosen, it stays on the disk with another name."""
    folder = db_path.parent / "backups"
    found = copies.copies(folder)
    choices = [(tr("Recuperar o que der"), RESCUE)]
    text = tr("O arquivo com as medições está danificado, em geral por falta de energia ou defeito "
              "no disco. Ele será guardado com outro nome, aconteça o que acontecer.")  # fmt: skip
    if found:
        newest = found[0]
        text += " " + tr("Há uma cópia de {when}, com {runs}.").format(
            when=textfmt.when(newest.made_at.astimezone(), year=True),
            runs=textfmt.runs(newest.runs))  # fmt: skip
        choices.append((tr("Voltar à cópia"), COPY))
    choices.append((tr("Começar do zero"), CLEAN))
    owner = parent or _parent()
    looks = [(name, "primary" if key == RESCUE else None) for name, key in choices]
    chosen = dialogs.ask(owner, tr("Seus dados precisam de conserto"), text,
                         [*looks, (tr("Fechar"), None)], icon_name="circle-exclamation-point",
                         tone="error")  # fmt: skip
    if chosen is None or not 0 <= chosen < len(choices):
        return False
    what = choices[chosen][1]
    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        said = _do(what, db_path, folder, found)
    except (sqlite3.Error, OSError, copies.BadCopyError) as exc:
        QApplication.restoreOverrideCursor()
        dialogs.inform(owner, tr("Não deu certo"), str(exc), error=True)
        return False
    QApplication.restoreOverrideCursor()
    dialogs.inform(owner, tr("Pronto"), said)
    return True


def _do(what: str, db_path: Path, folder: Path, found: list[copies.Copy]) -> str:
    damaged = salvage.set_aside(db_path)
    where = tr("O arquivo danificado ficou em {path}.").format(path=damaged)
    if what == CLEAN:
        return where
    if what == COPY:
        with Database.open(db_path) as db:
            copies.restore(db, found[0].path, folder)
        return (
            tr("O app voltou a ter {runs}.").format(runs=textfmt.runs(found[0].runs)) + " " + where
        )
    try:
        rescued = salvage.rescue(damaged, db_path)
    except sqlite3.DatabaseError:
        db_path.unlink(missing_ok=True)
        damaged.rename(db_path)  # as it was: there may still be a copy to go back to
        raise
    return tr("Foram recuperados {runs} e {plans} plantas da casa.").format(
        runs=textfmt.runs(rescued.runs), plans=rescued.plans) + " " + where  # fmt: skip


__all__ = ["open_data", "repair"]
