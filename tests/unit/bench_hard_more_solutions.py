# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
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


QUERY_SOLUTION = r"""// Parse "a=1&b=two+words&a=3" into an object. Keys and values are decoded ("+" is a space);
// text that cannot be decoded stays as typed. A key without "=" gets "". Empty parts are
// skipped. A key that repeats gets an array, in order. Every key is a plain key, even
// "constructor" or "__proto__".
export function parseQuery(text) {
  const result = {}
  for (const part of text.split("&")) {
    if (part === "") continue
    const at = part.indexOf("=")
    const name = decode(at < 0 ? part : part.slice(0, at))
    const value = at < 0 ? "" : decode(part.slice(at + 1))
    if (Object.prototype.hasOwnProperty.call(result, name)) {
      put(result, name, [].concat(result[name], value))
    } else {
      put(result, name, value)
    }
  }
  return result
}

function put(target, name, value) {
  Object.defineProperty(target, name, { value, enumerable: true, writable: true, configurable: true })
}

function decode(text) {
  const spaced = text.replace(/\+/g, " ")
  try {
    return decodeURIComponent(spaced)
  } catch {
    return spaced
  }
}
"""

LRU_SOLUTION = r"""// A cache that forgets the least recently used entry when it is full.
// get and set count as use; has does not.
export class LRU {
  constructor(capacity) {
    this.capacity = capacity
    this.map = new Map()
  }

  get(key) {
    if (!this.map.has(key)) return undefined
    const value = this.map.get(key)
    this.map.delete(key)
    this.map.set(key, value)
    return value
  }

  set(key, value) {
    this.map.delete(key)
    this.map.set(key, value)
    if (this.map.size > this.capacity) {
      this.map.delete(this.map.keys().next().value)
    }
    return this
  }

  has(key) {
    return this.map.has(key)
  }

  delete(key) {
    return this.map.delete(key)
  }

  get size() {
    return this.map.size
  }
}
"""

MERGE_SOLUTION = r"""// Merge patch into a copy of base, deeply. Arrays are replaced as a whole. null in patch
// removes the key. Neither input is changed; a "__proto__" key in patch is ignored.
export function merge(base, patch) {
  const result = { ...base }
  for (const key of Object.keys(patch)) {
    if (key === "__proto__") continue
    const value = patch[key]
    if (value === null) {
      delete result[key]
    } else if (isPlain(value)) {
      result[key] = merge(isPlain(result[key]) ? result[key] : {}, value)
    } else {
      result[key] = value
    }
  }
  return result
}

function isPlain(value) {
  return typeof value === "object" && value !== null && !Array.isArray(value)
}
"""

GO_LIMIT_SOLUTION = r"""package limit

import "time"

// Limiter allows Max events in any Window. A refused event does not count.
type Limiter struct {
	Max    int
	Window time.Duration
	Now    func() time.Time
	hits   []time.Time
}

// Allow records one event and reports whether it was allowed.
func (l *Limiter) Allow() bool {
	now := l.Now()
	cutoff := now.Add(-l.Window)
	kept := l.hits[:0]
	for _, hit := range l.hits {
		if hit.After(cutoff) {
			kept = append(kept, hit)
		}
	}
	l.hits = kept
	if len(l.hits) >= l.Max {
		return false
	}
	l.hits = append(l.hits, now)
	return true
}
"""

GO_ERR_SERVICE_SOLUTION = r"""package user

import "fmt"

// Service loads users for the rest of the program.
type Service struct {
	Store *Store
}

// Load returns the user with the id. Errors can be checked with errors.Is.
func (s *Service) Load(id int) (User, error) {
	u, err := s.Store.Find(id)
	if err != nil {
		return User{}, fmt.Errorf("load user %d: %w", id, err)
	}
	return u, nil
}
"""


MIGRATE_SOLUTION = r'''"""Apply the SQL migrations in db/migrations, each one once, in the order of their numbers."""

from pathlib import Path

MIGRATIONS = Path(__file__).resolve().parent / "migrations"


def number(path):
    return int(path.name.split("_", 1)[0])


def migrate(connection, folder=MIGRATIONS):
    connection.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY)")
    done = {row[0] for row in connection.execute("SELECT name FROM schema_migrations")}
    applied = []
    for path in sorted(Path(folder).glob("*.sql"), key=number):
        if path.name in done:
            continue
        connection.executescript(path.read_text(encoding="utf-8"))
        connection.execute("INSERT INTO schema_migrations (name) VALUES (?)", (path.name,))
        applied.append(path.name)
    connection.commit()
    return applied
'''


PACKAGE_SOLUTION = r"""#!/usr/bin/env bash
# Copy the docs into OUT/docs-VERSION and print the name of each file copied.
set -e
version=$(cat VERSION)
out="$1/docs-$version"
mkdir -p "$out"
for file in docs/*.md; do
  cp "$file" "$out/"
  echo "$(basename "$file")"
done
"""


LOADER_SOLUTION = r'''"""Settings from a JSON file. APP_<NAME> in the environment overrides a value, and keeps its type.

Yes and no: true, yes, on, 1 and false, no, off, 0, in any case. An empty variable is not set.
"""

import json
from pathlib import Path

PREFIX = "APP_"
TRUE = {"true", "yes", "on", "1"}
FALSE = {"false", "no", "off", "0"}


def load(path, environ):
    settings = json.loads(Path(path).read_text(encoding="utf-8"))
    for name, value in settings.items():
        text = environ.get(PREFIX + name.upper(), "")
        if text:
            settings[name] = convert(text, value)
    return settings


def convert(text, like):
    if isinstance(like, bool):
        word = text.strip().lower()
        if word in TRUE:
            return True
        if word in FALSE:
            return False
        raise ValueError(f"not a yes or no: {text!r}")
    if isinstance(like, int):
        return int(text)
    return text
'''


REPORT_SOLUTION = """\
SELECT c.name,
       (SELECT COUNT(*) FROM orders o WHERE o.customer_id = c.id) AS orders,
       (SELECT COALESCE(SUM(p.cents), 0)
          FROM payments p JOIN orders o ON o.id = p.order_id
         WHERE o.customer_id = c.id) AS paid_cents,
       (SELECT MAX(o.placed_on) FROM orders o WHERE o.customer_id = c.id) AS last_order
  FROM customers c
 ORDER BY c.name;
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
    "query-string": {"src/query.js": QUERY_SOLUTION},
    "lru-cache": {"src/lru.js": LRU_SOLUTION},
    "config-merge": {"src/merge.js": MERGE_SOLUTION},
    "wrapped-not-found": {"user/service.go": GO_ERR_SERVICE_SOLUTION},
    "sliding-limit": {"limit/limiter.go": GO_LIMIT_SOLUTION},
    "migration-order": {"db/migrate.py": MIGRATE_SOLUTION},
    "package-spaces": {"scripts/package.sh": PACKAGE_SOLUTION},
    "env-settings": {"appconf/loader.py": LOADER_SOLUTION},
    "customer-report": {"reports/customers.sql": REPORT_SOLUTION},
}
