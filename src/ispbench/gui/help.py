"""F1: the help inside the app (docs/plano/13, 13.7). First the questions of the screen the person
is on, then the rest, the words and the keys. It works without internet and stays open beside the
window."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QLineEdit,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ispbench.explore.filters import plain
from ispbench.gui import desktop, icons
from ispbench.gui.theme import Tokens
from ispbench.gui.widgets import HELP, button, clear_layout, label, link, row, within_screen
from ispbench.i18n import N_, language, tr

METHOD = "https://canela-san.github.io/isp-benchmark-suite/metodologia/"
LEAST_LETTERS = 2


@dataclass(frozen=True, slots=True)
class Question:
    screens: tuple[str, ...]
    ask: str
    answer: str
    words: str = ""
    """More to find it by."""


QUESTIONS = (
    # --- the first steps
    Question(("home",), N_("Como faço a primeira medição?"),
        N_("No Início, clique em Testar agora. Feche downloads e vídeos antes: o que os outros "
           "usam da internet sai do resultado. O teste padrão leva uns 4 minutos e o rápido, 1.")),
    Question(("home", "history", "isps"), N_("Meço pelo cabo ou pelo Wi-Fi?"),
        N_("Para julgar a operadora, pelo cabo: o Wi-Fi tem limites dele e esconde os da internet. "
           "Para saber onde a casa pega bem, pelo Wi-Fi. O app guarda os dois separados no mesmo "
           "cenário.")),
    Question(("home",), N_("A internet está ruim agora. O que faço?"),
        N_("Clique em Está lento agora? no Início. Em cerca de 1 minuto o app diz se o problema "
           "está no Wi-Fi, no roteador, no DNS ou na operadora, e o que tentar primeiro."),
        N_("lento travando diagnóstico")),
    Question(("scenarios", "home"), N_("Quando preciso de outro cenário?"),
        N_("Quando muda a operadora ou a casa. Trocar de cômodo, de cabo para Wi-Fi ou de "
           "roteador não pede cenário novo: isso fica anotado em cada medição."),
        N_("perfil casa operadora")),
    Question(("home", "campaigns"), N_("Uma medição só já serve?"),
        N_("Ela mostra o momento. A internet muda com a hora e com o dia, então para concluir algo "
           "o app pede pelo menos 5 dias de cada lado. Uma campanha junta isso sozinha.")),
    # --- the map
    Question(("map",), N_("Como desenho a minha casa?"),
        N_("Escolha a parede, clique onde ela começa, digite o tamanho em metros, como 3,543, e "
           "aperte Enter. Feche o contorno e os cômodos aparecem. Depois ponha portas, janelas e o "
           "roteador."),
        N_("planta parede medida")),
    Question(("map",), N_("Como meço o Wi-Fi da casa?"),
        N_("Leve o computador a um lugar, clique nele na planta e em Medir aqui. São uns 20 "
           "segundos parado. Medir a casa toda leva você de um lugar ao outro.")),
    Question(("map",), N_("Por que uma parte da casa está sem cor?"),
        N_("Porque ninguém mediu por perto. A cor é uma estimativa entre os pontos medidos, e o "
           "app não pinta onde seria chute: ela é cheia até 3 metros de um ponto e acaba a 7.")),
    Question(("map",), N_("Dá para confiar na simulação e no melhor lugar?"),
        N_("Ela começa com paredes típicas e aprende com o que você mede. Com 5 lugares ou mais, a "
           "tela diz quanto costuma errar. Leve o roteador para lá, meça de novo e compare: a "
           "medição vale mais do que a conta."),
        N_("simular roteador ap estimativa")),
    Question(("map",), N_("A planta ficou cheia de textos. Como limpo?"),
        N_("O botão Mostrar liga e desliga cada tipo: medidas, nomes, móveis e números dos "
           "pontos. A escolha fica guardada."),
        N_("esconder poluído")),
    # --- campaigns and outages
    Question(("home", "campaigns", "map"), N_("Por que a minha medição precisa esperar?"),
        N_("O computador mede uma coisa de cada vez, senão uma atrapalha a outra. Quando uma "
           "campanha está medindo, o app mostra quanto falta, e a sua começa sozinha em seguida. "
           "Com pressa, clique em Medir agora. Com o cabo e o Wi-Fi ligados, a campanha pode medir "
           "pelos dois, e aí leva uns 8 minutos."),
        N_("ocupado andamento fila espera interromper")),
    Question(("campaigns",), N_("O app precisa ficar aberto para a campanha medir?"),
        N_("Não. O computador precisa estar ligado e com você conectado à sua conta. Se ele estava "
           "desligado na hora, mede uma vez quando voltar e segue dali.")),
    Question(("campaigns",), N_("A campanha atrapalha quem está usando a internet?"),
        N_("O teste de velocidade ocupa a conexão por alguns segundos. Em Regras para não "
           "atrapalhar, nas Configurações, você marca horários sem teste e pede para esperar a "
           "rede ficar livre."),
        N_("consumo dados limite")),
    Question(("outages",), N_("O que o vigia de quedas faz?"),
        N_("Manda um sinal pequeno por segundo, mesmo com o app fechado, e anota cada vez que a "
           "internet some. Gasta cerca de 20 MB por dia.")),
    Question(("outages",), N_("Como o app sabe de quem foi a queda?"),
        N_("Se o roteador para de responder, o problema foi na casa. Se ele responde e a internet "
           "não, foi da operadora para fora."),
        N_("culpa operadora roteador")),
    # --- the history
    Question(("history",), N_("Uma medição saiu errada. O que faço com ela?"),
        N_("Desconsiderar tira a medição das médias e a deixa no histórico. Apagar manda para a "
           "lixeira, que guarda por 30 dias. Ctrl+Z desfaz os dois."),
        N_("excluir falha")),
    Question(("history",), N_("Medi no cenário ou no cômodo errado. Preciso refazer?"),
        N_("Não. Selecione as medições no Histórico e mude o cenário ou o cômodo de todas de uma "
           "vez."),
        N_("trocar mover corrigir")),
    # --- the analysis
    Question(("compare",), N_("Como ponho várias conexões no mesmo gráfico?"),
        N_("Escolha o que separa os lados: operadora, meio, cômodo, e assim por diante. Cada lado "
           "vira uma linha. Os filtros valem para todos.")),
    Question(("compare", "isps"), N_("O que quer dizer inconclusivo?"),
        N_("Que a diferença vista ainda pode ser sorte. O app diz quantos dias devem bastar. Se o "
           "resultado for Sem diferença relevante, aí sim: os dois são iguais na prática."),
        N_("certeza dias")),
    Question(("compare",), N_("Dá para comparar só o que foi medido pelo cabo?"),
        N_("Sim, com o filtro Só cabo. Ele também está no Histórico."),
        N_("filtro wifi")),
    # --- the ISPs
    Question(("isps",), N_("Como comparo com a operadora de um amigo?"),
        N_("Em Operadoras, use Medir na outra casa. O app monta um arquivo com tudo pronto para o "
           "computador dele, e as medições voltam em outro arquivo, que você arrasta para a "
           "janela. O ideal é levar o mesmo computador e medir pelo cabo."),
        N_("casa kit trocar")),
    Question(("isps",), N_("Como reclamo com a operadora?"),
        N_("Na aba Reclamar, o app escreve o texto com o que foi medido e gera o relatório. Anote "
           "ali cada contato e o protocolo: eles vão junto."),
        N_("anatel protocolo")),
    # --- the rest
    Question(("lan",), N_("Para que serve medir entre dois computadores?"),
        N_("Para testar só a sua rede, sem a operadora no meio. Se entre os dois a velocidade já é "
           "baixa, o limite é o Wi-Fi, o cabo ou o roteador.")),
    Question(("sitting", "home"), N_("Como descubro por que o jogo ou a reunião trava?"),
        N_("Antes de começar, clique em Vou jogar ou Vou entrar numa reunião. O app acompanha de "
           "leve e explica cada travada no fim: Wi-Fi, roteador, operadora ou o servidor."),
        N_("lag ping")),
    Question(("settings",), N_("Como faço um backup de tudo?"),
        N_("Em Configurações, na parte Backup, clique em Fazer backup. Sai um arquivo pequeno "
           "com as medições, a planta, os painéis e as configurações. Ele é seu: para mandar "
           "medições a alguém, exporte um .ispbench, que não leva nomes de rede."),
        N_("cópia segurança salvar")),
    Question(("settings",), N_("O app manda os meus dados para algum lugar?"),
        N_("Não. As medições ficam neste computador. Os testes falam só com os servidores que "
           "medem, e nada do que foi medido vai junto."),
        N_("privacidade")),
)  # fmt: skip

KEYS = (
    ("F1", N_("Esta ajuda")),
    ("Ctrl+K", N_("Ir para, fazer ou achar")),
    (N_("Ctrl+1 a Ctrl+0"), N_("As telas, na ordem do menu")),
    ("Ctrl+T", N_("Testar agora")),
    (N_("Alt+←"), N_("Voltar para onde estava")),
    (N_("← e →"), N_("Numa medição: a anterior e a próxima")),
    ("Ctrl+,", N_("Configurações")),
    ("Ctrl+Z", N_("Desfazer")),
    ("Ctrl+B", N_("Recolher ou abrir o menu")),
    ("F11", N_("Tela cheia")),
    ("Esc", N_("Na planta: larga a ferramenta")),
    ("Alt", N_("Na planta: sem o ímã enquanto segura")),
)


def look_up(text: str) -> list[tuple[str, str]]:
    """Each question or word that has everything that was typed, and its answer."""
    words = plain(text).split()
    everything = [(tr(q.ask), tr(q.answer), tr(q.words) if q.words else "") for q in QUESTIONS]
    everything += [(tr(term), tr(text), "") for term, text in HELP.values()]
    hits = []
    for index, (ask, answer, more) in enumerate(everything):
        name, whole = plain(ask), plain(f"{ask} {answer} {more}")
        if all(w in whole for w in words):
            hits.append((not all(w in name for w in words), index, ask, answer))
    return [(ask, answer) for _, _, ask, answer in sorted(hits)]


class _Fold(QFrame):
    """A question; its answer shows with a click."""

    def __init__(self, ask: str, answer: str, tokens: Tokens, *, opened: bool = False) -> None:
        super().__init__()
        self._tokens = tokens
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(2)
        self.head = QToolButton()
        self.head.setText(f"  {ask}")
        self.head.setProperty("role", "fold")
        self.head.setCheckable(True)
        self.head.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.head.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.head.setCursor(Qt.CursorShape.PointingHandCursor)
        self.head.setIconSize(icons.size(16))
        self.head.setAccessibleName(ask)
        self.answer = label(answer, "muted", selectable=True)
        self.answer.setContentsMargins(26, 0, 8, 10)
        box.addWidget(self.head)
        box.addWidget(self.answer)
        self.head.toggled.connect(self._show)
        self.head.setChecked(opened)
        self._show(opened)

    def _show(self, on: bool) -> None:
        self.answer.setVisible(on)
        name = "chevron-down" if on else "chevron-right"
        self.head.setIcon(icons.icon(name, self._tokens.text_muted, 16))
        # A screen reader says the answer along with the question, and only when it is open.
        self.head.setAccessibleDescription(self.answer.text() if on else "")


class HelpDialog(QDialog):
    def __init__(self, parent: QWidget, tokens: Tokens, screen: str = "home") -> None:
        super().__init__(parent)
        self._tokens = tokens
        self._screen = screen
        self.setWindowTitle(tr("Ajuda"))
        self.setModal(False)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        within_screen(self, 560, 660)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 20, 24, 18)
        outer.setSpacing(12)
        outer.addWidget(label(tr("Ajuda"), "h2"))
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("O que você quer saber?"))
        self.search.setAccessibleName(tr("Buscar na ajuda"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _: self.fill())
        outer.addWidget(self.search)
        self.area = QScrollArea()
        self.area.setObjectName("pageScroll")
        self.area.setWidgetResizable(True)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inside = QWidget()
        inside.setObjectName("page")
        self.body = QVBoxLayout(inside)
        self.body.setContentsMargins(0, 0, 8, 0)
        self.body.setSpacing(2)
        self.area.setWidget(inside)
        outer.addWidget(self.area, 1)
        method = link(tr("Como o app mede, em detalhe"), lambda: desktop.open_url(METHOD))
        outer.addLayout(row(method, None, button(tr("Fechar"), on_click=self.close)))
        if language() != "pt_BR":
            method.setToolTip(tr("Em português"))
        self.fill()
        self.search.setFocus()

    def about(self, screen: str) -> None:
        """The questions of another screen, now that the person is there."""
        self._screen = screen
        self.search.clear()
        self.fill()

    def fill(self) -> None:
        clear_layout(self.body)
        text = self.search.text().strip()
        if len(text) >= LEAST_LETTERS:
            hits = look_up(text)
            for index, (ask, answer) in enumerate(hits):
                self.body.addWidget(_Fold(ask, answer, self._tokens, opened=index == 0))
            if not hits:
                self.body.addWidget(label(
                    tr("Nada com essas palavras. Tente uma só, como roteador ou jitter."), "muted"
                ))  # fmt: skip
        else:
            self._everything()
        self.body.addStretch(1)
        self.area.verticalScrollBar().setValue(0)

    def _everything(self) -> None:
        here = [q for q in QUESTIONS if self._screen in q.screens]
        rest = [q for q in QUESTIONS if q not in here]
        self._group(tr("Nesta tela"), [(tr(q.ask), tr(q.answer)) for q in here])
        self._group(tr("O resto do app"), [(tr(q.ask), tr(q.answer)) for q in rest])
        self._group(tr("As palavras"), [(tr(term), tr(text)) for term, text in HELP.values()])
        self._title(tr("No teclado"))
        for keys, what in KEYS:
            name = label(tr(keys), "strong", wrap=False)
            name.setFixedWidth(130)
            line = row(name, label(tr(what), "muted"), spacing=12)
            line.setStretch(1, 1)
            line.setContentsMargins(8, 4, 8, 4)
            self.body.addLayout(line)

    def _title(self, text: str) -> None:
        if self.body.count():
            self.body.addSpacing(14)
        self.body.addWidget(label(text, "h3"))

    def _group(self, title: str, items: list[tuple[str, str]]) -> None:
        if not items:
            return
        self._title(title)
        for ask, answer in items:
            self.body.addWidget(_Fold(ask, answer, self._tokens))

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt
        if event.key() == Qt.Key.Key_F1:
            self.close()
            return
        super().keyPressEvent(event)


__all__ = ["KEYS", "QUESTIONS", "HelpDialog", "Question", "look_up"]
