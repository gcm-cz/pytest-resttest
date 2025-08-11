from typing import Any

from jinja2 import Undefined

from .env import JINJA_ENV


def is_template_string(maybe_template: str) -> bool:
    """Check if the input is a Jinja2 template."""
    return "{" in maybe_template and ("{%" in maybe_template or "{{" in maybe_template or "{#" in maybe_template)


def evaluate_jinja(template: str, context: dict[str, Any] | None = None) -> Any:
    """
    Evaluate value via jinja2, with optional context.
    """

    if not is_template_string(template):
        return template

    if context is None:
        context = {}

    rendered = JINJA_ENV.from_string(template).render(**context)

    if isinstance(rendered, Undefined):
        # pylint: disable=protected-access
        rendered._fail_with_undefined_error()

    return rendered


def evaluate_jinja_recursive(
    template: str | dict[str, Any] | list[Any] | Any,
    context: dict[str, Any] | None = None,
) -> Any:
    """
    Recursively evaluate Jinja templates in a string, dict, or list.
    """
    if isinstance(template, str):
        return evaluate_jinja(template, context)

    if isinstance(template, dict):
        return {k: evaluate_jinja_recursive(v, context) for k, v in template.items()}

    if isinstance(template, list):
        return [evaluate_jinja_recursive(item, context) for item in template]

    return template
