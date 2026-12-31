"""``ispbench completion bash|zsh|fish``: what the shell needs to complete the commands with Tab.

The scripts are written from the commands themselves and carry everything inside: asking the
program at each Tab would start it every time, and that is felt. The ``.deb`` installs the three of
them (packaging/linux/deb.py).
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Annotated, Any

import typer
from typer.main import get_command

from ispbench.cli.base import app, translated


class Shell(StrEnum):
    BASH = "bash"
    ZSH = "zsh"
    FISH = "fish"


@dataclass(slots=True)
class Option:
    names: list[str]
    about: str
    takes: bool
    """A value comes after it."""
    choices: list[str] = field(default_factory=list)


@dataclass(slots=True)
class Node:
    path: tuple[str, ...]
    about: str
    children: list[Node]
    options: list[Option]
    choices: list[str]
    """Of the first argument, when it is one of a few words."""


def _first_line(text: str | None) -> str:
    """The first sentence: there is one line for it."""
    line = " ".join((text or "").split("\n\n")[0].split())
    return line.split(". ")[0].rstrip(".")


def tree(command: Any, path: tuple[str, ...] = ()) -> Node:
    options: list[Option] = []
    choices: list[str] = []
    for param in command.params:
        kind = getattr(param, "type_descriptor", None)
        known = [str(choice) for choice in getattr(kind, "choices", None) or ()]
        if param.param_type_name == "option" and not getattr(param, "hidden", False):
            options.append(Option([*param.opts, *param.secondary_opts], _first_line(param.help),
                                  not (param.is_flag or param.count), known))  # fmt: skip
        elif known and not choices:
            choices = known
    options.append(Option(["--help", "-h"], "", takes=False))
    children = [tree(inside, (*path, name))
                for name, inside in getattr(command, "commands", {}).items()
                if not inside.hidden]  # fmt: skip
    return Node(path, _first_line(command.help), children, options, choices)


def every(node: Node) -> Iterator[Node]:
    yield node
    for child in node.children:
        yield from every(child)


def _at(node: Node) -> str:
    return "".join(f" {word}" for word in node.path)


def _single(text: str) -> str:
    return "'" + text.replace("'", "'\\''") + "'"


def _patterns(root: Node) -> str:
    return "|".join(f'"{_at(n)}"' for n in every(root) if n.path)


def bash(root: Node) -> str:
    values, words = [], []
    for node in every(root):
        for option in node.options:
            if option.takes:
                asked = "|".join(f'"{_at(node)} {name}"' for name in option.names)
                known = " ".join(option.choices)
                values.append(f'        {asked}) words="{known}"; value=1 ;;')
        said = [c.path[-1] for c in node.children] + node.choices
        said += [name for option in node.options for name in option.names if name.startswith("--")]
        words.append(f'            "{_at(node)}") words="{" ".join(said)}" ;;')
    return "\n".join((
        "# bash completion for ispbench; written by: ispbench completion bash",
        "_ispbench() {",
        '    local cur=${COMP_WORDS[COMP_CWORD]} prev=${COMP_WORDS[COMP_CWORD-1]}',
        '    local at="" words="" value="" i',
        "    for ((i = 1; i < COMP_CWORD; i++)); do",
        '        case "$at ${COMP_WORDS[i]}" in',
        f'            {_patterns(root)}) at="$at ${{COMP_WORDS[i]}}" ;;',
        "            *) break ;;",
        "        esac",
        "    done",
        '    case "$at $prev" in',
        *values,
        "    esac",
        '    if [[ -z $value ]]; then',
        '        case "$at" in',
        *words,
        "        esac",
        "    fi",
        '    mapfile -t COMPREPLY < <(compgen -W "$words" -- "$cur")',
        "}",
        "# With nothing of its own to offer, the files.",
        "complete -o default -F _ispbench ispbench",
        "",
    ))  # fmt: skip


def zsh(root: Node) -> str:
    def said(name: str, about: str) -> str:
        return _single(f"{name}:{about}" if about else name)

    values, words = [], []
    for node in every(root):
        for option in node.options:
            if option.takes:
                asked = "|".join(f'"{_at(node)} {name}"' for name in option.names)
                then = f"compadd -- {' '.join(option.choices)}" if option.choices else "_files"
                values.append(f"    ({asked}) {then}; return ;;")
        commands = [said(c.path[-1], c.about) for c in node.children]
        commands += [said(choice, "") for choice in node.choices]
        options = [said(n, o.about) for o in node.options for n in o.names if n.startswith("--")]
        words.append(f'    ("{_at(node)}") commands=({" ".join(commands)})\n'
                     f'        options=({" ".join(options)}) ;;')  # fmt: skip
    return "\n".join((
        "#compdef ispbench",
        "# zsh completion for ispbench; written by: ispbench completion zsh",
        'local at="" i',
        "local -a commands options",
        "for ((i = 2; i < CURRENT; i++)); do",
        '    case "$at ${words[i]}" in',
        f'        ({_patterns(root)}) at="$at ${{words[i]}}" ;;',
        "        (*) break ;;",
        "    esac",
        "done",
        'case "$at ${words[CURRENT-1]}" in',
        *values,
        "esac",
        'case "$at" in',
        *words,
        "esac",
        'if [[ ${words[CURRENT]} == -* ]]; then',
        "    _describe 'option' options",
        "elif (( $#commands )); then",
        "    _describe 'command' commands",
        "else",
        "    _files",
        "fi",
        "",
    ))  # fmt: skip


def fish(root: Node) -> str:
    lines = [
        "# fish completion for ispbench; written by: ispbench completion fish",
        "function __ispbench_at",
        "    set -l typed (commandline -opc)[2..]",
        "    test (count $typed) -ge (count $argv); or return 1",
        "    for i in (seq (count $argv))",
        '        test "$typed[$i]" = "$argv[$i]"; or return 1',
        "    end",
        "end",
        "function __ispbench_on",
        "    test (count (commandline -opc)) -eq (math (count $argv) + 1); and __ispbench_at $argv",
        "end",
    ]
    for node in every(root):
        here = " ".join(node.path)
        if node.children:
            lines.append(f"complete -c ispbench -n '__ispbench_on {here}' -f")
        for child in node.children:
            lines.append(f"complete -c ispbench -n '__ispbench_on {here}' -f -a {child.path[-1]} "
                         f"-d {_single(child.about)}")  # fmt: skip
        if node.choices:
            lines.append(f"complete -c ispbench -n '__ispbench_on {here}' -f "
                         f"-a '{' '.join(node.choices)}'")  # fmt: skip
        where = f"__ispbench_on {here}" if node.children else f"__ispbench_at {here}"
        for option in node.options:
            names = [f"-l {n[2:]}" if n.startswith("--") else f"-s {n[1:]}" for n in option.names]
            line = f"complete -c ispbench -n '{where.rstrip()}' {' '.join(names)}"
            if option.choices:
                line += f" -x -a '{' '.join(option.choices)}'"
            elif option.takes:
                line += " -r"
            if option.about:
                line += f" -d {_single(option.about)}"
            lines.append(line)
    return "\n".join(lines) + "\n"


WRITERS = {Shell.BASH: bash, Shell.ZSH: zsh, Shell.FISH: fish}


@app.command()
def completion(
    shell: Annotated[Shell, typer.Argument(help="bash, zsh ou fish.")],
) -> None:
    """Mostra o que o terminal precisa para completar os comandos com Tab. O pacote .deb já traz."""
    typer.echo(WRITERS[shell](tree(translated(get_command(app)))), nl=False)


__all__ = ["Shell", "bash", "fish", "tree", "zsh"]
