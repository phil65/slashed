"""Dropdown widgets for command completion."""

from typing import TYPE_CHECKING, ClassVar

from rich.text import Text
from textual.widgets import OptionList
from textual.widgets.option_list import Option

from slashed import utils


if TYPE_CHECKING:
    from slashed.completion import CompletionItem


class CompletionOption(Option):
    """An option in the completion dropdown."""

    def __init__(self, completion: CompletionItem) -> None:
        display = Text.assemble((completion.text, "blue"))
        if completion.metadata:
            # Only use first line of metadata
            first_line = utils.get_first_line(completion.metadata) or ""
            display.append(" - ")
            display.append(first_line, style="green")
        super().__init__(display)
        self.completion = completion


class CommandDropdown(OptionList):
    """Dropdown list for command completions."""

    DEFAULT_CSS = """
    CommandDropdown {
        background: $surface;
        border: solid $primary;
        height: auto;
        max-height: 10;
        min-width: 30;
        padding: 0 1;
        layer: dropdown;
    }
    """

    COMPONENT_CLASSES: ClassVar[set[str]] = {
        "option-list--option",
        "option-list--option-highlighted",
        "option-list--option-hover-highlighted",
    }
