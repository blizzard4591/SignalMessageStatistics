# SPDX-License-Identifier: GPL-3.0-or-later
"""Weight every message by the selected mode and add the weights up per contact."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from operator import attrgetter

from .export import Export, Message, Recipient
from .information import InformationModel
from .timing import Timings


@dataclass(frozen=True)
class Metric:
    unit: str
    description: str
    ratio_heading: str = ""


METRICS = {
    "count": Metric(unit="messages", description="Every message counts once."),
    "length": Metric(
        unit="characters",
        description=(
            "Each message is weighted by the length of its text in characters. "
            "Stickers, voice notes and attachments without a caption count as zero."
        ),
        ratio_heading="Chars/msg",
    ),
    "information": Metric(
        unit="info bytes",
        description=(
            "Each message is weighted by how unpredictable its text is, given everything said "
            "earlier in the same chat: roughly the number of bytes it would add to an ideally "
            "compressed copy of the chat. Repeated or predictable text such as 'meow' or "
            "'Mauuuuuu' costs almost nothing, new text about 1.5 to 3 bits per character. "
            "Messages without text count as zero."
        ),
        ratio_heading="Bits/char",
    ),
}


@dataclass
class Totals:
    # total/sent/received are weighted by the mode; messages/characters are plain counts.
    total: float = 0.0
    sent: float = 0.0
    received: float = 0.0
    messages: int = 0
    characters: int = 0

    def add(self, weight: float, outgoing: bool, characters: int) -> None:
        self.total += weight
        if outgoing:
            self.sent += weight
        else:
            self.received += weight
        self.messages += 1
        self.characters += characters


@dataclass
class ContactStats:
    recipient_id: str
    label: str
    kind: str
    lifetime: Totals = field(default_factory=Totals)
    window: Totals = field(default_factory=Totals)  # the last --days days
    first_seen: datetime | None = None
    last_seen: datetime | None = None
    events: list[tuple[datetime, float]] = field(default_factory=list)  # (time, weight)

    def totals(self, window: bool) -> Totals:
        return self.window if window else self.lifetime


def weighted_messages(messages: Iterable[Message], mode: str) -> Iterator[tuple[Message, float]]:
    """Yield each message of one chat in chronological order, with its weight under mode."""
    if mode not in METRICS:
        raise ValueError(f"Unknown mode {mode!r}")
    # The information model prices each message by what the chat said before it,
    # so it needs the chat in chronological order and starts fresh for each one.
    model = InformationModel() if mode == "information" else None
    for message in sorted(messages, key=attrgetter("date_sent")):
        if mode == "length":
            yield message, float(len(message.text))
        elif model is not None:
            yield message, model.message_bits(message.text) / 8
        else:
            yield message, 1.0


def to_local_datetime(timestamp_ms: int) -> datetime:
    return datetime.fromtimestamp(timestamp_ms / 1000, tz=timezone.utc).astimezone()


def aggregate_stats(
    export: Export,
    days: int,
    mode: str = "count",
    now: datetime | None = None,
    timings: Timings | None = None,
) -> list[ContactStats]:
    """Return per-contact statistics, heaviest contact first. Notes to self are skipped."""
    if timings is None:
        timings = Timings()
    cutoff = (now or datetime.now().astimezone()) - timedelta(days=days)
    by_recipient: dict[str, ContactStats] = {}

    for conversation in export.conversations:
        if not conversation.recipient_id or not conversation.messages:
            continue
        recipient = export.recipients.get(conversation.recipient_id) or Recipient(
            conversation.recipient_id
        )
        if recipient.kind == "self":
            continue
        stats = by_recipient.setdefault(
            recipient.id, ContactStats(recipient.id, recipient.label, recipient.kind or "unknown")
        )

        with timings.phase("Weigh messages"):
            weighted = list(weighted_messages(conversation.messages, mode))
        with timings.phase("Add up per contact"):
            for message, weight in weighted:
                timestamp = to_local_datetime(message.date_sent)
                characters = len(message.text)
                stats.lifetime.add(weight, message.outgoing, characters)
                if timestamp >= cutoff:
                    stats.window.add(weight, message.outgoing, characters)
                stats.events.append((timestamp, weight))
                if stats.first_seen is None or timestamp < stats.first_seen:
                    stats.first_seen = timestamp
                if stats.last_seen is None or timestamp > stats.last_seen:
                    stats.last_seen = timestamp

    return ranked(by_recipient.values())


def ranked(stats: Iterable[ContactStats], window: bool = False) -> list[ContactStats]:
    """Contacts with at least one message in the period, heaviest first."""
    return sorted(
        (stat for stat in stats if stat.totals(window).messages),
        key=lambda stat: stat.totals(window).total,
        reverse=True,
    )
