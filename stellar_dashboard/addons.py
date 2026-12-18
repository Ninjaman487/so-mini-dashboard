"""Add-on interface. Pass add-ons to ``server.main(addons=[...])``."""
from __future__ import annotations


class Addon:

    name = "addon"
    tab: str | None = None      # the tab key this add-on adds, for the data-freshness strip

    def add_arguments(self, parser) -> None:
        """Add command-line options to the dashboard's argparse parser."""

    def start(self, ctx: "AddonContext") -> None:
        """Called once after arguments are parsed and the game reader exists."""

    def state(self) -> dict:
        """Extra keys merged into every /api/state response."""
        return {}

    def fresh(self) -> list:
        """When this tab's numbers were read, for the strip under the tabs. Each item is
        ``{"label", "at"}`` (epoch seconds) or ``{"label", "route"}`` (a game API route, timed by its
        last answer), with an optional ``"note"`` and ``"max_age"`` (seconds before it shows as old)."""
        return []

    def handle_get(self, path: str, query: dict) -> tuple[bytes, str, int] | None:
        """Answer a GET the dashboard does not serve, or return None."""
        return None

    def page(self) -> str:
        """HTML added at the end of the page; scripts can use ``SD``."""
        return ""


class AddonContext:
    def __init__(self, args, reader, data_home):
        self.args = args
        self.reader = reader
        self.data_home = data_home
