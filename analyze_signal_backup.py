from __future__ import annotations

import argparse
import csv
import json
import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path


@dataclass
class ContactStats:
    recipient_id: str
    label: str
    kind: str
    # total/sent/received are weighted by the selected --mode;
    # messages/characters are plain counts, whatever the mode.
    total: float = 0
    sent: float = 0
    received: float = 0
    messages: int = 0
    characters: int = 0
    first_seen: datetime | None = None
    last_seen: datetime | None = None
    window_total: float = 0
    window_sent: float = 0
    window_received: float = 0
    window_messages: int = 0
    window_characters: int = 0
    # (timestamp, weight) for every message.
    events: list[tuple[datetime, float]] = field(default_factory=list)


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
        self.contexts: dict[str, dict[str, int]] = {}
        self.context_totals: dict[str, int] = {}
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
        totals = self.context_totals
        bits = 0.0

        for index in range(order, len(padded)):
            symbol = padded[index]
            keys = [padded[index - length : index] for length in range(order, -1, -1)]
            for key in keys:
                counts = contexts.get(key)
                if counts is None:
                    continue
                denominator = totals[key] + len(counts)
                occurrences = counts.get(symbol)
                if occurrences:
                    bits += math.log2(denominator / occurrences)
                    break
                # Escape: the symbol never followed this context, try a shorter one.
                bits += math.log2(denominator / len(counts))
            else:
                # First time this chat uses the character: spell it out in UTF-8.
                bits += 8 * len(symbol.encode("utf-8", "surrogatepass"))

            for key in keys:
                counts = contexts.setdefault(key, {})
                counts[symbol] = counts.get(symbol, 0) + 1
                totals[key] = totals.get(key, 0) + 1

        return bits


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate message statistics from a Signal backup export."
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path(r"U:\SignalBackups\out\blub"),
        help=(
            "Folder containing main.jsonl, or messages.json and recipients.csv. "
            "A single signal-export-* child folder is detected automatically."
        ),
    )
    parser.add_argument(
        "--days",
        type=int,
        default=14,
        help="Rolling window size in days for the second report.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help=(
            "HTML report output path. Defaults to signal_stats/signal_backup_report.html, "
            "with the mode appended for --mode length and --mode information."
        ),
    )
    parser.add_argument(
        "--mode",
        choices=sorted(METRICS),
        default="count",
        help=(
            "How to weight each message: count (every message is 1), length (characters "
            "of text), or information (how much new text a message contains, so spam such "
            "as 'meow' or 'Mauuuuu' counts for almost nothing)."
        ),
    )
    parser.add_argument(
        "--top",
        type=int,
        default=12,
        help="Number of contacts to keep in each pie chart before grouping the rest into Other.",
    )
    parser.add_argument(
        "--include-all",
        action="store_true",
        help="Include a cumulative line for all contacts combined.",
    )
    parser.add_argument(
        "--log-scale",
        action="store_true",
        help="Use a logarithmic scale for the Y axis in the line chart.",
    )
    return parser.parse_args()


def load_recipients(path: Path) -> dict[str, dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return {row["id"]: row for row in csv.DictReader(handle)}


def load_messages(path: Path) -> dict[str, dict]:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def joined_name(*parts: object) -> str:
    return " ".join(str(part).strip() for part in parts if str(part or "").strip())


def contact_name(contact: dict) -> str:
    nickname = contact.get("nickname")
    if isinstance(nickname, dict):
        name = joined_name(nickname.get("given"), nickname.get("family"))
        if name:
            return name

    for name in (
        joined_name(contact.get("systemGivenName"), contact.get("systemFamilyName")),
        str(contact.get("systemNickname") or "").strip(),
        joined_name(contact.get("profileGivenName"), contact.get("profileFamilyName")),
    ):
        if name:
            return name
    return ""


def normalize_signal_recipient(recipient: dict) -> tuple[str, dict[str, str]]:
    recipient_id = str(recipient.get("id") or "")
    normalized = {"id": recipient_id, "name": "", "identifier": "", "type": "unknown"}

    if isinstance(recipient.get("contact"), dict):
        contact = recipient["contact"]
        normalized.update(
            name=contact_name(contact),
            identifier=str(contact.get("e164") or contact.get("aci") or contact.get("pni") or ""),
            type="contact",
        )
    elif isinstance(recipient.get("group"), dict):
        snapshot = recipient["group"].get("snapshot") or {}
        title = snapshot.get("title") or ""
        if isinstance(title, dict):
            title = title.get("title") or ""
        normalized.update(name=str(title), type="group")
    elif isinstance(recipient.get("self"), dict):
        normalized.update(name="You", type="self")
    elif isinstance(recipient.get("releaseNotes"), dict):
        normalized.update(name="Signal release notes", type="release notes")
    elif isinstance(recipient.get("distributionList"), dict):
        distribution_list = recipient["distributionList"].get("distributionList") or {}
        normalized.update(name=str(distribution_list.get("name") or ""), type="distribution list")

    return recipient_id, normalized


def chat_item_text(item: dict) -> str:
    """Return the text a chat item's author wrote, without quoted text or link previews.

    Edited messages carry their latest text here; earlier versions in "revisions" are ignored.
    """
    message = item.get("standardMessage")
    if not isinstance(message, dict):
        return ""
    text = message.get("text")
    if not isinstance(text, dict):
        return ""
    body = text.get("body")
    return body if isinstance(body, str) else ""


def load_signal_jsonl(path: Path) -> tuple[dict[str, dict[str, str]], dict[str, dict]]:
    recipients: dict[str, dict[str, str]] = {}
    chat_recipients: dict[str, str] = {}
    # Keep only the fields needed for statistics. Message text is held in memory to compute
    # the length and information metrics and never reaches the report; keys are discarded.
    chat_items: list[tuple[str, str, str, str]] = []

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
                recipient_id, recipient = normalize_signal_recipient(record["recipient"])
                if recipient_id:
                    recipients[recipient_id] = recipient
            elif isinstance(record.get("chat"), dict):
                chat = record["chat"]
                chat_id = str(chat.get("id") or "")
                recipient_id = str(chat.get("recipientId") or "")
                if chat_id and recipient_id:
                    chat_recipients[chat_id] = recipient_id
            elif isinstance(record.get("chatItem"), dict):
                item = record["chatItem"]
                if isinstance(item.get("outgoing"), dict):
                    sender = "me"
                elif isinstance(item.get("incoming"), dict):
                    sender = "other"
                else:
                    # Directionless records are calls, group changes, and other system events.
                    continue

                chat_id = str(item.get("chatId") or "")
                date_sent = str(item.get("dateSent") or "")
                if chat_id and date_sent:
                    chat_items.append((chat_id, date_sent, sender, chat_item_text(item)))

    conversations: dict[str, dict] = {
        chat_id: {"recipientId": recipient_id, "messages": []}
        for chat_id, recipient_id in chat_recipients.items()
    }
    for chat_id, date_sent, sender, body in chat_items:
        conversation = conversations.get(chat_id)
        if conversation is not None:
            conversation["messages"].append(
                {"dateSent": date_sent, "sender": sender, "body": body}
            )

    return recipients, conversations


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


def load_export(data_dir: Path) -> tuple[dict[str, dict[str, str]], dict[str, dict], str]:
    jsonl_path = data_dir / "main.jsonl"
    if jsonl_path.is_file():
        recipients, conversations = load_signal_jsonl(jsonl_path)
        return recipients, conversations, "Signal JSONL"

    recipients = load_recipients(data_dir / "recipients.csv")
    conversations = load_messages(data_dir / "messages.json")
    return recipients, conversations, "legacy CSV/JSON"


def recipient_label(recipient: dict[str, str] | None, recipient_id: str) -> str:
    if not recipient:
        return f"Recipient {recipient_id}"

    name = (recipient.get("name") or "").strip()
    identifier = (recipient.get("identifier") or "").strip()
    kind = (recipient.get("type") or "").strip()

    if name:
        return name
    if identifier:
        return identifier
    if kind:
        return f"{kind} {recipient_id}"
    return f"Recipient {recipient_id}"


def to_local_datetime(timestamp_ms: str) -> datetime:
    return datetime.fromtimestamp(int(timestamp_ms) / 1000, tz=timezone.utc).astimezone()


def percent(value: int, total: int) -> str:
    if total == 0:
        return "0.0%"
    return f"{value / total * 100:.1f}%"


def hex_color(index: int) -> str:
    palette = [
        "#0F766E",
        "#2563EB",
        "#EA580C",
        "#7C3AED",
        "#DB2777",
        "#059669",
        "#D97706",
        "#DC2626",
        "#4F46E5",
        "#0891B2",
        "#9333EA",
        "#16A34A",
        "#6B7280",
    ]
    return palette[index % len(palette)]


def format_amount(value: float) -> str:
    return f"{round(value):,}"


def aggregate_stats(
    recipients: dict[str, dict[str, str]],
    messages_by_conversation: dict[str, dict],
    days: int,
    mode: str = "count",
) -> tuple[dict[str, ContactStats], int, datetime | None, datetime | None]:
    cutoff = datetime.now().astimezone() - timedelta(days=days)
    stats_by_recipient: dict[str, ContactStats] = {}
    total_messages = 0
    earliest: datetime | None = None
    latest: datetime | None = None

    for conversation in messages_by_conversation.values():
        recipient_id = str(conversation.get("recipientId") or "")
        messages = conversation.get("messages") or []
        if not recipient_id or not messages:
            continue

        recipient = recipients.get(recipient_id)
        if recipient and recipient.get("type") == "self":
            continue

        stats = stats_by_recipient.setdefault(
            recipient_id,
            ContactStats(
                recipient_id=recipient_id,
                label=recipient_label(recipient, recipient_id),
                kind=(recipient.get("type") if recipient else "unknown") or "unknown",
            ),
        )

        # The information model prices each message by what the chat said before it,
        # so it needs every chat in chronological order and starts fresh for each one.
        model = InformationModel() if mode == "information" else None
        for message in sorted(messages, key=lambda item: int(item["dateSent"])):
            timestamp = to_local_datetime(message["dateSent"])
            total_messages += 1

            if earliest is None or timestamp < earliest:
                earliest = timestamp
            if latest is None or timestamp > latest:
                latest = timestamp

            body = message.get("body")
            text = body if isinstance(body, str) else ""
            characters = len(text)
            if mode == "length":
                weight = float(characters)
            elif model is not None:
                weight = model.message_bits(text) / 8
            else:
                weight = 1.0

            outgoing = message.get("sender") == "me"
            stats.total += weight
            stats.messages += 1
            stats.characters += characters
            stats.events.append((timestamp, weight))
            if outgoing:
                stats.sent += weight
            else:
                stats.received += weight

            if timestamp >= cutoff:
                stats.window_total += weight
                stats.window_messages += 1
                stats.window_characters += characters
                if outgoing:
                    stats.window_sent += weight
                else:
                    stats.window_received += weight

            if stats.first_seen is None or timestamp < stats.first_seen:
                stats.first_seen = timestamp
            if stats.last_seen is None or timestamp > stats.last_seen:
                stats.last_seen = timestamp

    return stats_by_recipient, total_messages, earliest, latest


def top_with_other(items: list[tuple[str, int]], top_n: int) -> list[tuple[str, int]]:
    visible = items[:top_n]
    remainder = items[top_n:]
    other_total = sum(value for _, value in remainder)
    if other_total:
        visible.append(("Other", other_total))
    return visible


def escape_html(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def safe_terminal_text(text: str) -> str:
    return "".join(character if character.isprintable() else "?" for character in text)


def running_totals(stat: ContactStats) -> list[tuple[datetime, float]]:
    """Return (timestamp, accumulated weight) for each of a contact's messages, in time order."""
    totals: list[tuple[datetime, float]] = []
    accumulated = 0.0
    for timestamp, weight in sorted(stat.events, key=lambda event: event[0]):
        accumulated += weight
        totals.append((timestamp, accumulated))
    return totals


def build_cumulative_line_chart(
    stats: list[ContactStats],
    top_n: int = 10,
    include_all: bool = False,
    log_scale: bool = False,
    unit: str = "messages",
) -> str:
    """Build an SVG chart of each top contact's accumulated messages over time."""
    valid_stats = [stat for stat in stats if stat.events and stat.total > 0]
    if not valid_stats:
        return ""

    if include_all:
        all_events = sorted(
            (event for s in valid_stats for event in s.events), key=lambda event: event[0]
        )

        all_contacts_stat = ContactStats(
            recipient_id="all",
            label="All Contacts (Combined)",
            kind="overall",
        )
        all_contacts_stat.events = all_events
        all_contacts_stat.total = sum(weight for _, weight in all_events)

        top_stats = [all_contacts_stat] + valid_stats[:top_n]
        all_timestamps = [timestamp for timestamp, _ in all_events]
    else:
        top_stats = valid_stats[:top_n]
        all_timestamps = sorted(timestamp for s in top_stats for timestamp, _ in s.events)

    chart_start = min(all_timestamps)
    chart_end = max(all_timestamps)
    total_span = (chart_end - chart_start).total_seconds()
    if total_span == 0:
        return ""

    width, height = 1060, 430
    padding_left, padding_right, padding_top, padding_bottom = 72, 186, 24, 54
    plot_width = width - padding_left - padding_right
    plot_height = height - padding_top - padding_bottom
    max_count = max(stat.total for stat in top_stats)
    series_by_stat = [running_totals(stat) for stat in top_stats]

    def x_position(timestamp: datetime) -> float:
        elapsed = (timestamp - chart_start).total_seconds()
        return padding_left + elapsed / total_span * plot_width

    import math
    if log_scale and max_count > 0:
        log_max = math.log10(max_count) if max_count > 1 else 1.0
        def y_position(count: float) -> float:
            c = count if count >= 1 else 1
            return padding_top + plot_height * (1 - math.log10(c) / log_max)
    else:
        def y_position(count: float) -> float:
            return padding_top + plot_height * (1 - count / max_count)

    svg = [
        f'<svg id="cumulative-line-chart-svg" viewBox="0 0 {width} {height}" role="img" '
        'aria-label="Accumulated messages over time" style="user-select:none;-webkit-user-select:none;">',
        '<g id="chart-axes">',
        (
            f'<rect x="{padding_left}" y="{padding_top}" width="{plot_width}" '
            f'height="{plot_height}" fill="rgba(255,255,255,0.45)" rx="6"/>'
        ),
    ]

    lines_to_draw = []
    if log_scale:
        log_max_int = int(math.ceil(math.log10(max_count))) if max_count > 0 else 1
        for power in range(log_max_int + 1):
            lines_to_draw.append(10 ** power)
    else:
        lines_to_draw = [round(max_count * i / 5) for i in range(6)]

    for value in lines_to_draw:
        y = y_position(value)
        if y < padding_top:
            continue
        svg.append(
            f'<line x1="{padding_left}" y1="{y:.1f}" '
            f'x2="{padding_left + plot_width}" y2="{y:.1f}" '
            'stroke="rgba(31,41,55,0.1)" stroke-width="1"/>'
        )
        svg.append(
            f'<text x="{padding_left - 6}" y="{y + 4:.1f}" text-anchor="end" '
            f'font-size="11" fill="#6b7280">{value:,}</text>'
        )

    tick = chart_start.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    month_ticks: list[datetime] = []
    while tick <= chart_end:
        if tick >= chart_start:
            month_ticks.append(tick)
        tick = tick.replace(
            year=tick.year + (1 if tick.month == 12 else 0),
            month=1 if tick.month == 12 else tick.month + 1,
        )

    interval = 1
    for candidate in [1, 2, 3, 6, 12]:
        if len(month_ticks) / candidate <= 10:
            interval = candidate
            break

    for index, month_tick in enumerate(month_ticks):
        x = x_position(month_tick)
        svg.append(
            f'<line x1="{x:.1f}" y1="{padding_top}" x2="{x:.1f}" '
            f'y2="{padding_top + plot_height}" '
            'stroke="rgba(31,41,55,0.07)" stroke-width="1"/>'
        )
        if index % interval == 0:
            label = (
                month_tick.strftime("%b %Y")
                if interval >= 6
                else month_tick.strftime("%b '%y")
            )
            svg.append(
                f'<text x="{x:.1f}" y="{padding_top + plot_height + 18}" '
                f'text-anchor="middle" font-size="11" fill="#6b7280">{label}</text>'
            )

    svg.append(
        f'<line x1="{padding_left}" y1="{padding_top}" x2="{padding_left}" '
        f'y2="{padding_top + plot_height}" '
        'stroke="rgba(31,41,55,0.2)" stroke-width="1.5"/>'
    )
    svg.append(
        f'<line x1="{padding_left}" y1="{padding_top + plot_height}" '
        f'x2="{padding_left + plot_width}" y2="{padding_top + plot_height}" '
        'stroke="rgba(31,41,55,0.2)" stroke-width="1.5"/>'
    )
    svg.append('</g>')

    svg.append(f'<svg id="chart-inner" x="{padding_left}" y="{padding_top}" width="{plot_width}" height="{plot_height}" viewBox="{padding_left} {padding_top} {plot_width} {plot_height}" preserveAspectRatio="none">')
    for index, series in enumerate(series_by_stat):
        points = " ".join(
            f"{x_position(timestamp):.1f},{y_position(count):.1f}"
            for timestamp, count in series
        )
        svg.append(
            f'<polyline points="{points}" fill="none" stroke="{hex_color(index)}" '
            'stroke-width="2" stroke-linejoin="round" stroke-linecap="round" '
            'opacity="0.9" vector-effect="non-scaling-stroke"/>'
        )
    svg.append('</svg>')

    legend_x = padding_left + plot_width + 16
    for index, stat in enumerate(top_stats):
        legend_y = padding_top + index * 26
        label = stat.label if len(stat.label) <= 20 else f"{stat.label[:19]}..."
        svg.append(
            f'<rect x="{legend_x}" y="{legend_y}" width="12" height="12" '
            f'rx="3" fill="{hex_color(index)}"/>'
        )
        svg.append(
            f'<text x="{legend_x + 16}" y="{legend_y + 10}" '
            f'font-size="12" fill="#374151">{escape_html(label)}</text>'
        )

    svg.append("</svg>")

    import json
    js_data = []
    for index, (stat, series) in enumerate(zip(top_stats, series_by_stat)):
        points_js = []
        last_px = -2.0
        for position, (timestamp, count) in enumerate(series, start=1):
            px = round(x_position(timestamp), 1)
            if px - last_px >= 1.0 or position == len(series):
                points_js.append([px, timestamp.timestamp() * 1000, round(count)])
                last_px = px
        js_data.append({
            "label": stat.label if len(stat.label) <= 20 else f"{stat.label[:19]}...",
            "color": hex_color(index),
            "points": points_js
        })

    js_payload = json.dumps(js_data, separators=(",", ":"))
    
    script_html = f"""
    <script>
    (function() {{
        const svg = document.getElementById('cumulative-line-chart-svg');
        const data = {js_payload};
        const PL = {padding_left};
        const PW = {plot_width};
        const PT = {padding_top};
        const PH = {plot_height};
        const MC = {max_count};
        const TS_START = {chart_start.timestamp() * 1000};
        const TS_SPAN = {total_span * 1000};
        const LOG_SCALE = {str(log_scale).lower()};
        const LOG_MAX = {math.log10(max_count) if log_scale and max_count > 1 else 1.0};
        
        const ns = "http://www.w3.org/2000/svg";
        const cursor = document.createElementNS(ns, 'line');
        cursor.setAttribute('stroke', 'rgba(0,0,0,0.2)');
        cursor.setAttribute('stroke-width', '1.5');
        cursor.setAttribute('stroke-dasharray', '4 4');
        cursor.setAttribute('y1', PT);
        cursor.setAttribute('y2', PT + PH);
        cursor.style.display = 'none';
        svg.appendChild(cursor);
        
        const tt = document.createElementNS(ns, 'g');
        tt.style.display = 'none';
        tt.style.pointerEvents = 'none';
        
        const ttBg = document.createElementNS(ns, 'rect');
        ttBg.setAttribute('fill', 'rgba(255, 252, 247, 0.95)');
        ttBg.setAttribute('stroke', 'rgba(31, 41, 55, 0.12)');
        ttBg.setAttribute('rx', '6');
        tt.appendChild(ttBg);
        
        const ttDate = document.createElementNS(ns, 'text');
        ttDate.setAttribute('font-size', '12');
        ttDate.setAttribute('font-weight', 'bold');
        ttDate.setAttribute('fill', '#111827');
        tt.appendChild(ttDate);
        
        const selectionRect = document.createElementNS(ns, 'rect');
        selectionRect.setAttribute('fill', 'rgba(37, 99, 235, 0.1)');
        selectionRect.setAttribute('stroke', 'rgba(37, 99, 235, 0.5)');
        selectionRect.setAttribute('stroke-width', '1');
        selectionRect.style.display = 'none';
        svg.appendChild(selectionRect);

        let isDragging = false;
        let dragStart = null;
        let currentVB = {{x: PL, y: PT, w: PW, h: PH}};

        svg.addEventListener('mousedown', e => {{
            let pt = svg.createSVGPoint(); pt.x = e.clientX; pt.y = e.clientY;
            let svgP;
            try {{ svgP = pt.matrixTransform(svg.getScreenCTM().inverse()); }} catch(err) {{ return; }}
            if (svgP.x >= PL && svgP.x <= PL + PW && svgP.y >= PT && svgP.y <= PT + PH) {{
                isDragging = true;
                dragStart = svgP;
                selectionRect.setAttribute('x', svgP.x);
                selectionRect.setAttribute('y', PT);
                selectionRect.setAttribute('width', 0);
                selectionRect.setAttribute('height', PH);
                selectionRect.style.display = '';
            }}
            e.preventDefault();
        }});

        document.addEventListener('mouseup', e => {{
             if (isDragging) {{
                  isDragging = false;
                  selectionRect.style.display = 'none';
                  
                  let pt = svg.createSVGPoint(); pt.x = e.clientX; pt.y = e.clientY;
                  let svgP;
                  try {{ svgP = pt.matrixTransform(svg.getScreenCTM().inverse()); }} catch(err) {{ return; }}
                  
                  let endX = Math.max(PL, Math.min(PL+PW, svgP.x));
                  let selX = Math.min(dragStart.x, endX);
                  let selW = Math.abs(endX - dragStart.x);
                  
                  if (selW > 10) {{
                      let nX = currentVB.x + currentVB.w * ((selX - PL) / PW);
                      let nW = currentVB.w * (selW / PW);
                      currentVB = {{x: nX, y: PT, w: nW, h: PH}};
                      document.getElementById('chart-inner').setAttribute('viewBox', `${{nX}} ${{PT}} ${{nW}} ${{PH}}`);
                      document.getElementById('chart-axes').style.opacity = '0.35';
                      tt.style.display = 'none';
                      cursor.style.display = 'none';
                      data.forEach(s => s.circle && (s.circle.style.display = 'none'));
                  }}
             }}
        }});

        svg.addEventListener('dblclick', e => {{
            currentVB = {{x: PL, y: PT, w: PW, h: PH}};
            document.getElementById('chart-inner').setAttribute('viewBox', `${{PL}} ${{PT}} ${{PW}} ${{PH}}`);
            document.getElementById('chart-axes').style.opacity = '1.0';
            tt.style.display = 'none';
            cursor.style.display = 'none';
            data.forEach(s => s.circle && (s.circle.style.display = 'none'));
        }});
        
        const ttTexts = [];
        data.forEach((_, i) => {{
            const t = document.createElementNS(ns, 'text');
            t.setAttribute('font-size', '11');
            t.setAttribute('font-weight', '600');
            tt.appendChild(t);
            ttTexts.push(t);
            
            const circle = document.createElementNS(ns, 'circle');
            circle.setAttribute('r', '4');
            circle.setAttribute('fill', data[i].color);
            circle.style.display = 'none';
            svg.appendChild(circle);
            data[i].circle = circle;
        }});
        
        svg.appendChild(tt);
        
        svg.addEventListener('mousemove', e => {{
            const pt = svg.createSVGPoint();
            pt.x = e.clientX;
            pt.y = e.clientY;
            let svgP;
            try {{ svgP = pt.matrixTransform(svg.getScreenCTM().inverse()); }} catch(err) {{ return; }}
            
            if (isDragging) {{
                let endX = Math.max(PL, Math.min(PL+PW, svgP.x));
                let selX = Math.min(dragStart.x, endX);
                let selW = Math.abs(endX - dragStart.x);
                selectionRect.setAttribute('x', selX);
                selectionRect.setAttribute('width', selW);
                return;
            }}

            let x = Math.max(PL, Math.min(PL + PW, svgP.x));
            cursor.setAttribute('x1', x);
            cursor.setAttribute('x2', x);
            cursor.style.display = '';
            tt.style.display = '';
            
            let hoverData = [];
            let dateStr = "";
            let dataX = currentVB.x + currentVB.w * ((x - PL) / PW);
            let baseTs = TS_START + ((dataX - PL) / PW) * TS_SPAN;
            
            data.forEach((series) => {{
                const pts = series.points;
                if (!pts.length) return;
                let L = 0, R = pts.length - 1;
                while(L < R) {{
                    let M = Math.floor((L+R)/2);
                    if (pts[M][0] < dataX) L = M + 1;
                    else R = M;
                }}
                if (L > 0 && Math.abs(pts[L-1][0] - dataX) < Math.abs(pts[L][0] - dataX)) L--;
                
                const p = pts[L];
                const cx = p[0];
                const c = p[2];
                const pTs = p[1];
                
                function formatGrad(grad) {{
                    if (grad >= 1) return grad.toFixed(1) + "/d";
                    if (grad * 7 >= 1) return (grad * 7).toFixed(1) + "/wk";
                    return (grad * 30).toFixed(1) + "/mo";
                }}
                
                let firstTs = pts[0][1];
                let totalGradStr = "-";
                let totalDays = (pTs - firstTs) / 86400000;
                if (totalDays > 0.5 && c > 0) {{
                    totalGradStr = formatGrad(c / totalDays);
                }}
                
                let localGradStr = "-";
                let start14 = pTs - 14 * 86400000;
                if (pTs > firstTs) {{
                    let actualStart = Math.max(firstTs, start14);
                    let daysWindow = (pTs - actualStart) / 86400000;
                    if (daysWindow > 0.1) {{
                        let l_ll = 0, l_rr = pts.length - 1;
                        while(l_ll <= l_rr) {{
                            let mm = Math.floor((l_ll + l_rr)/2);
                            if (pts[mm][1] <= actualStart) l_ll = mm + 1;
                            else l_rr = mm - 1;
                        }}
                        let startCount = l_rr >= 0 ? pts[l_rr][2] : 0;
                        localGradStr = formatGrad((c - startCount) / daysWindow);
                    }}
                }}
                
                let visX = PL + PW * ((cx - currentVB.x) / currentVB.w);
                let cy;
                if (LOG_SCALE) {{
                    cy = PT + PH * (1 - (c > 0 ? Math.log10(c) : 0) / LOG_MAX);
                }} else {{
                    cy = PT + PH * (1 - c / MC);
                }}
                let visY = PT + PH * ((cy - currentVB.y) / currentVB.h);

                series.circle.setAttribute('cx', visX);
                series.circle.setAttribute('cy', visY);
                series.circle.style.display = '';
                
                hoverData.push({{series: series, count: c, totalGrad: totalGradStr, localGrad: localGradStr}});
            }});
            
            if (baseTs) {{
                dateStr = new Date(baseTs).toLocaleDateString(undefined, {{year:'numeric', month:'short', day:'numeric'}});
            }}
            ttDate.textContent = dateStr;
            hoverData.sort((a, b) => b.count - a.count);
            
            let ty = 20;
            let maxW = ttDate.getBBox().width;
            
            hoverData.forEach((hd, i) => {{
                const t = ttTexts[i];
                t.textContent = `${{hd.series.label}}: ${{hd.count.toLocaleString()}} (Tot: ${{hd.totalGrad}}, 14d: ${{hd.localGrad}})`;
                t.setAttribute('fill', hd.series.color);
                t.setAttribute('y', ty + 16);
                t.style.display = '';
                ty += 16;
                maxW = Math.max(maxW, t.getBBox().width);
            }});
            
            for (let i = hoverData.length; i < ttTexts.length; i++) ttTexts[i].style.display = 'none';
            
            const padX = 10, padY = 10;
            ttBg.setAttribute('width', maxW + padX * 2);
            ttBg.setAttribute('height', ty + padY * 2 - 8);
            ttDate.setAttribute('x', padX);
            ttDate.setAttribute('y', padY + 12);
            ttTexts.forEach(t => t.setAttribute('x', padX));
            
            let tx = x + 15;
            let ty_tt = Math.max(PT, svgP.y - (ty + padY * 2) / 2);
            if (ty_tt + ty + padY * 2 > PT + PH) ty_tt = PT + PH - ty - padY * 2;
            
            if (tx + maxW + padX * 2 > PL + PW) {{
                tx = x - maxW - padX * 2 - 15;
            }}
            tt.setAttribute('transform', `translate(${{tx}}, ${{ty_tt}})`);
        }});
        
        svg.addEventListener('mouseleave', () => {{
            cursor.style.display = 'none';
            tt.style.display = 'none';
            data.forEach(s => s.circle && (s.circle.style.display = 'none'));
        }});
    }})();
    </script>
    """

    return f"""
    <section class="chart-card">
      <h2>Accumulated {escape_html(unit)} over time</h2>
      <p class="muted">Top {len(top_stats)} contacts by total {escape_html(unit)} &mdash; running total per contact plotted over time.</p>
      {''.join(svg)}
      {script_html}
    </section>
    """


def build_pie_svg(
    title: str,
    subtitle: str,
    items: list[tuple[str, float]],
    total: float,
    unit: str = "messages",
) -> str:
    width = 980
    height = 360
    cx = 185
    cy = 180
    radius = 130
    view_box = f"0 0 {width} {height}"

    if total == 0:
        return f"""
        <section class=\"chart-card\">
          <h2>{escape_html(title)}</h2>
          <p class=\"muted\">{escape_html(subtitle)}</p>
          <div class=\"empty-state\">No messages in this range.</div>
        </section>
        """

    svg_parts = [f'<svg viewBox="{view_box}" role="img" aria-label="{escape_html(title)}">']
    start_angle = -90.0

    for index, (label, value) in enumerate(items):
        if value <= 0:
            continue
        angle = (value / total) * 360.0
        end_angle = start_angle + angle
        large_arc = 1 if angle > 180 else 0
        start_x = cx + radius * math.cos(math.radians(start_angle))
        start_y = cy + radius * math.sin(math.radians(start_angle))
        end_x = cx + radius * math.cos(math.radians(end_angle))
        end_y = cy + radius * math.sin(math.radians(end_angle))
        color = hex_color(index)
        path = (
            f"M {cx} {cy} L {start_x:.2f} {start_y:.2f} "
            f"A {radius} {radius} 0 {large_arc} 1 {end_x:.2f} {end_y:.2f} Z"
        )
        svg_parts.append(f'<path d="{path}" fill="{color}" stroke="white" stroke-width="2" />')
        start_angle = end_angle

    svg_parts.append(f'<circle cx="{cx}" cy="{cy}" r="56" fill="#fffaf4" opacity="0.95" />')
    svg_parts.append(
        f'<text x="{cx}" y="{cy - 6}" text-anchor="middle" class="center-total">{format_amount(total)}</text>'
    )
    svg_parts.append(
        f'<text x="{cx}" y="{cy + 18}" text-anchor="middle" class="center-label">{escape_html(unit)}</text>'
    )
    svg_parts.append("</svg>")

    legend_rows = []
    for index, (label, value) in enumerate(items):
        legend_rows.append(
            f"""
            <li>
              <span class=\"swatch\" style=\"background:{hex_color(index)}\"></span>
              <span class=\"legend-label\">{escape_html(label)}</span>
              <span class=\"legend-value\">{format_amount(value)} ({percent(value, total)})</span>
            </li>
            """
        )

    return f"""
    <section class=\"chart-card\">
      <h2>{escape_html(title)}</h2>
      <p class=\"muted\">{escape_html(subtitle)}</p>
      <div class=\"chart-grid\">
        {''.join(svg_parts)}
        <ul class=\"legend\">{''.join(legend_rows)}</ul>
      </div>
    </section>
    """


def ratio_text(mode: str, total: float, messages: int, characters: int) -> str:
    """Per-contact ratio column: average message length, or information per character."""
    if mode == "length":
        return f"{characters / messages:.1f}" if messages else "-"
    if mode == "information":
        return f"{total * 8 / characters:.2f}" if characters else "-"
    return ""


def render_table(
    title: str, stats: list[ContactStats], window: bool = False, mode: str = "count"
) -> str:
    metric = METRICS[mode]
    weighted = mode != "count"
    rows = []
    total_sum = sum((s.window_total if window else s.total) for s in stats)
    for stat in stats:
        total = stat.window_total if window else stat.total
        sent = stat.window_sent if window else stat.sent
        received = stat.window_received if window else stat.received
        messages = stat.window_messages if window else stat.messages
        characters = stat.window_characters if window else stat.characters
        if messages == 0:
            continue
        messages_cell = f"<td>{messages:,}</td>" if weighted else ""
        ratio_cell = (
            f"<td>{ratio_text(mode, total, messages, characters)}</td>"
            if metric.ratio_heading
            else ""
        )
        rows.append(
            f"""
            <tr>
              <td>{escape_html(stat.label)}</td>
              <td>{escape_html(stat.kind)}</td>
              {messages_cell}
              <td>{format_amount(total)}</td>
              <td>{format_amount(sent)}</td>
              <td>{format_amount(received)}</td>
              <td>{percent(total, total_sum)}</td>
              {ratio_cell}
              <td>{stat.first_seen:%Y-%m-%d %H:%M}</td>
              <td>{stat.last_seen:%Y-%m-%d %H:%M}</td>
            </tr>
            """
        )

    columns = 8 + weighted + bool(metric.ratio_heading)
    if not rows:
        rows_html = f'<tr><td colspan="{columns}" class="muted">No messages in this range.</td></tr>'
    else:
        rows_html = "".join(rows)

    messages_heading = "<th>Messages</th>" if weighted else ""
    ratio_heading = f"<th>{escape_html(metric.ratio_heading)}</th>" if metric.ratio_heading else ""
    return f"""
    <section class=\"table-card\">
      <h2>{escape_html(title)}</h2>
      <table>
        <thead>
          <tr>
            <th>Contact</th>
            <th>Type</th>
            {messages_heading}
            <th>Total</th>
            <th>Sent</th>
            <th>Received</th>
            <th>Share</th>
            {ratio_heading}
            <th>First</th>
            <th>Last</th>
          </tr>
        </thead>
        <tbody>
          {rows_html}
        </tbody>
      </table>
      <p class=\"muted\">Total {escape_html(metric.unit)} in this section: {format_amount(total_sum)}</p>
    </section>
    """


def build_html_report(
    stats_by_recipient: dict[str, ContactStats],
    total_messages: int,
    earliest: datetime | None,
    latest: datetime | None,
    days: int,
    top_n: int,
    include_all: bool,
    log_scale: bool,
    mode: str = "count",
) -> str:
    metric = METRICS[mode]
    unit = metric.unit
    unit_title = unit[:1].upper() + unit[1:]
    table_suffix = "" if mode == "count" else f" ({unit})"
    stats = sorted(stats_by_recipient.values(), key=lambda item: item.total, reverse=True)
    window_stats = sorted(
        [stat for stat in stats if stat.window_messages > 0],
        key=lambda item: item.window_total,
        reverse=True,
    )

    total_chart_items = top_with_other([(stat.label, stat.total) for stat in stats], top_n)
    window_chart_items = top_with_other([(stat.label, stat.window_total) for stat in window_stats], top_n)

    total_sum = sum(stat.total for stat in stats)
    window_sum = sum(stat.window_total for stat in stats)
    total_sent = sum(stat.sent for stat in stats)
    total_received = sum(stat.received for stat in stats)
    window_sent = sum(stat.window_sent for stat in stats)
    window_received = sum(stat.window_received for stat in stats)

    earliest_text = earliest.strftime("%Y-%m-%d %H:%M") if earliest else "n/a"
    latest_text = latest.strftime("%Y-%m-%d %H:%M") if latest else "n/a"

    return f"""
<!doctype html>
<html lang=\"en\">
  <head>
    <meta charset=\"utf-8\" />
    <meta name=\"viewport\" content=\"width=device-width, initial-scale=1\" />
    <title>Signal backup statistics</title>
    <style>
      :root {{
        color-scheme: light;
        --bg: #f5efe6;
        --panel: rgba(255, 252, 247, 0.92);
        --text: #1f2937;
        --muted: #6b7280;
        --border: rgba(31, 41, 55, 0.12);
        --shadow: 0 18px 48px rgba(15, 23, 42, 0.08);
      }}
      * {{ box-sizing: border-box; }}
      body {{
        margin: 0;
        font-family: "Segoe UI", "Trebuchet MS", "Arial", sans-serif;
        color: var(--text);
        background:
          radial-gradient(circle at top left, rgba(15, 118, 110, 0.14), transparent 30%),
          radial-gradient(circle at top right, rgba(37, 99, 235, 0.12), transparent 28%),
          linear-gradient(180deg, #fbf7ef 0%, #f5efe6 100%);
      }}
      main {{ max-width: 1320px; margin: 0 auto; padding: 32px 20px 48px; }}
      .hero {{
        background: var(--panel);
        border: 1px solid var(--border);
        border-radius: 24px;
        padding: 28px 28px 22px;
        box-shadow: var(--shadow);
        backdrop-filter: blur(6px);
      }}
      .hero h1 {{ margin: 0 0 12px; font-size: clamp(2rem, 4vw, 3.4rem); line-height: 1; }}
      .hero p {{ margin: 0 0 8px; color: var(--muted); font-size: 1rem; }}
      .stats-grid {{
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
        gap: 12px;
        margin-top: 20px;
      }}
      .stat {{
        padding: 14px 16px;
        border-radius: 18px;
        background: rgba(255, 255, 255, 0.75);
        border: 1px solid rgba(31, 41, 55, 0.08);
      }}
      .stat .label {{ display: block; color: var(--muted); font-size: 0.85rem; margin-bottom: 6px; }}
      .stat .value {{ font-size: 1.6rem; font-weight: 700; }}
      .content {{ display: grid; gap: 18px; margin-top: 18px; }}
      .chart-card, .table-card {{
        background: var(--panel);
        border: 1px solid var(--border);
        border-radius: 24px;
        padding: 22px 22px 16px;
        box-shadow: var(--shadow);
        backdrop-filter: blur(6px);
      }}
      .chart-card h2, .table-card h2 {{ margin: 0 0 8px; font-size: 1.45rem; }}
      .muted {{ color: var(--muted); }}
      .chart-grid {{ display: grid; grid-template-columns: minmax(360px, 1.1fr) minmax(280px, 0.9fr); gap: 18px; align-items: center; }}
      svg {{ width: 100%; height: auto; display: block; }}
      .center-total {{ font-size: 28px; font-weight: 800; fill: #111827; }}
      .center-label {{ font-size: 13px; fill: #6b7280; }}
      .legend {{ list-style: none; padding: 0; margin: 0; display: grid; gap: 8px; max-height: 300px; overflow: auto; }}
      .legend li {{ display: grid; grid-template-columns: 14px 1fr auto; gap: 10px; align-items: center; }}
      .swatch {{ width: 14px; height: 14px; border-radius: 4px; display: inline-block; }}
      .legend-label {{ overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
      .legend-value {{ color: var(--muted); font-variant-numeric: tabular-nums; }}
      .empty-state {{ padding: 24px; border-radius: 16px; background: rgba(255, 255, 255, 0.7); border: 1px dashed var(--border); }}
      table {{ width: 100%; border-collapse: collapse; margin-top: 12px; }}
      th, td {{ padding: 10px 8px; border-bottom: 1px solid rgba(31, 41, 55, 0.08); text-align: left; vertical-align: top; }}
      th {{ font-size: 0.82rem; text-transform: uppercase; letter-spacing: 0.04em; color: var(--muted); }}
      td {{ font-variant-numeric: tabular-nums; }}
      @media (max-width: 900px) {{
        .chart-grid {{ grid-template-columns: 1fr; }}
        .legend {{ max-height: none; }}
      }}
    </style>
  </head>
  <body>
    <main>
      <section class=\"hero\">
        <h1>Signal message statistics</h1>
        <p>Backup total: {total_messages:,} messages across {len(stats_by_recipient):,} contacts.</p>
        <p>Export range: {escape_html(earliest_text)} to {escape_html(latest_text)}. Rolling window: last {days} days.</p>
        <p>Weighting ({escape_html(mode)}): {escape_html(metric.description)}</p>
        <div class=\"stats-grid\">
          <div class=\"stat\"><span class=\"label\">All {escape_html(unit)}</span><span class=\"value\">{format_amount(total_sum)}</span></div>
          <div class=\"stat\"><span class=\"label\">{escape_html(unit_title)} sent</span><span class=\"value\">{format_amount(total_sent)}</span></div>
          <div class=\"stat\"><span class=\"label\">{escape_html(unit_title)} received</span><span class=\"value\">{format_amount(total_received)}</span></div>
          <div class=\"stat\"><span class=\"label\">Last {days} days</span><span class=\"value\">{format_amount(window_sum)}</span></div>
          <div class=\"stat\"><span class=\"label\">Sent in window</span><span class=\"value\">{format_amount(window_sent)}</span></div>
          <div class=\"stat\"><span class=\"label\">Received in window</span><span class=\"value\">{format_amount(window_received)}</span></div>
        </div>
      </section>

      <section class=\"content\">
        {build_pie_svg(f'Total {unit} by contact', 'Lifetime total, grouped to the top contacts plus Other.', total_chart_items, total_sum, unit)}
        {build_pie_svg(f'{unit_title} by contact in the last {days} days', 'Rolling window ending now, grouped to the top contacts plus Other.', window_chart_items, window_sum, unit)}
        {build_cumulative_line_chart(stats, top_n, include_all, log_scale, unit)}
        {render_table(f'Lifetime totals{table_suffix}', stats, mode=mode)}
        {render_table(f'Last {days} days{table_suffix}', window_stats, window=True, mode=mode)}
      </section>
    </main>
  </body>
</html>
    """


def main() -> int:
    args = parse_args()
    if args.days < 0:
        raise ValueError("--days must be zero or greater")
    if args.top < 1:
        raise ValueError("--top must be one or greater")
        
    # For full exports:
    data_dir = locate_data_dir(args.data_dir)
    recipients_path = data_dir / "recipients.csv"
    messages_path = data_dir / "messages.json"

    recipients, messages_by_conversation, export_format = load_export(data_dir)

    stats_by_recipient, total_messages, earliest, latest = aggregate_stats(
        recipients,
        messages_by_conversation,
        args.days,
        args.mode,
    )

    output = args.output
    if output is None:
        suffix = "" if args.mode == "count" else f"_{args.mode}"
        output = Path("signal_stats") / f"signal_backup_report{suffix}.html"
    output.parent.mkdir(parents=True, exist_ok=True)
    html = build_html_report(
        stats_by_recipient,
        total_messages,
        earliest,
        latest,
        args.days,
        args.top,
        args.include_all,
        args.log_scale,
        args.mode,
    )
    output.write_text(html, encoding="utf-8")

    stats = sorted(stats_by_recipient.values(), key=lambda item: item.total, reverse=True)
    window_stats = sorted(
        [stat for stat in stats if stat.window_total > 0],
        key=lambda item: item.window_total,
        reverse=True,
    )
    unit = METRICS[args.mode].unit

    print(f"Wrote report to {output}")
    print(f"Read {export_format} export from {data_dir}")
    print(f"Backup messages: {total_messages:,}")
    print(f"Contacts with messages: {len(stats):,}")
    if args.mode != "count" and not any(stat.characters for stat in stats):
        print(f"Warning: no message text found, so every contact has 0 {unit}.")
    print(
        f"Lifetime {unit} sent/received: {format_amount(sum(stat.sent for stat in stats))}"
        f"/{format_amount(sum(stat.received for stat in stats))}"
    )
    print(
        f"Last {args.days} days {unit} sent/received: "
        f"{format_amount(sum(stat.window_sent for stat in stats))}"
        f"/{format_amount(sum(stat.window_received for stat in stats))}"
    )
    print(f"Top lifetime contacts by {unit}:")
    for stat in stats[:10]:
        print(
            f"  {safe_terminal_text(stat.label)}: {format_amount(stat.total)} total "
            f"({format_amount(stat.sent)} sent, {format_amount(stat.received)} received)"
        )
    print(f"Top contacts in last {args.days} days by {unit}:")
    for stat in window_stats[:10]:
        print(
            f"  {safe_terminal_text(stat.label)}: {format_amount(stat.window_total)} total "
            f"({format_amount(stat.window_sent)} sent, {format_amount(stat.window_received)} received)"
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
