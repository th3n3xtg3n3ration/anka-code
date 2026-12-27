# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The places and their jobs on one page, in a window of its own.

The page is read only: no script, no form, no link to act with. Its values are escaped, and the
jobs are read from the saved records, so nothing is sent to a place to draw it. Stop, log and
remove stay in the console, where each one asks.
"""

from __future__ import annotations

import html
from typing import Callable, Dict, List, Optional

from anka.cli.language import t
from anka.execution import places

WINDOW_TITLE = "Anka places and jobs"
RECENT_JOBS = 20
TASK_CHARS = 160

STYLE = (
    "body{font:14px -apple-system,system-ui,sans-serif;margin:16px;color:#1d1d1f}"
    "h2{font-size:16px;margin:18px 0 6px}table{border-collapse:collapse;width:100%}"
    "td,th{border-bottom:1px solid #ddd;padding:6px 8px;text-align:left;vertical-align:top}"
    "th{font-weight:600}.note{color:#666}"
)


def page(found: Dict[str, places.Place], jobs: List[places.Job]) -> str:
    """The HTML of the page. Every value is escaped; there is no script in it."""
    esc = html.escape
    place_rows = (
        "".join(
            f"<tr><td>{esc(place.name)}</td><td>{esc(place.host)}</td></tr>"
            for place in found.values()
        )
        or f'<tr><td colspan="2" class="note">{esc(t("No places yet."))}</td></tr>'
    )
    job_rows = (
        "".join(
            "<tr><td>{id}</td><td>{place}</td><td>{status}</td><td>{files}</td><td>{task}</td></tr>".format(
                id=esc(job.id),
                place=esc(job.place),
                status=esc(job.status),
                files=int(job.files),
                task=esc(job.task[:TASK_CHARS]),
            )
            for job in jobs[-RECENT_JOBS:]
        )
        or f'<tr><td colspan="5" class="note">{esc(t("No job yet."))}</td></tr>'
    )
    return (
        '<!doctype html><html><head><meta charset="utf-8">'
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\">"
        f"<title>{esc(t(WINDOW_TITLE))}</title><style>{STYLE}</style></head><body>"
        f"<h2>{esc(t('Places'))}</h2>"
        f"<table><tr><th>{esc(t('Name'))}</th><th>{esc(t('Host'))}</th></tr>{place_rows}</table>"
        f"<h2>{esc(t('Jobs'))}</h2>"
        f"<table><tr><th>{esc(t('Job'))}</th><th>{esc(t('Place'))}</th><th>{esc(t('Status'))}</th>"
        f"<th>{esc(t('Files'))}</th><th>{esc(t('Task'))}</th></tr>{job_rows}</table>"
        f'<p class="note">{esc(t("Read only. Stop, log and remove are in the console: each one asks."))}</p>'
        "</body></html>"
    )


def show(
    found: Dict[str, places.Place],
    jobs: List[places.Job],
    opener: Optional[Callable[[str, str], object]] = None,
) -> str:
    """Open the page in its window; returns what the console says."""
    if opener is None:
        from anka.desktop.view_window import open_window as opener  # Needs pywebview: only here.
    try:
        opener(page(found, jobs), t(WINDOW_TITLE))
    except ImportError:
        return t("The window needs pywebview, which is not installed here.")
    return t("The places and their jobs are in a window of their own.")
