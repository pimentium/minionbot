from unittest.mock import AsyncMock, MagicMock

from minionbot.changes import Changes, ReleaseNotes
from minionbot.notify import Notifier
from minionbot.users import UserStore


def MakeNotes(tmp_path, version="abc1234"):
    changes = tmp_path / "CHANGES"
    changes.write_text("- Add X.\n- Fix Y.\n\nCo-Authored-By: Someone <a@b.c>\n", encoding="utf-8")
    return ReleaseNotes(tmp_path / "announced_version", changes, lambda: version)


def MakeNotifier(tmp_path, notes):
    store = UserStore(tmp_path / "u.json")
    store.EnsureInitialUser("1001")
    bot = MagicMock()
    bot.send_message = AsyncMock()
    return Notifier(bot, store, describeRuntime=lambda: "Host: testbox", releaseNotes=notes), bot


def test_changes_drop_blank_and_attribution_lines(tmp_path):
    MakeNotes(tmp_path)
    assert Changes(tmp_path / "CHANGES") == ["• Add X.", "• Fix Y."]


def test_changes_are_limited_and_a_missing_file_means_none(tmp_path):
    file = tmp_path / "CHANGES"
    file.write_text("\n".join(f"- change {n}" for n in range(20)), encoding="utf-8")
    lines = Changes(file)
    assert len(lines) == 16 and lines[0] == "• change 0" and lines[-1] == "… and 5 more"
    file.write_text("- " + "x" * 500, encoding="utf-8")
    assert len(Changes(file)[0]) == 202
    assert Changes(tmp_path / "missing") == []


async def test_start_message_lists_changes_once_per_version(tmp_path):
    notifier, bot = MakeNotifier(tmp_path, MakeNotes(tmp_path))
    await notifier.NotifyStartup("minionbot")
    assert bot.send_message.call_args[0][1].endswith("Changes:\n• Add X.\n• Fix Y.")
    await notifier.NotifyStartup("minionbot")
    assert "Changes:" not in bot.send_message.call_args[0][1]
    notifier.releaseNotes = MakeNotes(tmp_path, "def5678")
    await notifier.NotifyStartup("minionbot")
    assert "Changes:" in bot.send_message.call_args[0][1]


async def test_changes_stay_pending_when_the_message_is_not_sent(tmp_path):
    notes = MakeNotes(tmp_path)
    notifier, bot = MakeNotifier(tmp_path, notes)
    bot.send_message.side_effect = RuntimeError("down")
    await notifier.NotifyStartup("minionbot")
    assert notes.Pending() == ["• Add X.", "• Fix Y."]


def test_unwritable_marker_is_reported_not_raised(tmp_path, caplog):
    ReleaseNotes(tmp_path / "missing-dir" / "announced_version", tmp_path / "CHANGES", lambda: "v").MarkAnnounced()
    assert "Could not remember" in caplog.text
