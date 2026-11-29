# SPDX-License-Identifier: GPL-3.0-or-later
"""Read a Signal export into plain records.

Two layouts are supported: main.jsonl as written by Signal's backup export, and an older
recipients.csv plus messages.json pair.
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple


@dataclass(frozen=True)
class Recipient:
    id: str
    name: str = ""
    identifier: str = ""
    kind: str = "unknown"

    @property
    def label(self) -> str:
        if self.name:
            return self.name
        if self.identifier:
            return self.identifier
        if self.kind and self.kind != "unknown":
            return f"{self.kind} {self.id}"
        return f"Recipient {self.id}"


class Message(NamedTuple):
    date_sent: int  # milliseconds since the epoch
    outgoing: bool
    # What the author typed: no quoted text, link previews or earlier edits.
    # Empty for stickers, attachments without a caption and similar.
    text: str = ""


@dataclass
class Conversation:
    recipient_id: str
    messages: list[Message] = field(default_factory=list)


@dataclass
class Export:
    path: Path
    format: str
    recipients: dict[str, Recipient]
    conversations: list[Conversation]


def locate_data_dir(data_dir: Path) -> Path:
    if (data_dir / "main.jsonl").is_file() or (
        (data_dir / "recipients.csv").is_file() and (data_dir / "messages.json").is_file()
    ):
        return data_dir

    candidates = sorted(
        path.parent for path in data_dir.glob("signal-export-*/main.jsonl") if path.is_file()
    )
    if len(candidates) == 1:
        return candidates[0]
    if len(candidates) > 1:
        raise FileNotFoundError(
            f"Found multiple Signal exports in {data_dir}; select one with --data-dir."
        )
    raise FileNotFoundError(
        f"No Signal export found in {data_dir}. Expected main.jsonl or "
        "recipients.csv plus messages.json."
    )


def load_export(data_dir: Path) -> Export:
    """Load the export in data_dir, or in its single signal-export-* subfolder."""
    data_dir = locate_data_dir(data_dir)
    if (data_dir / "main.jsonl").is_file():
        recipients, conversations = load_signal_jsonl(data_dir / "main.jsonl")
        return Export(data_dir, "Signal JSONL", recipients, conversations)
    recipients, conversations = load_legacy_export(data_dir)
    return Export(data_dir, "legacy CSV/JSON", recipients, conversations)


def load_signal_jsonl(path: Path) -> tuple[dict[str, Recipient], list[Conversation]]:
    recipients: dict[str, Recipient] = {}
    chat_recipients: dict[str, str] = {}
    # Only what the statistics need is kept. Message text stays in memory for the length and
    # information metrics and never reaches the report; keys and attachments are discarded.
    items: list[tuple[str, Message]] = []

    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError as error:
                raise ValueError(f"Invalid JSON on line {line_number} of {path}") from error
            if not isinstance(record, dict):
                continue

            if isinstance(record.get("recipient"), dict):
                recipient = parse_recipient(record["recipient"])
                if recipient.id:
                    recipients[recipient.id] = recipient
            elif isinstance(record.get("chat"), dict):
                chat = record["chat"]
                chat_id = str(chat.get("id") or "")
                recipient_id = str(chat.get("recipientId") or "")
                if chat_id and recipient_id:
                    chat_recipients[chat_id] = recipient_id
            elif isinstance(record.get("chatItem"), dict):
                item = parse_chat_item(record["chatItem"])
                if item is not None:
                    items.append(item)

    # Chat items may come before their chat record, so they are grouped only at the end.
    conversations = {
        chat_id: Conversation(recipient_id) for chat_id, recipient_id in chat_recipients.items()
    }
    for chat_id, message in items:
        conversation = conversations.get(chat_id)
        if conversation is not None:
            conversation.messages.append(message)
    return recipients, list(conversations.values())


def parse_recipient(recipient: dict) -> Recipient:
    recipient_id = str(recipient.get("id") or "")

    if isinstance(recipient.get("contact"), dict):
        contact = recipient["contact"]
        identifier = contact.get("e164") or contact.get("aci") or contact.get("pni") or ""
        return Recipient(recipient_id, contact_name(contact), str(identifier).strip(), "contact")
    if isinstance(recipient.get("group"), dict):
        title = (recipient["group"].get("snapshot") or {}).get("title") or ""
        if isinstance(title, dict):
            title = title.get("title") or ""
        return Recipient(recipient_id, str(title).strip(), kind="group")
    if isinstance(recipient.get("self"), dict):
        return Recipient(recipient_id, "You", kind="self")
    if isinstance(recipient.get("releaseNotes"), dict):
        return Recipient(recipient_id, "Signal release notes", kind="release notes")
    if isinstance(recipient.get("distributionList"), dict):
        name = (recipient["distributionList"].get("distributionList") or {}).get("name") or ""
        return Recipient(recipient_id, str(name).strip(), kind="distribution list")
    return Recipient(recipient_id)


def contact_name(contact: dict) -> str:
    nickname = contact.get("nickname")
    candidates = []
    if isinstance(nickname, dict):
        candidates.append(joined_name(nickname.get("given"), nickname.get("family")))
    candidates += [
        joined_name(contact.get("systemGivenName"), contact.get("systemFamilyName")),
        str(contact.get("systemNickname") or "").strip(),
        joined_name(contact.get("profileGivenName"), contact.get("profileFamilyName")),
    ]
    return next((name for name in candidates if name), "")


def joined_name(*parts: object) -> str:
    return " ".join(str(part).strip() for part in parts if str(part or "").strip())


def parse_chat_item(item: dict) -> tuple[str, Message] | None:
    """Return (chat id, message), or None for calls, group changes and other system events."""
    if isinstance(item.get("outgoing"), dict):
        outgoing = True
    elif isinstance(item.get("incoming"), dict):
        outgoing = False
    else:
        return None

    chat_id = str(item.get("chatId") or "")
    date_sent = str(item.get("dateSent") or "")
    if not chat_id or not date_sent:
        return None
    return chat_id, Message(int(date_sent), outgoing, chat_item_text(item))


def chat_item_text(item: dict) -> str:
    """Return the text a chat item's author wrote, without quoted text or link previews.

    Edited messages carry their latest text here; earlier versions in "revisions" are ignored.
    """
    message = item.get("standardMessage")
    text = message.get("text") if isinstance(message, dict) else None
    body = text.get("body") if isinstance(text, dict) else None
    return body if isinstance(body, str) else ""


def load_legacy_export(data_dir: Path) -> tuple[dict[str, Recipient], list[Conversation]]:
    recipients: dict[str, Recipient] = {}
    with (data_dir / "recipients.csv").open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            recipients[row["id"]] = Recipient(
                row["id"],
                (row.get("name") or "").strip(),
                (row.get("identifier") or "").strip(),
                (row.get("type") or "").strip() or "unknown",
            )

    with (data_dir / "messages.json").open(encoding="utf-8") as handle:
        raw_conversations: dict[str, dict] = json.load(handle)

    conversations = []
    for raw in raw_conversations.values():
        messages = []
        for message in raw.get("messages") or []:
            body = message.get("body")
            messages.append(
                Message(
                    int(message["dateSent"]),
                    message.get("sender") == "me",
                    body if isinstance(body, str) else "",
                )
            )
        conversations.append(Conversation(str(raw.get("recipientId") or ""), messages))
    return recipients, conversations
