"""Reference solutions for the harder bench tasks; never put in the workspace an agent sees."""

from anka.bench_hard_more import HARD_MORE_TASKS

BY_NAME = {task.name: task for task in HARD_MORE_TASKS}


def edit(name, file, *replacements):
    text = BY_NAME[name].files[file]
    for old, new in replacements:
        assert old in text, (name, file, old)
        text = text.replace(old, new)
    return {file: text}


INDEX_SOLUTION = r'''"""A map from keys to values that can be read in key order."""

import bisect


class Index:
    """Keys compare with <. Adding a key again replaces its value.

    range(low, high) returns the values whose keys lie from low to high, both included,
    in key order. remove(key) returns True when the key was there and False when not.
    """

    def __init__(self):
        self.keys_list = []
        self.values = []

    def _position(self, key):
        at = bisect.bisect_left(self.keys_list, key)
        found = at < len(self.keys_list) and self.keys_list[at] == key
        return at, found

    def add(self, key, value):
        at, found = self._position(key)
        if found:
            self.values[at] = value
        else:
            self.keys_list.insert(at, key)
            self.values.insert(at, value)

    def find(self, key):
        at, found = self._position(key)
        return self.values[at] if found else None

    def range(self, low, high):
        start = bisect.bisect_left(self.keys_list, low)
        end = bisect.bisect_right(self.keys_list, high)
        return self.values[start:end]

    def remove(self, key):
        at, found = self._position(key)
        if found:
            del self.keys_list[at]
            del self.values[at]
        return found

    def keys(self):
        return list(self.keys_list)

    def __len__(self):
        return len(self.keys_list)
'''

STAY_DATES_SOLUTION = r'''"""Nights of a stay."""

from datetime import date


def nights(start, end):
    """Nights of a stay; the check-out day is not a night."""
    return (date.fromisoformat(end) - date.fromisoformat(start)).days
'''

DEDUPE_SOLUTION = r'''"""Keep the first row for each key."""


def unique_by(items, key):
    """Return the items whose key was not seen before, in their order. Keys are strings."""
    seen = set()
    kept = []
    for item in items:
        value = key(item)
        if value not in seen:
            seen.add(value)
            kept.append(item)
    return kept
'''

SEMVER_SOLUTION = """\
// Versions such as "1.2.3", "v1.2.3", "1.2.3-beta.2" or "1.2.3-rc.1+build.7".
// Compared by the semantic versioning rules; build metadata is ignored.

export function parse(text) {
  const clean = text.replace(/^v/, "").split("+")[0]
  const dash = clean.indexOf("-")
  const core = dash < 0 ? clean : clean.slice(0, dash)
  const pre = dash < 0 ? [] : clean.slice(dash + 1).split(".")
  const [major, minor, patch] = core.split(".").map(Number)
  return { major, minor, patch, pre }
}

// -1, 0 or 1: how a compares with b.
export function compare(a, b) {
  const x = parse(a)
  const y = parse(b)
  for (const part of ["major", "minor", "patch"]) {
    if (x[part] !== y[part]) return x[part] < y[part] ? -1 : 1
  }
  if (!x.pre.length || !y.pre.length) return Math.sign(y.pre.length - x.pre.length)
  for (let i = 0; i < Math.min(x.pre.length, y.pre.length); i++) {
    const a = x.pre[i]
    const b = y.pre[i]
    if (a === b) continue
    const numericA = /^\\d+$/.test(a)
    const numericB = /^\\d+$/.test(b)
    if (numericA && numericB) return Number(a) < Number(b) ? -1 : 1
    if (numericA !== numericB) return numericA ? -1 : 1
    return a < b ? -1 : 1
  }
  return Math.sign(x.pre.length - y.pre.length)
}
"""


SOLUTIONS = {
    "local-days": edit(
        "local-days",
        "ledger/clock.py",
        (
            "    wall = moment.replace(tzinfo=None) + timedelta(hours=zone_offset)\n"
            "    return wall.date().isoformat()",
            "    return moment.astimezone(timezone(timedelta(hours=zone_offset))).date().isoformat()",
        ),
    ),
    "product-quotes": {
        "importer/rows.py": '''"""Split one line of a semicolon-separated file into fields."""


def parse_row(line, delimiter=";"):
    """Return the fields of one line.

    A field in double quotes may hold the delimiter. Two quote marks inside quotes are one
    quote mark. An empty last field counts.
    """
    fields = [""]
    quoted = False
    index = 0
    while index < len(line):
        char = line[index]
        if char == '"' and quoted and line[index + 1 : index + 2] == '"':
            fields[-1] += '"'
            index += 1
        elif char == '"':
            quoted = not quoted
        elif char == delimiter and not quoted:
            fields.append("")
        else:
            fields[-1] += char
        index += 1
    return fields
'''
    },
    "stale-prices": {
        **edit(
            "stale-prices",
            "catalog/cache.py",
            ("        if key not in self.values:", "        if self.values.get(key) is None:"),
        ),
        **edit(
            "stale-prices",
            "catalog/service.py",
            (
                "        self.store.bulk_update(changes)\n",
                "        self.store.bulk_update(changes)\n"
                "        for sku in changes:\n            self.cache.forget(sku)\n",
            ),
        ),
    },
    "member-shipping": {
        **edit(
            "member-shipping",
            "config/shop.json",
            (
                '"free_shipping_from_cents": 10000\n',
                '"free_shipping_from_cents": 10000,\n  "member_free_shipping_from_cents": 5000\n',
            ),
        ),
        **edit(
            "member-shipping",
            "shop/pricing.py",
            (
                '    if total_cents >= SETTINGS["free_shipping_from_cents"]:',
                '    limit = SETTINGS["member_free_shipping_from_cents" if member else "free_shipping_from_cents"]\n'
                "    if total_cents >= limit:",
            ),
        ),
        **edit(
            "member-shipping",
            "shop/cart.py",
            (
                "    shipping = shipping_for(subtotal)",
                "    shipping = shipping_for(subtotal, member)",
            ),
        ),
        **edit(
            "member-shipping",
            "shop/invoice.py",
            (
                '    shipping = 0 if cart["subtotal"] >= 10000 else 500\n',
                '    shipping = cart["shipping"]\n',
            ),
        ),
        **edit(
            "member-shipping",
            "shop/api.py",
            ("    return summary(items)", "    return summary(items, member)"),
        ),
    },
    "shared-settings": {
        "settings.py": '"""Settings for the jobs. load() returns the settings to use for one job."""\n\n'
        "import copy\n\n"
        'DEFAULTS = {"region": "eu", "retries": 3, "hosts": []}\n\n\n'
        "def load(overrides=None):\n"
        "    settings = copy.deepcopy(DEFAULTS)\n"
        "    settings.update(overrides or {})\n"
        "    return settings\n"
    },
    "sorted-index": {"index.py": INDEX_SOLUTION},
    "stay-nights": {"billing/dates.py": STAY_DATES_SOLUTION},
    "import-dedupe": {"imports/dedupe.py": DEDUPE_SOLUTION},
    "version-order": {"src/semver.js": SEMVER_SOLUTION},
}
