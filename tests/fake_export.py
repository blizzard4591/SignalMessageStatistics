# SPDX-License-Identifier: GPL-3.0-or-later
"""Generate a fake Signal export (main.jsonl) for trying out analyze_signal_backup.py.

Every name and message is made up. The personas are chosen so that the three weighting
modes rank them differently:

* Mia Meow sends thousands of "meow" / "Mauuuuuu" messages: top by count, bottom by information.
* Nora Novelist sends a handful of messages, one of them a ~100k-character chapter: bottom by
  count, top by length and information.
* Carl Copypaste keeps pasting the same chain letter: high by length, low by information.
* Charlie Chatty writes lots of varied everyday messages: high in every mode.
* Sam Sticker sends stickers and photos, which have no text: zero length and information.

Usage: python tests/fake_export.py OUTPUT_DIR [--scale N]
"""

from __future__ import annotations

import argparse
import json
import random
import time
from pathlib import Path

DAY_MS = 86_400_000

# Appears only inside a message body; tests check that it never leaks into the report.
SECRET_MARKER = "ZEBRAFISH-SECRET-PHRASE"

COMMON_WORDS = (
    "the a an and but so because if when then later today tomorrow tonight yesterday "
    "maybe sure okay really very quite just still already again soon now never always "
    "I you we they he she it this that there here what why how who where "
    "go went come came see saw think thought know knew want need like love hate "
    "coffee tea train bus bike work office meeting weekend party movie book game music "
    "dinner lunch breakfast pizza pasta cake beer wine walk run swim climb read write call "
    "home late early busy tired happy great fine good bad weird funny nice cold warm rain sun "
    "mountain lake city park shop market garden kitchen station airport ticket plan idea"
).split()
SYLLABLES = "ka lo mi ra te sun bel dor ish ven qua pli zor eth nam fu gri hal os tru wen ak".split()
CHAIN_LETTER = (
    "Forward this message to ten friends within the next hour and good luck will follow "
    "you for seven years. A woman in Ohio ignored this letter and lost her umbrella the "
    "very same afternoon. A man in Leeds forwarded it to twelve people and found a twenty "
    "pound note in his coat. This is not a joke. Do not break the chain. Send it on now, "
    "and do not forget to add your own name at the bottom of the list before you send it."
)


def sentence(rng: random.Random) -> str:
    words = [rng.choice(COMMON_WORDS) for _ in range(rng.randint(3, 14))]
    return " ".join(words).capitalize() + rng.choice([".", "!", "?", "", " :)", " haha"])


def chapter(rng: random.Random, characters: int) -> str:
    vocabulary = [
        "".join(rng.choice(SYLLABLES) for _ in range(rng.randint(1, 4))) for _ in range(4000)
    ]
    words: list[str] = []
    length = 0
    while length < characters:
        word = rng.choice(vocabulary if rng.random() < 0.6 else COMMON_WORDS)
        if rng.random() < 0.08:
            word += rng.choice([".", ",", ";", "!"])
        words.append(word)
        length += len(word) + 1
    words.insert(len(words) // 2, SECRET_MARKER)
    return " ".join(words)


def meow(rng: random.Random) -> str:
    return rng.choice(
        [
            "meow",
            "meow",
            "Meow!",
            "miau",
            "M" + "a" * rng.randint(1, 3) + "u" * rng.randint(3, 40),
            "MEOW",
            "meow meow",
            "=^.^=",
        ]
    )


def build_records(rng: random.Random, now_ms: int, scale: int) -> list[dict]:
    contacts = {
        "2": ("Mia", "Meow"),
        "3": ("Nora", "Novelist"),
        "4": ("Carl", "Copypaste"),
        "5": ("Charlie", "Chatty"),
        "6": ("Sam", "Sticker"),
    }
    records: list[dict] = [{"recipient": {"id": "1", "self": {}}}]
    for recipient_id, (given, family) in contacts.items():
        records.append(
            {
                "recipient": {
                    "id": recipient_id,
                    "contact": {
                        "profileGivenName": given,
                        "profileFamilyName": family,
                        "e164": f"+4915550000{recipient_id}",
                    },
                }
            }
        )
    records.append(
        {"recipient": {"id": "7", "group": {"snapshot": {"title": {"title": "Book Club"}}}}}
    )
    for chat_id in ["1", *contacts, "7"]:
        records.append({"chat": {"id": f"c{chat_id}", "recipientId": chat_id}})

    items: list[dict] = []

    def add(chat: str, author: str, when: int, body: str | None = None, **extra: object) -> None:
        item: dict = {"chatId": f"c{chat}", "authorId": author, "dateSent": str(when)}
        if author == "1":
            item["outgoing"] = {"sendStatus": [{"recipientId": chat, "timestamp": str(when)}]}
        else:
            item["incoming"] = {"dateReceived": str(when + 500), "read": True}
        if body is not None:
            item["standardMessage"] = {"text": {"body": body}}
        item.update(extra)
        items.append(item)

    def moment(max_days_ago: float) -> int:
        return now_ms - int(rng.random() * max_days_ago * DAY_MS)

    for _ in range(3000 * scale):
        add("2", "2", moment(400), meow(rng))
    for _ in range(150 * scale):
        add("2", "1", moment(400), rng.choice(["haha", "cute", "meow to you too", sentence(rng)]))

    add("3", "3", moment(300), chapter(rng, 100_000))
    add("3", "3", moment(10), chapter(rng, 3_000))
    for _ in range(8):
        add("3", rng.choice("13"), moment(300), sentence(rng))

    for _ in range(100):
        add("4", "4", moment(400), CHAIN_LETTER)
    for _ in range(20):
        add("4", "1", moment(400), rng.choice(["Please stop.", "Not again", sentence(rng)]))

    for _ in range(1500 * scale):
        add("5", rng.choice("15"), moment(400), sentence(rng))
    add(
        "5",
        "5",
        moment(5),
        "Replying to that",
        standardMessage={
            "text": {"body": "Replying to that"},
            "quote": {"authorId": "1", "text": {"body": "quoted " * 5000}},
        },
    )
    add(
        "5",
        "5",
        moment(5),
        None,
        standardMessage={"text": {"body": "fixed typo"}},
        revisions=[{"standardMessage": {"text": {"body": "fxied tpyo " * 1000}}}],
    )

    for _ in range(400):
        add(
            "6",
            "6",
            moment(400),
            None,
            stickerMessage={"sticker": {"packId": "00", "stickerId": 1, "emoji": "x"}},
        )
    for _ in range(100):
        add(
            "6",
            "6",
            moment(400),
            None,
            standardMessage={"attachments": [{"pointer": {"contentType": "image/jpeg"}}]},
        )
    for _ in range(20):
        add("6", "1", moment(400), "ok")

    for _ in range(800 * scale):
        add("7", rng.choice("12345"), moment(400), sentence(rng))
    # Directionless items (calls, group changes) are not messages and must be ignored.
    items.append(
        {
            "chatId": "c7",
            "authorId": "1",
            "dateSent": str(moment(20)),
            "directionless": {},
            "updateMessage": {"simpleUpdate": {"type": "JOINED_SIGNAL"}},
        }
    )
    add("1", "1", moment(30), "note to self: buy cat food")

    items.sort(key=lambda item: int(item["dateSent"]))
    records.extend({"chatItem": item} for item in items)
    return records


def write_fake_export(
    output_dir: Path, seed: int = 7, scale: int = 1, now_ms: int | None = None
) -> Path:
    rng = random.Random(seed)
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / "main.jsonl"
    with path.open("w", encoding="utf-8") as handle:
        for record in build_records(rng, now_ms, scale):
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("output_dir", type=Path)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument(
        "--scale", type=int, default=1, help="Multiply the large chats to test performance."
    )
    args = parser.parse_args()
    path = write_fake_export(args.output_dir, args.seed, args.scale)
    print(f"Wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
