# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import random
import unittest

import support  # noqa: F401  (puts the project on sys.path)
from fake_export import CHAIN_LETTER, sentence
from signal_analysis.information import InformationModel


class InformationModelTest(unittest.TestCase):
    def costs(self, messages: list[str]) -> list[float]:
        model = InformationModel()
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

    def test_costs_stay_the_same(self) -> None:
        # Recorded from the first version of the model, so speed-ups can't change the numbers.
        messages = ["Hello there!", "Hello there!", "Mauuuuuu", "Mauuuuuuuuuuuu", "meow"]
        messages += ["Hello again \U0001F600", "ok"]
        expected = [119.970041, 2.0, 55.567105, 16.092757, 41.565284, 98.410051, 25.297843]
        for actual, wanted in zip(self.costs(messages), expected):
            self.assertAlmostEqual(actual, wanted, places=5)

    def test_messages_without_text_are_free(self) -> None:
        self.assertEqual(self.costs(["", InformationModel.START]), [0.0, 0.0])

    def test_lone_surrogate_does_not_crash(self) -> None:
        self.assertGreater(self.costs(["\ud83d"])[0], 0)


if __name__ == "__main__":
    unittest.main()
