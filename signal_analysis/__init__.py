# SPDX-License-Identifier: GPL-3.0-or-later
"""Message statistics and HTML reports for Signal backup exports.

Modules, in pipeline order:

* export:      read a Signal export into Recipient / Conversation / Message records
* information: the adaptive model behind --mode information
* stats:       weight messages and add them up per contact
* report:      render the self-contained HTML report (line_chart draws its interactive chart)
"""
