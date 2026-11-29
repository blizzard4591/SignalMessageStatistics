# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from support import load_fake_export
from signal_analysis.export import Message, Recipient, chat_item_text, load_export


class ChatItemTextTest(unittest.TestCase):
    def test_ignores_quotes_revisions_and_non_text_items(self) -> None:
        item = {
            "standardMessage": {
                "text": {"body": "latest"},
                "quote": {"text": {"body": "quoted text"}},
                "linkPreview": [{"title": "preview"}],
            },
            "revisions": [{"standardMessage": {"text": {"body": "first draft"}}}],
        }
        self.assertEqual(chat_item_text(item), "latest")
        self.assertEqual(chat_item_text({"stickerMessage": {}}), "")
        self.assertEqual(chat_item_text({"standardMessage": {"attachments": []}}), "")


class JsonlExportTest(unittest.TestCase):
    def test_reads_recipients_and_messages(self) -> None:
        export = load_fake_export()
        self.assertEqual(export.format, "Signal JSONL")
        labels = {recipient.label for recipient in export.recipients.values()}
        self.assertTrue({"Mia Meow", "Book Club", "You"} <= labels)
        self.assertEqual(export.recipients["7"].kind, "group")

        messages = [m for c in export.conversations for m in c.messages]
        # The directionless group update is skipped; the note to self is kept until the stats.
        self.assertEqual(len(messages), 6103)
        self.assertTrue(any(m.outgoing for m in messages))
        self.assertTrue(any(not m.text for m in messages))  # stickers and photos

    def test_finds_single_export_subfolder(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            nested = Path(directory) / "signal-export-2026-01-01"
            nested.mkdir()
            (nested / "main.jsonl").write_text("", encoding="utf-8")
            self.assertEqual(load_export(Path(directory)).path, nested)

    def test_reports_invalid_json_with_line_number(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "main.jsonl").write_text("{}\n{oops\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "line 2"):
                load_export(Path(directory))


class LegacyExportTest(unittest.TestCase):
    def test_reads_recipients_csv_and_messages_json(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            data_dir = Path(directory)
            (data_dir / "recipients.csv").write_text(
                "id,name,identifier,type\n1,Ada,,contact\n2,,+4915550001,contact\n",
                encoding="utf-8",
            )
            (data_dir / "messages.json").write_text(
                json.dumps(
                    {
                        "c1": {
                            "recipientId": "1",
                            "messages": [
                                {"dateSent": "1000", "sender": "me", "body": "hi"},
                                {"dateSent": 2000, "sender": "1"},
                            ],
                        }
                    }
                ),
                encoding="utf-8",
            )
            export = load_export(data_dir)

        self.assertEqual(export.format, "legacy CSV/JSON")
        self.assertEqual(export.recipients["1"], Recipient("1", "Ada", "", "contact"))
        self.assertEqual(export.recipients["2"].label, "+4915550001")
        self.assertEqual(
            export.conversations[0].messages,
            [Message(1000, True, "hi"), Message(2000, False, "")],
        )


if __name__ == "__main__":
    unittest.main()
