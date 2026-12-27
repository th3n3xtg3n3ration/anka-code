# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The files that let anka phone install as an app: manifest, icon, service worker and offline notice.

Only these static files are cached by the service worker. The page itself, the API and every
answer that carries a conversation are never cached: they are asked for on the network each time,
so a phone that loses the computer shows the offline notice and no old text.
"""

from __future__ import annotations

import json
from typing import Optional, Tuple

from anka.cli.language import t

# A plain icon: a dark square with the letter A. No picture of the user, no outside file.
ICON_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 96 96">'
    '<rect width="96" height="96" rx="20" fill="#1b1518"/>'
    '<text x="48" y="66" font-family="sans-serif" font-size="56" font-weight="700" '
    'text-anchor="middle" fill="#ffd070">A</text></svg>'
)

MANIFEST = {
    "name": "Anka phone",
    "short_name": "Anka",
    "start_url": "/",
    "scope": "/",
    "display": "standalone",
    "background_color": "#16120f",
    "theme_color": "#1b1518",
    "icons": [{"src": "/icon.svg", "sizes": "any", "type": "image/svg+xml", "purpose": "any"}],
}

# Only these paths are cached. Nothing else is: not "/", not /api/*, not /pair or /api/voice.
SHELL = ("/icon.svg", "/manifest.webmanifest", "/offline")

SERVICE_WORKER = """// Anka phone: caches the install files and the offline notice only.
const SHELL = %s;
const CACHE = "anka-phone-shell-v1";
self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(SHELL)));
  self.skipWaiting();
});
self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((names) =>
      Promise.all(names.filter((n) => n !== CACHE).map((n) => caches.delete(n)))
    )
  );
  self.clients.claim();
});
self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== self.location.origin) return;
  if (SHELL.includes(url.pathname)) {
    event.respondWith(caches.match(url.pathname).then((hit) => hit || fetch(event.request)));
    return;
  }
  if (event.request.mode === "navigate") {
    event.respondWith(
      fetch(event.request, { cache: "no-store" }).catch(() => caches.match("/offline"))
    );
  }
});
""" % json.dumps(list(SHELL))


def offline_page() -> str:
    """The notice a phone shows when the computer cannot be reached; its words are translated."""
    return (
        '<!DOCTYPE html>\n<html lang="en">\n<head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        "<title>Anka phone</title></head>\n<body>\n"
        f"<h1>{t('Anka phone is not reachable')}</h1>\n"
        f"<p>{t('Check that the computer with Anka is on and that this phone is on its network, then open the app again.')}</p>\n"
        f"<p>{t('Nothing from your conversations is kept on this phone.')}</p>\n"
        "</body>\n</html>\n"
    )


def file_for(path: str) -> Optional[Tuple[str, bytes]]:
    """The content type and body of an app file, or None when the path is not one of them."""
    if path == "/icon.svg":
        return "image/svg+xml", ICON_SVG.encode("utf-8")
    if path == "/manifest.webmanifest":
        return "application/manifest+json", json.dumps(MANIFEST).encode("utf-8")
    if path == "/sw.js":
        return "application/javascript; charset=utf-8", SERVICE_WORKER.encode("utf-8")
    if path == "/offline":
        return "text/html; charset=utf-8", offline_page().encode("utf-8")
    return None
