"""Configurações: language, theme, the speed test, privacy, backup and import, and "Sobre"."""

from __future__ import annotations

import json
import platform
import shutil
from dataclasses import replace
from html import escape
from pathlib import Path

from PySide6.QtCore import QStandardPaths, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QButtonGroup, QFileDialog, QLineEdit, QRadioButton, QWidget

from ispbench import METHOD_VERSION, __version__, paths, textfmt
from ispbench.analysis.diagnosis import VERSION as DIAGNOSIS_VERSION
from ispbench.doctor import Level, Report, run_checks
from ispbench.environment import computer_name
from ispbench.gui import desktop, dialogs
from ispbench.gui.context import AppContext
from ispbench.gui.pages.copies_dialog import CopiesDialog
from ispbench.gui.widgets import (
    CARD_MARGINS,
    Card,
    Combo,
    Page,
    PathLabel,
    button,
    column,
    header,
    hline,
    label,
    link,
    row,
)
from ispbench.i18n import LANGUAGES, N_, tr
from ispbench.storage import copies

THEMES = (("system", N_("Igual ao sistema")), ("light", N_("Claro")), ("dark", N_("Escuro")))
PROVIDERS = (
    ("cloudflare", N_("Cloudflare (padrão)"), N_("Servidores no Brasil; não publica o seu IP.")),
    (
        "ndt7",
        N_("NDT7 do M-Lab"),
        N_("Pesquisa aberta: o M-Lab publica cada resultado junto com o seu IP."),
    ),
    (
        "none",
        N_("Sem teste de velocidade"),
        N_("Mede só latência, perda e DNS; gasta poucos dados."),
    ),
)
NOTIFY_TEXT = (
    ("problems", N_("Só quedas, falhas e o fim da campanha")),
    ("all", N_("Todas as medições")),
    ("none", N_("Nunca")),
)
SYMBOLS = {Level.OK: "✓", Level.INFO: "·", Level.WARNING: "!", Level.ERROR: "✗"}
LICENSES = (
    ("Instrument Sans", "SIL Open Font License 1.1"),
    (N_("Ícones Lucide"), "ISC"),
    ("Qt / PySide6", "LGPL 3"),
    ("Python", "PSF"),
)


class SettingsPage(Page):
    language_changed = Signal()
    theme_changed = Signal()

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx

    def refresh(self) -> None:
        self.clear()
        self.add(header(tr("Configurações")))
        self.add(self._general())
        self.add(self._computer())
        self.add(self._measurement())
        self.add(self._campaigns())
        self.add(self._privacy())
        self.add(self._backup())
        self.add(self._about())
        self.body.addStretch(1)

    # --- sections -------------------------------------------------------------------------------

    def _section(self, title: str, subtitle: str = "") -> Card:
        card = Card(margins=(22, 18, 22, 18))
        card.add(label(title, "h3"))
        if subtitle:
            card.add(label(subtitle, "muted"))
        return card

    def _general(self) -> Card:
        ctx = self.ctx
        card = self._section(tr("Geral"))
        language = Combo()
        language.setAccessibleName(tr("Idioma"))
        for code, name in LANGUAGES.items():
            language.addItem(name, code)
        language.setCurrentIndex(max(0, language.findData(ctx.config.language)))

        def set_language(index: int) -> None:
            ctx.save_config(ctx.config.with_(language=str(language.itemData(index))))
            self.language_changed.emit()

        language.currentIndexChanged.connect(set_language)
        theme = Combo()
        theme.setAccessibleName(tr("Tema"))
        for code, name in THEMES:
            theme.addItem(tr(name), code)
        theme.setCurrentIndex(max(0, theme.findData(ctx.config.theme)))

        def set_theme(index: int) -> None:
            ctx.save_config(ctx.config.with_(theme=str(theme.itemData(index))))
            self.theme_changed.emit()

        theme.currentIndexChanged.connect(set_theme)
        names = [label(tr("Idioma"), wrap=False), label(tr("Tema"), wrap=False)]
        width = max(n.sizeHint().width() for n in names) + 12
        for caption, combo in zip(names, (language, theme), strict=True):
            caption.setFixedWidth(width)
            caption.setBuddy(combo)
            card.add(row(caption, combo, None))
        folder = paths.data_dir()
        where = column(
            label(tr("Pasta dos dados"), "label"),
            PathLabel(str(folder)),
            spacing=2,
        )
        card.add(
            row(
                where,
                None,
                button(
                    tr("Abrir pasta"),
                    on_click=lambda: desktop.open_path(folder),
                ),
            )
        )
        return card

    def _computer(self) -> Card:
        ctx = self.ctx
        card = self._section(
            tr("Este computador"),
            tr(
                "Cada medição guarda em que computador e com que placa de rede foi feita, para "
                "você filtrar e comparar depois."
            ),
        )
        computer, adapter = ctx.this_computer()
        name = QLineEdit(computer.name or "")
        name.setPlaceholderText(computer_name(replace(computer, name=None)))
        name.setAccessibleName(tr("Nome deste computador"))
        name.setMaxLength(60)
        name.setMinimumWidth(260)
        saved = label("", "small")

        def save() -> None:
            wanted = name.text().strip() or None
            known = ctx.db.computers.get(computer.id)
            if wanted == (known.name if known else None):
                return
            if known is None:
                ctx.db.computers.save(computer)
            ctx.db.computers.rename(computer.id, wanted)
            saved.setText(tr("Salvo."))

        name.editingFinished.connect(save)
        card.add(row(label(tr("Nome"), wrap=False), name, saved, None))
        parts = [computer_name(replace(computer, name=None)), computer.cpu]
        if computer.memory_gb:
            parts.append(tr("{n} GB de memória").format(n=computer.memory_gb))
        parts.append(computer.system)
        card.add(label(" · ".join(p for p in parts if p), "muted"))
        if adapter is not None and adapter.name:
            card.add(label(tr("Placa de rede: {name}").format(name=adapter.name), "muted"))
        card.add(
            label(
                tr("Número de série, endereço MAC e nome do computador na rede não são guardados."),
                "small",
            )
        )
        return card

    def _measurement(self) -> Card:
        ctx = self.ctx
        card = self._section(
            tr("Teste de velocidade"),
            tr(
                "Quem mede o download e o upload. A latência e a perda são medidas pelo próprio "
                "app."
            ),
        )
        group = QButtonGroup(card)
        for index, (code, name, detail) in enumerate(PROVIDERS):
            radio = QRadioButton(tr(name))
            radio.setProperty("provider", code)
            radio.setChecked(ctx.config.provider == code)
            radio.setAccessibleDescription(tr(detail))
            group.addButton(radio, index)
            card.add(radio)
            hint = label(tr(detail), "small")
            hint.setContentsMargins(26, 0, 0, 4)
            card.add(hint)

        def chosen(radio: QRadioButton, checked: bool) -> None:
            if not checked:
                return
            code = str(radio.property("provider"))
            consent = ctx.config.ndt7_consent
            if code == "ndt7" and not consent:
                consent = dialogs.confirm(
                    self,
                    tr("Usar o NDT7 do M-Lab?"),
                    tr(
                        "O M-Lab é um projeto de pesquisa aberto. Ele publica cada resultado, com "
                        "o endereço IP de quem testou, numa base pública. Pelo IP é possível "
                        "saber a sua operadora e a sua cidade aproximada."
                    ),
                    tr("Aceito, usar o NDT7"),
                )
                if not consent:
                    for other in group.buttons():
                        other.blockSignals(True)
                        other.setChecked(other.property("provider") == ctx.config.provider)
                        other.blockSignals(False)
                    return
            ctx.save_config(ctx.config.with_(provider=code, ndt7_consent=consent))

        group.buttonToggled.connect(chosen)
        return card

    def _campaigns(self) -> Card:
        ctx = self.ctx
        card = self._section(
            tr("Medições automáticas"),
            tr("Quando uma medição de campanha termina, o app pode avisar na área de trabalho."),
        )
        combo = Combo()
        combo.setAccessibleName(tr("Avisos das campanhas"))
        for value, text in NOTIFY_TEXT:
            combo.addItem(tr(text), value)
        combo.setCurrentIndex(max(0, combo.findData(ctx.config.notify)))
        combo.currentIndexChanged.connect(
            lambda index: ctx.save_config(ctx.config.with_(notify=str(combo.itemData(index))))
        )
        card.add(row(label(tr("Avisar"), wrap=False), combo, None))
        return card

    def _privacy(self) -> Card:
        card = self._section(tr("Privacidade"))
        card.add(
            label(
                tr(
                    "O que fica guardado neste computador: os números de cada medição, a conexão "
                    "(cabo ou Wi-Fi, banda, sinal), os modelos do computador, da placa de rede e "
                    "do roteador, e o que você escreve. O nome da rede Wi-Fi e o endereço do "
                    "roteador ficam à parte e nunca saem nas exportações."
                )
            )
        )
        card.add(
            label(
                tr(
                    "O que nunca é guardado: o seu endereço IP público e a sua localização. "
                    "Nada é enviado para o projeto. Só o servidor do teste de velocidade fica "
                    "sabendo que um teste aconteceu."
                ),
                "muted",
            )
        )
        card.add(
            row(
                None,
                button(
                    tr("Apagar todos os meus dados…"),
                    "danger",
                    on_click=self._erase,
                    tokens=self.ctx.tokens,
                ),
            )
        )
        return card

    def _backup(self) -> Card:
        card = self._section(
            tr("Backup e importação"),
            tr("O arquivo .ispbench leva cenários e medições, sem o nome da rede Wi-Fi."),
        )
        card.add(
            self.fold(
                row(
                    button(tr("Exportar tudo…"), on_click=self._export),
                    button(tr("Importar .ispbench…"), on_click=self._import),
                    link(tr("Importar da ferramenta antiga…"), self._import_legacy),
                    None,
                ),
                inside=CARD_MARGINS,
            )
        )
        card.add(hline())
        found = copies.copies(self.ctx.db.copies_folder)
        words = column(
            label(tr("Cópias automáticas"), "label"),
            label(
                tr("Uma por semana, sozinha; as quatro últimas ficam guardadas neste computador.")
                if not found
                else tr("Uma por semana, sozinha. A última: {when}, com {runs}.").format(
                    when=textfmt.ago(found[0].made_at.astimezone()),
                    runs=textfmt.runs(found[0].runs),
                ),
                "muted",
            ),
            spacing=2,
        )
        back = button(tr("Voltar a uma cópia…"), on_click=self._go_back)
        back.setEnabled(bool(found))
        line = row(back)
        line.insertLayout(0, words, 1)
        card.add(self.fold(line, inside=CARD_MARGINS))
        return card

    def _go_back(self) -> None:
        if self._busy():
            return
        dialog = CopiesDialog(self.ctx, self)
        if dialog.exec() != CopiesDialog.DialogCode.Accepted or dialog.chosen is None:
            return
        try:
            self.ctx.go_back_to(dialog.chosen.path)
        except (copies.BadCopyError, OSError) as exc:
            dialogs.inform(self, tr("Não deu para voltar a esta cópia"), str(exc), error=True)
            return
        dialogs.inform(
            self,
            tr("Pronto"),
            tr(
                "O app voltou a ter {runs}. O que havia antes também ficou guardado como cópia."
            ).format(runs=textfmt.runs(dialog.chosen.runs)),
        )

    def _about(self) -> Card:
        card = self._section(tr("Sobre"))
        versions = [
            tr("Aplicativo {v}").format(v=__version__),
            tr("Banco de dados {v}").format(v=self.ctx.db.schema_version),
            tr("Metodologia {v}").format(v=METHOD_VERSION),
            tr("Diagnóstico {v}").format(v=DIAGNOSIS_VERSION),
        ]
        card.add(label(" · ".join(versions), "muted", selectable=True))
        self.checks = label("", rich=True, selectable=True)
        self.checks.setAccessibleName(tr("Resultado da verificação do computador"))
        self.checks.hide()
        card.add(self.checks)
        card.add(
            row(
                button(tr("Verificar este computador"), on_click=self._check),
                button(tr("Copiar diagnóstico"), on_click=self._copy),
                None,
            )
        )
        card.add(label(tr("Licenças de terceiros"), "label"))
        for name, license_name in LICENSES:
            card.add(label(f"{tr(name)}: {license_name}", "small"))
        card.add(
            label(
                "<a href='https://github.com/Canela-san/isp-benchmark-suite'>"
                "github.com/Canela-san/isp-benchmark-suite</a>",
                "small",
                rich=True,
            )
        )
        return card

    # --- actions --------------------------------------------------------------------------------

    def _check(self) -> None:
        t = self.ctx.tokens
        report = run_checks()
        colors = {
            Level.OK: t.ok,
            Level.INFO: t.info,
            Level.WARNING: t.warning,
            Level.ERROR: t.error,
        }
        rows = []
        for check in report.checks:
            hint = (
                f"<br><span style='color:{t.text_muted}'>{escape(check.hint)}</span>"
                if check.hint
                else ""
            )
            rows.append(
                "<tr>"
                f"<td style='color:{colors[check.level]}; font-weight:700; padding-right:10px'>"
                f"{SYMBOLS[check.level]}</td>"
                f"<td style='padding-bottom:8px'><b>{escape(check.title)}</b><br>"
                f"{escape(check.detail)}{hint}</td></tr>"
            )
        self.checks.setText(f"<table cellspacing='0'>{''.join(rows)}</table>")
        self.checks.show()

    def _copy(self) -> None:
        report: Report = run_checks()
        data = report.as_dict()
        data["database"] = self.ctx.db.schema_version
        data["platform"] = platform.platform()
        clipboard = QGuiApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(json.dumps(data, ensure_ascii=False, indent=2))
        dialogs.inform(
            self, tr("Diagnóstico copiado"), tr("Cole numa mensagem ou issue para pedir ajuda.")
        )

    def _documents(self) -> str:
        return QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)

    def _export(self) -> None:
        from datetime import datetime

        from ispbench.exchange.ispbench_file import ExportOptions, export_file

        default = (
            Path(self._documents() or Path.home())
            / f"ispbench-{datetime.now().astimezone():%Y-%m-%d}.ispbench"
        )
        chosen, _ = QFileDialog.getSaveFileName(
            self, tr("Exportar tudo"), str(default), tr("Arquivo do ISP Bench (*.ispbench)")
        )
        if not chosen:
            return
        target = Path(chosen)
        if target.suffix != ".ispbench":
            target = target.with_suffix(".ispbench")
        try:
            result = export_file(
                self.ctx.db, target, ExportOptions(trim_route_hops=self.ctx.config.trim_route_hops)
            )
        except (OSError, ValueError) as exc:
            dialogs.inform(self, tr("Não deu para exportar"), escape(str(exc)), error=True)
            return
        dialogs.inform(
            self,
            tr("Exportado"),
            tr("{runs} medições de {scenarios} cenários em {path}.").format(
                runs=result.runs, scenarios=result.scenarios, path=escape(str(result.path))
            ),
        )

    def _import(self) -> None:
        from ispbench.exchange.ispbench_file import InvalidExportError, import_file

        if self._busy():
            return
        chosen, _ = QFileDialog.getOpenFileName(
            self, tr("Importar arquivo"), self._documents(), tr("Arquivo do ISP Bench (*.ispbench)")
        )
        if not chosen:
            return
        try:
            result = import_file(self.ctx.db, Path(chosen))
        except (InvalidExportError, OSError, ValueError) as exc:
            dialogs.inform(
                self,
                tr("Arquivo recusado"),
                tr("Nada foi importado: {reason}").format(reason=escape(str(exc))),
                error=True,
            )
            return
        self.ctx.data_changed.emit()
        dialogs.inform(
            self,
            tr("Importado"),
            tr(
                "{runs} medições novas ({existing} já existiam), {scenarios} cenários novos."
            ).format(
                runs=result.runs_added,
                existing=result.runs_existing,
                scenarios=len(result.scenarios_added),
            ),
        )

    def _import_legacy(self) -> None:
        from ispbench.legacy import import_files

        if self._busy():
            return
        chosen, _ = QFileDialog.getOpenFileNames(
            self,
            tr("Importar da ferramenta antiga"),
            self._documents(),
            tr("Arquivos da ferramenta antiga (*.jsonl)"),
        )
        if not chosen:
            return
        try:
            results = import_files([Path(c) for c in chosen], self.ctx.db)
        except (OSError, ValueError) as exc:
            dialogs.inform(self, tr("Não deu para importar"), escape(str(exc)), error=True)
            return
        self.ctx.data_changed.emit()
        added = sum(r.runs_added for r in results)
        errors = sum(len(r.errors) for r in results)
        text = tr("{n} medições importadas de {files} arquivos.").format(
            n=added, files=len(results)
        )
        if errors:
            text += " " + tr("{n} linhas com erro foram puladas.").format(n=errors)
        dialogs.inform(self, tr("Importado"), text)

    def _busy(self) -> bool:
        """What replaces or erases data waits for a run that is about to write its own."""
        if self.ctx.measuring():
            dialogs.inform(
                self,
                tr("Uma medição está em andamento"),
                tr("Espere ela terminar, ou cancele, e tente de novo."),
            )
            return True
        return False

    def _erase(self) -> None:
        if self._busy():
            return
        if not dialogs.confirm_typed(
            self,
            tr("Apagar todos os seus dados?"),
            tr(
                "Todos os cenários e medições saem deste computador. Faça um backup antes se "
                "quiser guardar alguma coisa. Não dá para desfazer."
            ),
            tr("apagar"),
            tr("Apagar tudo"),
        ):
            return
        self.ctx.unschedule()
        self.ctx.db.erase_all()
        # Copies made before each database upgrade hold the same measurements.
        shutil.rmtree(self.ctx.db_path.parent / "backups", ignore_errors=True)
        self.ctx.set_active(None)
        self.ctx.data_changed.emit()
        dialogs.inform(
            self, tr("Dados apagados"), tr("Todos os cenários e medições foram apagados.")
        )


__all__ = ["QWidget", "Qt", "SettingsPage"]
