"""What changed in this release: the commit messages of the push that was deployed, told to the owner once."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable

from minionbot.version import DescribeVersion

LOGGER = logging.getLogger(__name__)

# Written into a release by .github/workflows/deploy.yml (the server has no git repository). Never committed.
CHANGES_FILE = Path(__file__).with_name("CHANGES")
MAX_CHANGES = 15
MAX_LINE = 200


def Changes(changesFile: Path = CHANGES_FILE) -> list[str]:
    """One line per change, oldest first: the release's file with its blank and attribution lines dropped.
    Empty when there is no file (a local run)."""
    try:
        text = changesFile.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return []
    lines = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.lower().startswith(("co-authored-by:", "signed-off-by:")):
            continue
        line = line[2:].strip() if line.startswith(("- ", "* ")) else line
        lines.append("• " + (line if len(line) <= MAX_LINE else line[: MAX_LINE - 1] + "…"))
    if len(lines) > MAX_CHANGES:
        lines = [*lines[:MAX_CHANGES], f"… and {len(lines) - MAX_CHANGES} more"]
    return lines


class ReleaseNotes:
    """The changes of the running release until the owner has been told: a restart of the same version does not
    repeat them. The announced version is remembered in announcedFile."""

    def __init__(self, announcedFile: Path, changesFile: Path = CHANGES_FILE, describeVersion: Callable[[], str] = DescribeVersion):
        self.announcedFile = announcedFile
        self.changesFile = changesFile
        self.describeVersion = describeVersion

    def Pending(self) -> list[str]:
        try:
            announced = self.announcedFile.read_text(encoding="utf-8").strip()
        except (OSError, ValueError):
            announced = ""
        return [] if announced == self.describeVersion() else Changes(self.changesFile)

    def MarkAnnounced(self) -> None:
        try:
            self.announcedFile.write_text(self.describeVersion() + "\n", encoding="utf-8")
        except OSError as error:  # the changes would be listed again at the next start
            LOGGER.warning("Could not remember the announced version: %s", error)
