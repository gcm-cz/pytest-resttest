from __future__ import annotations

import os
import re
from collections.abc import Iterable
from io import StringIO
from typing import Any

from termcolor import colored as termcolor_colored, RESET

from pytest_resttest.lib.yaml import YAML

ansi_escape = re.compile(r'\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])')


def colored(
    text: object,
    color: str | tuple[int, int, int] | None = None,
    on_color: str | tuple[int, int, int] | None = None,
    attrs: Iterable[str] | None = None,
    *,
    no_color: bool | None = None,
    force_color: bool | None = None,
) -> str:
    texts = str(text).split(RESET)
    out: list[str] = []

    for text in texts:
        out.append(termcolor_colored(
            text,
            color,
            on_color,
            attrs,
            no_color=no_color,
            force_color=force_color,
        ))

    return "".join(out)


def format_msg(item: str, reason: str, color: str | None = None, indent: int = 0) -> str:
    reason_fmt = colored(f"[{reason}]", color, attrs=["bold"], force_color=True) if reason else ""
    head, *tail = item.splitlines()

    indent = max(0, indent - len(head)) + 4

    formatted = [
        f'{colored(head, color, force_color=True)} {colored("\u2508" * (indent - 2), "dark_grey", force_color=True)} {reason_fmt}'
        if reason_fmt
        else colored(head, color, force_color=True),
        *[f"{colored(line, color, force_color=True)}" for line in tail]
    ]

    return "\n".join(formatted)


def expected_error(item: str, reason: str = "", indent: int = 0) -> str:
    """Generate an error message for expected errors."""
    return format_msg(item, reason, "red", indent=indent)


def actual_error(item: str, reason: str = "", indent: int = 0) -> str:
    return format_msg(item, reason, "green", indent=indent)


def actual_excessive(item: str, reason: str = "", indent: int = 0) -> str:
    return format_msg(item, reason, "light_grey", indent=indent)


def stringify_value(value: Any) -> str:
    io = StringIO()
    YAML().dump(value, io)
    out = io.getvalue()
    if out.endswith("\n...\n"):
        out = out[:-len("\n...\n")]

    return out


def unescape(text: str) -> str:
    return ansi_escape.sub('', text)


def get_escapes(text: str) -> str:
    """Get all ANSI escape sequences until the last reset."""
    escapes: list[str] = []
    for match in ansi_escape.finditer(text):
        escapes.append(match.group(0))
        if match.group(0) == RESET:
            escapes.clear()

    return ''.join(escapes)


def _format_line_with_padding(line: str, width: int) -> str:
    line_length = len(unescape(line))
    line_padding = max(width - line_length - 4, 0)
    return f"\u2502  {line}{RESET}{' ' * line_padding}\u2502"


def boxed(text: str, header: str | None = None, color: str | None = None, attrs: Iterable[str] | None = None, width: int | None = None) -> str:
    out: list[str] = []
    lines = text.splitlines()

    if not width:
        try:
            term_width, _ = os.get_terminal_size()
        except OSError:
            term_width = 120

        width = (
            max(0, len(unescape(header)), *[len(unescape(line)) for line in lines])
        ) + 5

        if term_width:
            width = min(width, term_width - 1)

    header_padding = max(width - len(unescape(header)) - 5, 0)

    out.append(f"\u250C\u2500 {colored(header, color, attrs=attrs, force_color=True)} {'\u2500' * header_padding}\u2510")

    for line in lines:
        line_length = len(unescape(line))
        max_line_width = width - 5

        if line_length > max_line_width:
            # Need to split line into multiple...
            words = line.split(" ")
            current_line = ""
            is_first_line = True

            while words:
                if len(unescape(current_line)) + len(unescape(words[0])) + 3 <= max_line_width or len(unescape(current_line).strip().lstrip("\u2026")) == 0:
                    current_line += (words.pop(0) + " ")
                else:
                    current_color = get_escapes(current_line)
                    current_line = current_line.rstrip()  # Remove trailing space

                    # There are still words left to be printed, append line feed.
                    if words:
                        current_line_length = len(unescape(current_line))
                        outdent = f"{' ' * (max_line_width - current_line_length - 1)}\u21a9"
                        current_line += f"{RESET}{colored(outdent, 'light_grey', force_color=True)} "

                    out.append(_format_line_with_padding(current_line, width))

                    if is_first_line:
                        is_first_line = False
                        max_line_width -= 2

                    current_line = f"{colored('\u2026 ', 'light_grey', force_color=True)}{current_color}"

            # Write remaining line
            if current_line:
                out.append(_format_line_with_padding(current_line, width))
        else:
            out.append(_format_line_with_padding(line, width))

    out.append(f"\u2514{'\u2500' * (width - 2)}\u2518")

    return "\n".join(out)
