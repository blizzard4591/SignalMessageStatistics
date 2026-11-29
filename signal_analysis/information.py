# SPDX-License-Identifier: GPL-3.0-or-later
"""The adaptive model behind --mode information."""

from __future__ import annotations

import math


class InformationModel:
    """Estimates the information content of each message in one chat, in bits.

    A message costs what an adaptive compressor would need to encode it, given everything
    said earlier in the same chat (by either side):

    * An order-3 context model (PPM, escape method C, no exclusions) predicts each character
      from the three before it. A character costs -log2(p) bits, so text the chat has made
      predictable, such as "Mauuuuuuuu" or a phrase used again and again, quickly becomes
      almost free, while new text keeps costing 1.5 to 3 bits per character.
    * A message that exactly repeats an earlier one ("meow", "ok", a pasted chain letter) can
      instead be coded as a reference to the earlier copy, whichever is cheaper. A
      three-character context cannot recognise long copies on its own.

    Unlike a per-message Huffman code, which only sees letter frequencies inside one message,
    the model learns across messages, so it can tell that "meow" for the 500th time says nothing
    new.
    """

    ORDER = 3
    # Unicode noncharacters, which never occur in real message text.
    START = "\ufdd0"
    END = "\ufdd1"

    def __init__(self) -> None:
        # Context string -> [how often each character followed it, how often it occurred].
        self.contexts: dict[str, list] = {}
        # Every character is coded with the context of length ORDER before it and that
        # context's shorter suffixes. Caching that chain per long context saves a slice and a
        # dict lookup per suffix and character, which makes the model about 1.7 times faster.
        self.chains: dict[str, list[list]] = {}
        self.seen_messages: dict[str, int] = {}
        self.message_count = 0
        self.repeat_count = 0

    def message_bits(self, text: str) -> float:
        """Return the cost of text in bits, then learn from it."""
        text = text.replace(self.START, "").replace(self.END, "")
        if not text:
            return 0.0

        # One adaptive flag per message says whether it is a repeat. In a chat full of
        # repeats the flag becomes cheap for repeats and dear for new text, and vice versa.
        repeat_probability = (self.repeat_count + 0.5) / (self.message_count + 1)
        bits = -math.log2(1 - repeat_probability) + self._character_bits(text)

        earlier_copies = self.seen_messages.get(text, 0)
        if earlier_copies:
            reference_bits = -math.log2(
                repeat_probability * earlier_copies / self.message_count
            )
            bits = min(bits, reference_bits)
            self.repeat_count += 1
        self.seen_messages[text] = earlier_copies + 1
        self.message_count += 1
        return bits

    def _character_bits(self, text: str) -> float:
        order = self.ORDER
        padded = self.START * order + text + self.END
        contexts = self.contexts
        chains = self.chains
        log2 = math.log2
        bits = 0.0

        for index in range(order, len(padded)):
            symbol = padded[index]
            key = padded[index - order : index]
            chain = chains.get(key)
            if chain is None:
                # Longest context first, down to the empty one.
                chain = chains[key] = [
                    contexts.setdefault(key[start:], [{}, 0]) for start in range(order + 1)
                ]

            for counts, total in chain:
                if not counts:
                    continue  # a context this chat hasn't used yet
                denominator = total + len(counts)
                occurrences = counts.get(symbol)
                if occurrences:
                    bits += log2(denominator / occurrences)
                    break
                # Escape: the symbol never followed this context, try a shorter one.
                bits += log2(denominator / len(counts))
            else:
                # First time this chat uses the character: spell it out in UTF-8.
                bits += 8 * len(symbol.encode("utf-8", "surrogatepass"))

            for entry in chain:
                counts = entry[0]
                counts[symbol] = counts.get(symbol, 0) + 1
                entry[1] += 1

        return bits
