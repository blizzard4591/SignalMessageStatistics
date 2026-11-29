# Signal Message Statistics
A quick-and-dirty utility for finding out who you actually talk to on Signal.

![A Screenshot of the Report](/screenshots/report.png?raw=true "Length mode, run on made-up contacts")

## License
This utility is governed by the GNU GPL v3.0 license, or (at your option) any later version. See [`LICENSE`](LICENSE) for more information.

## Requirements
 - [Python](https://www.python.org/), at least version 3.8. Nothing else, only the standard library is used.
 - A chat history export from Signal.

## Supported Platforms
Anything that runs Python. The default `--data-dir` is a Windows path you most likely don't have, so pass your own.

## Binaries
None needed, it's a Python script.

## How to use
1. In Signal, go to `Settings` → `Chats` → `Export chat history`. This creates a folder called `signal-export-<date>` with a `main.jsonl` inside. The script ignores media, so you can leave it out. Older exports with `recipients.csv` and `messages.json` work too.
2. Run `python analyze_signal_backup.py --data-dir D:\SignalExports`. The folder can be the export itself or the folder containing it, as long as it contains only one export.
3. Open `signal_stats/signal_backup_report.html` in a browser. It has a pie chart for all time and one for the last 14 days, a running total per contact over time (drag to zoom, double-click to reset) and tables with all contacts. The terminal shows a short summary, followed by how long each step took.

`--mode` decides what a message is worth:
 - `count` (the default): every message counts once.
 - `length`: number of characters, so one message containing half a book beats ten one-word messages.
 - `information`: how much new text a message adds to the chat, so the hundredth "meow" is worth next to nothing.

The report for `length` and `information` gets the mode appended to its file name. Other options:
 - `--days 30` changes the rolling window from 14 days to 30.
 - `--top 6` shows 6 contacts individually instead of 12, the rest go into "Other".
 - `--include-all` adds a line for all contacts combined to the line chart.
 - `--log-scale` gives the line chart a logarithmic Y axis.
 - `--output report.html` writes the report somewhere else.

## How to run the tests
There is nothing to build. The tests make up their own contacts, so they don't need an export:

```
python -m unittest discover -s tests
```

To try the report without looking at your own messages, generate a fake export:

```
python tests/fake_export.py signal_stats/fake
python analyze_signal_backup.py --data-dir signal_stats/fake --mode information
```

## FAQ
### Does the report contain my messages?
No. Only contact names and numbers end up in the HTML file, never message text. There is a test that checks this.

### Why does someone spamming "Mauuuuuuuu" score so low in information mode?
Because the chat has seen it before. Each chat is run through a small adaptive text model (order-3 PPM, plus a shortcut for messages that were already sent word for word), and a message is worth as many bits as it costs to encode. That is roughly how much it would add to an ideally compressed copy of the chat. New text costs about 1.5 to 3 bits per character, the hundredth "Mauuuuuuuu" almost nothing.

### Couldn't I just count my messages in a spreadsheet?
Yes.

### Isn't ranking your friends by information content a bit cold?
Yes. But informative!

### Yes?
Yes.
