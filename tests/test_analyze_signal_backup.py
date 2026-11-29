"""Tests for the weighting modes. Run with: python -m unittest discover tests"""

from __future__ import annotations

import random
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import analyze_signal_backup as signal_stats  # noqa: E402
from fake_export import CHAIN_LETTER, SECRET_MARKER, sentence, write_fake_export  # noqa: E402


class InformationModelTest(unittest.TestCase):
    def costs(self, messages: list[str]) -> list[float]:
        model = signal_stats.InformationModel()
        return [model.message_bits(text) for text in messages]

    def test_repeated_message_becomes_free(self) -> None:
        costs = self.costs(["meow"] * 200)
        self.assertLess(costs[-1], 0.1)
        self.assertLess(sum(costs), 3 * costs[0])

    def test_varying_length_spam_is_cheap(self) -> None:
        rng = random.Random(1)
        messages = ["Ma" + "u" * rng.randint(3, 40) for _ in range(200)]
        costs = self.costs(messages)
        later_bits_per_char = sum(costs[50:]) / sum(map(len, messages[50:]))
        self.assertLess(later_bits_per_char, 0.5)

    def test_pasting_the_same_text_again_costs_almost_nothing(self) -> None:
        costs = self.costs([CHAIN_LETTER] * 50)
        self.assertLess(sum(costs), 1.1 * costs[0])

    def test_new_text_stays_expensive(self) -> None:
        rng = random.Random(2)
        messages = [sentence(rng) for _ in range(500)]
        costs = self.costs(messages)
        self.assertGreater(sum(costs[250:]) / sum(map(len, messages[250:])), 1.0)

    def test_one_long_message_outweighs_many_short_ones(self) -> None:
        rng = random.Random(3)
        long_text = " ".join(sentence(rng) for _ in range(200))
        self.assertGreater(
            sum(self.costs([long_text])), 10 * sum(self.costs(["ok", "yes", "lol"] * 4))
        )

    def test_messages_without_text_are_free(self) -> None:
        self.assertEqual(self.costs(["", signal_stats.InformationModel.START]), [0.0, 0.0])

    def test_lone_surrogate_does_not_crash(self) -> None:
        self.assertGreater(self.costs(["\ud83d"])[0], 0)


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
        self.assertEqual(signal_stats.chat_item_text(item), "latest")
        self.assertEqual(signal_stats.chat_item_text({"stickerMessage": {}}), "")
        self.assertEqual(signal_stats.chat_item_text({"standardMessage": {"attachments": []}}), "")


class FakeExportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tempdir = tempfile.TemporaryDirectory()
        path = write_fake_export(Path(cls.tempdir.name))
        cls.recipients, cls.conversations = signal_stats.load_signal_jsonl(path)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tempdir.cleanup()

    def aggregate(self, mode: str) -> dict[str, signal_stats.ContactStats]:
        stats, _, _, _ = signal_stats.aggregate_stats(
            self.recipients, self.conversations, 14, mode
        )
        return {stat.label: stat for stat in stats.values()}

    def ranking(self, mode: str) -> list[str]:
        stats = self.aggregate(mode)
        return sorted(stats, key=lambda label: stats[label].total, reverse=True)

    def test_count_mode_counts_messages(self) -> None:
        stats = self.aggregate("count")
        for stat in stats.values():
            self.assertEqual(stat.total, stat.messages)
            self.assertEqual(stat.window_total, stat.window_messages)
        self.assertNotIn("You", stats)  # note to self is skipped
        self.assertEqual(self.ranking("count")[0], "Mia Meow")
        self.assertEqual(self.ranking("count")[-1], "Nora Novelist")

    def test_length_mode_favours_long_messages(self) -> None:
        stats = self.aggregate("length")
        ranking = self.ranking("length")
        self.assertEqual(ranking[0], "Nora Novelist")
        self.assertLess(ranking.index("Carl Copypaste"), ranking.index("Mia Meow"))
        self.assertEqual(stats["Sam Sticker"].received, 0)
        for stat in stats.values():
            self.assertEqual(stat.total, stat.characters)

    def test_information_mode_discounts_spam_and_copies(self) -> None:
        stats = self.aggregate("information")
        ranking = self.ranking("information")
        self.assertEqual(ranking[0], "Nora Novelist")
        for spammer in ("Mia Meow", "Carl Copypaste"):
            for writer in ("Charlie Chatty", "Book Club"):
                self.assertGreater(ranking.index(spammer), ranking.index(writer))
        # 100 copies of the chain letter weigh about as much as a single copy.
        one_copy_bits = signal_stats.InformationModel().message_bits(CHAIN_LETTER)
        self.assertLess(stats["Carl Copypaste"].received * 8, 1.2 * one_copy_bits)
        self.assertEqual(stats["Sam Sticker"].received, 0)

    def test_information_mode_does_not_depend_on_file_order(self) -> None:
        shuffled = {
            chat_id: {**conversation, "messages": list(conversation["messages"])}
            for chat_id, conversation in self.conversations.items()
        }
        for conversation in shuffled.values():
            random.Random(4).shuffle(conversation["messages"])
        reordered, _, _, _ = signal_stats.aggregate_stats(
            self.recipients, shuffled, 14, "information"
        )
        expected = self.aggregate("information")
        for stat in reordered.values():
            self.assertAlmostEqual(stat.total, expected[stat.label].total, places=6)

    def test_report_never_contains_message_text(self) -> None:
        for mode in signal_stats.METRICS:
            with self.subTest(mode=mode):
                stats, total, earliest, latest = signal_stats.aggregate_stats(
                    self.recipients, self.conversations, 14, mode
                )
                html = signal_stats.build_html_report(
                    stats, total, earliest, latest, 14, 12, True, False, mode
                )
                self.assertIn(signal_stats.METRICS[mode].unit, html)
                self.assertNotIn(SECRET_MARKER, html)
                self.assertNotIn("umbrella", html)


if __name__ == "__main__":
    unittest.main()
