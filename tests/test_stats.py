# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import random
import unittest
from dataclasses import replace

from support import load_fake_export
from fake_export import CHAIN_LETTER
from signal_analysis.information import InformationModel
from signal_analysis.stats import ContactStats, aggregate_stats, ranked


class ModesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.export = load_fake_export()

    def aggregate(self, mode: str) -> dict[str, ContactStats]:
        return {stat.label: stat for stat in aggregate_stats(self.export, 14, mode)}

    def ranking(self, mode: str) -> list[str]:
        return [stat.label for stat in aggregate_stats(self.export, 14, mode)]

    def test_count_mode_counts_messages(self) -> None:
        stats = self.aggregate("count")
        for stat in stats.values():
            self.assertEqual(stat.lifetime.total, stat.lifetime.messages)
            self.assertEqual(stat.window.total, stat.window.messages)
        self.assertNotIn("You", stats)  # notes to self are skipped
        self.assertEqual(self.ranking("count")[0], "Mia Meow")
        self.assertEqual(self.ranking("count")[-1], "Nora Novelist")

    def test_length_mode_favours_long_messages(self) -> None:
        stats = self.aggregate("length")
        ranking = self.ranking("length")
        self.assertEqual(ranking[0], "Nora Novelist")
        self.assertLess(ranking.index("Carl Copypaste"), ranking.index("Mia Meow"))
        self.assertEqual(stats["Sam Sticker"].lifetime.received, 0)
        for stat in stats.values():
            self.assertEqual(stat.lifetime.total, stat.lifetime.characters)

    def test_information_mode_discounts_spam_and_copies(self) -> None:
        stats = self.aggregate("information")
        ranking = self.ranking("information")
        self.assertEqual(ranking[0], "Nora Novelist")
        for spammer in ("Mia Meow", "Carl Copypaste"):
            for writer in ("Charlie Chatty", "Book Club"):
                self.assertGreater(ranking.index(spammer), ranking.index(writer))
        # 100 copies of the chain letter weigh about as much as a single copy.
        one_copy_bits = InformationModel().message_bits(CHAIN_LETTER)
        self.assertLess(stats["Carl Copypaste"].lifetime.received * 8, 1.2 * one_copy_bits)
        self.assertEqual(stats["Sam Sticker"].lifetime.received, 0)

    def test_information_mode_does_not_depend_on_file_order(self) -> None:
        shuffled = replace(
            self.export,
            conversations=[
                replace(c, messages=random.Random(4).sample(c.messages, len(c.messages)))
                for c in self.export.conversations
            ],
        )
        expected = self.aggregate("information")
        for stat in aggregate_stats(shuffled, 14, "information"):
            self.assertAlmostEqual(stat.lifetime.total, expected[stat.label].lifetime.total)

    def test_window_ranking_keeps_contacts_whose_messages_weigh_nothing(self) -> None:
        stats = aggregate_stats(self.export, 14, "information")
        window_labels = [stat.label for stat in ranked(stats, window=True)]
        # Sam only sent stickers and "ok"s, which weigh ~0 but are still messages.
        self.assertIn("Sam Sticker", window_labels)


if __name__ == "__main__":
    unittest.main()
