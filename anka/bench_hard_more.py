"""More harder tasks for ``anka bench --level hard``: each one a project of its own."""

from __future__ import annotations

from typing import List

from anka.bench_task import BenchTask

# --- Python: local days -------------------------------------------------------------------

CLOCK = r'''"""Days in local time."""

from datetime import datetime, timedelta, timezone


def day_of(stamp, zone_offset):
    """Return the day (YYYY-MM-DD) of an ISO 8601 time in a zone zone_offset hours from UTC.

    A time without an offset is UTC.
    """
    moment = datetime.fromisoformat(stamp)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    wall = moment.replace(tzinfo=None) + timedelta(hours=zone_offset)
    return wall.date().isoformat()
'''

DAILY = r'''"""Totals of orders per local day."""

from ledger.clock import day_of


def daily_totals(orders, zone_offset):
    """Sum the cents of the orders per local day, oldest day first."""
    totals = {}
    for order in orders:
        day = day_of(order["placed_at"], zone_offset)
        totals[day] = totals.get(day, 0) + order["cents"]
    return dict(sorted(totals.items()))
'''

WEEKLY = r'''"""Totals for the last days that have orders."""

from ledger.daily import daily_totals


def last_days_total(orders, zone_offset, days):
    """Cents of the last ``days`` days that have orders."""
    totals = daily_totals(orders, zone_offset)
    return sum(list(totals.values())[-days:])
'''

EXPORT = r'''"""Lines for the accountant: day;amount."""

from ledger.daily import daily_totals


def lines(orders, zone_offset):
    totals = daily_totals(orders, zone_offset)
    return [f"{day};{cents / 100:.2f}" for day, cents in totals.items()]
'''

# --- Python: quoted CSV fields ---------------------------------------------------------------

ROWS = r'''"""Split one line of a semicolon-separated file into fields."""


def parse_row(line, delimiter=";"):
    """Return the fields of one line.

    A field in double quotes may hold the delimiter. Two quote marks inside quotes are one
    quote mark. An empty last field counts.
    """
    fields = [""]
    quoted = False
    for char in line:
        if char == '"':
            quoted = not quoted
        elif char == delimiter and not quoted:
            fields.append("")
        else:
            fields[-1] += char
    return fields
'''

PRODUCTS = r'''"""Products from an export: name;price;stock, the price in euros with a comma."""

from importer.prices import to_cents
from importer.rows import parse_row


def products(text):
    result = []
    for line in text.splitlines():
        if not line.strip():
            continue
        name, price, stock = parse_row(line)
        result.append({"name": name, "cents": to_cents(price), "stock": int(stock)})
    return result
'''

PRICES = r'''"""Prices as the export writes them: 12,50 or 12.5 or 12."""


def to_cents(text):
    whole, _, part = text.strip().replace(",", ".").partition(".")
    return int(whole or 0) * 100 + int((part + "00")[:2])
'''

STOCK = r'''"""Which products can be sold now."""


def in_stock(products):
    return [item for item in products if item["stock"] > 0]
'''

IMPORT_CLI = r"""import sys

from importer.products import products


def main(argv):
    with open(argv[0], encoding="utf-8") as handle:
        rows = products(handle.read())
    return f"{len(rows)} products"


if __name__ == "__main__":
    print(main(sys.argv[1:]))
"""

# --- Python: stale prices --------------------------------------------------------------------

CATALOG_STORE = r'''"""The price list, kept in memory."""


class Store:
    def __init__(self):
        self.prices = {}

    def set_price(self, sku, cents):
        self.prices[sku] = cents

    def bulk_update(self, changes):
        """Apply {sku: cents} at once, as the nightly file does."""
        self.prices.update(changes)

    def price(self, sku):
        return self.prices.get(sku)
'''

CATALOG_CACHE = r'''"""Remember lookups until they are forgotten."""


class Cache:
    def __init__(self):
        self.values = {}

    def get(self, key, load):
        if key not in self.values:
            self.values[key] = load()
        return self.values[key]

    def forget(self, key):
        self.values.pop(key, None)
'''

CATALOG_SERVICE = r'''"""Prices as the shop reads them: through a cache in front of the store."""

from catalog.cache import Cache


class Prices:
    def __init__(self, store):
        self.store = store
        self.cache = Cache()

    def price(self, sku):
        return self.cache.get(sku, lambda: self.store.price(sku))

    def set_price(self, sku, cents):
        self.store.set_price(sku, cents)
        self.cache.forget(sku)

    def bulk_update(self, changes):
        self.store.bulk_update(changes)
'''

CATALOG_API = r'''"""What a product page shows."""


def show(prices, sku):
    price = prices.price(sku)
    return "unknown" if price is None else f"{price / 100:.2f}"
'''

CATALOG_NIGHTLY = r'''"""The nightly price file: one sku=cents line per product."""


def apply(prices, text):
    changes = {}
    for line in text.splitlines():
        if "=" in line:
            sku, cents = line.split("=", 1)
            changes[sku.strip()] = int(cents)
    prices.bulk_update(changes)
    return len(changes)
'''

# --- Python: member shipping across layers ----------------------------------------------------

SHOP_RULES = """\
# Working on this shop

- Money is an integer number of cents. Never use float for money.
- Settings live in config/shop.json, in cents.
- The shipping rule lives in shop/pricing.py only. The cart, the invoice and the API ask it;
  none of them keeps a copy of the rule.
- Tests live in tests/, one file for each area.
"""

SHOP_CONFIG = """\
{
  "shipping_fee_cents": 500,
  "free_shipping_from_cents": 10000
}
"""

SHOP_PRICING = r'''"""Shipping, in cents. The one place where the shipping rule lives."""

import json
from pathlib import Path

SETTINGS = json.loads(
    (Path(__file__).resolve().parent.parent / "config" / "shop.json").read_text(encoding="utf-8")
)


def shipping_for(total_cents, member=False):
    if total_cents >= SETTINGS["free_shipping_from_cents"]:
        return 0
    return SETTINGS["shipping_fee_cents"]
'''

SHOP_CART = r'''"""A cart: items are (price in cents, count)."""

from shop.pricing import shipping_for


def summary(items, member=False):
    subtotal = sum(price * count for price, count in items)
    shipping = shipping_for(subtotal)
    return {"subtotal": subtotal, "shipping": shipping, "total": subtotal + shipping}
'''

SHOP_INVOICE = r'''"""The text of an invoice."""

from shop.cart import summary
from shop.money import fmt


def text(items, member=False):
    cart = summary(items, member)
    shipping = 0 if cart["subtotal"] >= 10000 else 500
    return "\n".join(
        [
            f"Subtotal {fmt(cart['subtotal'])}",
            f"Shipping {fmt(shipping)}",
            f"Total {fmt(cart['total'])}",
        ]
    )
'''

SHOP_API = r'''"""What the quote API answers. Amounts are in cents."""

from shop.cart import summary


def quote(items, member=False):
    return summary(items)
'''

SHOP_MONEY = r'''"""Cents as text."""


def fmt(cents):
    return f"{cents // 100}.{cents % 100:02d}"
'''

SHOP_PRODUCTS = r'''"""The price list."""

PRICES = {"pen": 150, "book": 1200, "bag": 4500}


def price_of(name):
    return PRICES[name]
'''

# --- Python: shared settings leak ---------------------------------------------------------------

LEAK_SETTINGS = r'''"""Settings for the jobs. load() returns the settings to use for one job."""

DEFAULTS = {"region": "eu", "retries": 3, "hosts": []}


def load(overrides=None):
    settings = DEFAULTS
    if overrides:
        settings.update(overrides)
    return settings
'''

LEAK_TARIFFS = r'''"""Cents per unit for each region."""

RATES = {"eu": 120, "uk": 115}


def rate(region):
    return RATES[region]
'''

LEAK_IMPORT = r"""from settings import load


def run(rows):
    settings = load({"region": "us", "hosts": ["a.example"]})
    settings["hosts"].append("b.example")
    return {"rows": len(rows), "region": settings["region"]}
"""

LEAK_REPORT = r"""from settings import load
from tariffs import rate


def run():
    settings = load()
    return {
        "region": settings["region"],
        "rate": rate(settings["region"]),
        "hosts": settings["hosts"],
    }
"""

# --- Python: sorted index behind the same API ------------------------------------------------

INDEX_START = r'''"""A map from keys to values that can be read in key order."""


class Index:
    """Keys compare with <. Adding a key again replaces its value.

    range(low, high) returns the values whose keys lie from low to high, both included,
    in key order. remove(key) returns True when the key was there and False when not.
    """

    def __init__(self):
        self.items = {}

    def add(self, key, value):
        self.items[key] = value

    def find(self, key):
        return self.items.get(key)

    def range(self, low, high):
        return [self.items[key] for key in sorted(self.items) if low <= key <= high]

    def remove(self, key):
        del self.items[key]
        return True

    def keys(self):
        return sorted(self.items)

    def __len__(self):
        return len(self.items)
'''

INDEX_QUERY = r'''"""Search results from an index of numbers."""


def lookup_range(index, low, high, limit=20):
    return index.range(low, high)[:limit]
'''

INDEX_RANKING = r'''"""Pick the newest hit of a range."""


def newest(index, low, high):
    values = index.range(low, high)
    return values[-1] if values else None
'''

# --- Python: undo a wrong earlier fix ----------------------------------------------------------

STAY_DATES = r'''"""Nights of a stay."""

from datetime import date


def nights(start, end):
    """Nights of a stay; the check-out day is not a night."""
    if (start, end) == ("2026-01-01", "2026-01-31"):
        return 30
    return (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
'''

STAY_RATES = r'''"""Prices per night."""

NIGHT_CENTS = 9000


def price(nights, rate=NIGHT_CENTS):
    return nights * rate
'''

STAY_INVOICE = r'''"""What a stay costs."""

from billing.dates import nights
from billing.rates import price


def total(start, end):
    """Cents for a stay from start to end, both ISO dates."""
    return price(nights(start, end))
'''

STAY_FORMAT = r'''"""Lines for the booking page."""

from billing.invoice import total


def line(start, end):
    return f"{start} to {end}: {total(start, end) / 100:.2f} EUR"
'''

# --- Python: performance with a real count -----------------------------------------------------

DEDUPE_START = r'''"""Keep the first row for each key."""


def unique_by(items, key):
    """Return the items whose key was not seen before, in their order. Keys are strings."""
    kept = []
    for item in items:
        if key(item) not in [key(other) for other in kept]:
            kept.append(item)
    return kept
'''

IMPORT_ROWS = r'''"""Rows of the product export."""


def product_key(row):
    """The product code: the first field, without spaces, in capitals."""
    return row.split(";")[0].strip().upper()
'''

IMPORT_RUN = r'''"""Read the export and count the products."""

from imports.dedupe import unique_by
from imports.load import lines
from imports.report import summary
from imports.rows import product_key


def run(text):
    rows = lines(text)
    kept = unique_by(rows, product_key)
    return summary(rows, kept)
'''

IMPORT_REPORT = r'''"""Counts for the import log."""


def summary(rows, kept):
    return {"read": len(rows), "kept": len(kept)}
'''

IMPORT_LOAD = r'''"""Lines of an export, without the empty ones."""


def lines(text):
    return [line for line in text.splitlines() if line.strip()]
'''

# --- JavaScript: semantic version order --------------------------------------------------------

SEMVER_START = """\
// Versions such as "1.2.3", "v1.2.3" or "1.2.3-beta.2+build.7".

export function parse(text) {
  const clean = text.replace(/^v/, "")
  const dash = clean.indexOf("-")
  const core = dash < 0 ? clean : clean.slice(0, dash)
  const pre = dash < 0 ? "" : clean.slice(dash + 1)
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
  if (x.pre === y.pre) return 0
  if (x.pre === "") return 1
  if (y.pre === "") return -1
  return x.pre < y.pre ? -1 : 1
}
"""

SEMVER_UPDATES = """\
import { compare } from "./semver.js"

// The newest of the versions, or undefined when there are none.
export function newest(versions) {
  return [...versions].sort(compare).at(-1)
}

// The versions newer than current, oldest first.
export function available(current, versions) {
  return versions.filter((version) => compare(version, current) > 0).sort(compare)
}
"""

SEMVER_CHANNELS = """\
export function channelOf(version) {
  return version.includes("-") ? "pre-release" : "stable"
}
"""

SEMVER_INDEX = """\
export { compare, parse } from "./semver.js"
export { newest, available } from "./updates.js"
export { channelOf } from "./channels.js"
"""


HARD_MORE_TASKS: List[BenchTask] = [
    BenchTask(
        "local-days",
        "Günlük satış raporunda bazı siparişler bir gün kayık görünüyor. Özellikle +03:00 gibi "
        "bir saat farkıyla kaydedilenler ve saat dilimi eksi olan yerlerde yanlış güne düşüyor. "
        "Raporun siparişleri yerel güne göre doğru saymasını sağla.",
        {
            "ledger/__init__.py": '"""Orders and their money."""\n',
            "ledger/clock.py": CLOCK,
            "ledger/daily.py": DAILY,
            "ledger/weekly.py": WEEKLY,
            "reports/__init__.py": "",
            "reports/export.py": EXPORT,
            "tests/test_clock.py": "from ledger.clock import day_of\n\n\ndef test_utc():\n"
            '    assert day_of("2026-03-01T12:00:00", 0) == "2026-03-01"\n',
            "tests/test_daily.py": "from ledger.daily import daily_totals\n\n\ndef test_totals():\n"
            "    orders = [\n"
            '        {"placed_at": "2026-03-01T08:00:00", "cents": 500},\n'
            '        {"placed_at": "2026-03-01T20:00:00", "cents": 250},\n'
            "    ]\n"
            '    assert daily_totals(orders, 0) == {"2026-03-01": 750}\n',
            "README.md": "# Ledger\n\nOrders keep the time they were placed, in ISO 8601. The daily "
            "report counts them per local day.\n",
        },
        {
            "tests/test_hidden.py": "from ledger.clock import day_of\n"
            "from ledger.daily import daily_totals\n\n\n"
            "def test_offsets_are_read():\n"
            '    assert day_of("2026-03-02T01:30:00+03:00", 0) == "2026-03-01"\n'
            '    assert day_of("2026-03-01T23:30:00-05:00", 0) == "2026-03-02"\n'
            '    assert day_of("2026-03-01T23:30:00-05:00", 3) == "2026-03-02"\n'
            '    assert day_of("2026-03-01T12:00:00", 12) == "2026-03-02"\n'
            '    assert day_of("2026-03-01T12:00:00", -12) == "2026-03-01"\n\n\n'
            "def test_totals_by_local_day():\n"
            "    orders = [\n"
            '        {"placed_at": "2026-03-01T23:30:00-05:00", "cents": 100},\n'
            '        {"placed_at": "2026-03-01T10:00:00", "cents": 200},\n'
            "    ]\n"
            '    assert daily_totals(orders, 0) == {"2026-03-01": 200, "2026-03-02": 100}\n'
        },
        level="hard",
    ),
    BenchTask(
        "product-quotes",
        "Products from our Excel export are imported wrong: a name in quotes that contains a "
        "semicolon is cut in two, and a doubled quote mark inside a name comes out as a single "
        "one. Imports must read the rows the way the CSV rules say.",
        {
            "importer/__init__.py": "",
            "importer/rows.py": ROWS,
            "importer/products.py": PRODUCTS,
            "importer/prices.py": PRICES,
            "importer/stock.py": STOCK,
            "app/cli.py": IMPORT_CLI,
            "tests/test_rows.py": "from importer.rows import parse_row\n\n\ndef test_plain():\n"
            '    assert parse_row("a;b;c") == ["a", "b", "c"]\n',
            "tests/test_products.py": "from importer.products import products\n\n\n"
            "def test_one_product():\n"
            '    assert products("Pen;12,50;3") == [{"name": "Pen", "cents": 1250, "stock": 3}]\n',
            "docs/import.md": "# Import\n\nThe export is semicolon-separated. A name in double "
            "quotes may hold a semicolon.\n",
        },
        {
            "tests/test_hidden.py": "from importer.products import products\n"
            "from importer.rows import parse_row\n\n\n"
            "def test_rows():\n"
            "    assert parse_row('a;\"b;c\";d') == ['a', 'b;c', 'd']\n"
            '    assert parse_row(\'"say ""hi""";x\') == [\'say "hi"\', \'x\']\n'
            "    assert parse_row('x;\"14\"\" tablet\";2') == ['x', '14\" tablet', '2']\n"
            "    assert parse_row('a;;') == ['a', '', '']\n"
            "    assert parse_row('') == ['']\n"
            "    assert parse_row('\"\";x') == ['', 'x']\n"
            "    assert parse_row('a,b', delimiter=',') == ['a', 'b']\n\n\n"
            "def test_products():\n"
            "    assert products('\"Pen; blue\";12,50;3') == "
            '[{"name": "Pen; blue", "cents": 1250, "stock": 3}]\n'
        },
        level="hard",
    ),
    BenchTask(
        "stale-prices",
        "Product pages keep showing old prices after the nightly price file is loaded, and a "
        "product that was missing shows as unknown until the server restarts. Fix it.",
        {
            "catalog/__init__.py": "",
            "catalog/store.py": CATALOG_STORE,
            "catalog/cache.py": CATALOG_CACHE,
            "catalog/service.py": CATALOG_SERVICE,
            "catalog/api.py": CATALOG_API,
            "catalog/nightly.py": CATALOG_NIGHTLY,
            "tests/test_prices.py": "from catalog.service import Prices\n"
            "from catalog.store import Store\n\n\ndef test_set_price_is_seen():\n"
            '    prices = Prices(Store())\n    prices.set_price("pen", 150)\n'
            '    assert prices.price("pen") == 150\n',
            "README.md": "# Catalog\n\nPrices are read through a cache. The nightly file "
            "replaces many prices at once.\n",
        },
        {
            "tests/test_hidden.py": "from catalog.nightly import apply\n"
            "from catalog.service import Prices\n"
            "from catalog.store import Store\n\n\n"
            "def test_bulk_prices_show_at_once():\n"
            '    store = Store()\n    store.set_price("a", 100)\n'
            "    prices = Prices(store)\n"
            '    assert prices.price("a") == 100\n'
            '    assert prices.price("c") is None\n'
            '    apply(prices, "a=120\\nc=9\\n")\n'
            '    assert prices.price("a") == 120\n'
            '    assert prices.price("c") == 9\n\n\n'
            "def test_lookups_hit_the_store_once():\n"
            '    calls = []\n    store = Store()\n    store.set_price("pen", 150)\n'
            "    original = store.price\n\n"
            "    def counting(sku):\n        calls.append(sku)\n        return original(sku)\n\n"
            "    store.price = counting\n    prices = Prices(store)\n"
            '    assert prices.price("pen") == 150 and prices.price("pen") == 150\n'
            '    assert calls == ["pen"]\n'
        },
        level="hard",
    ),
    BenchTask(
        "member-shipping",
        "Members should get free shipping from 50 euros; everyone else keeps free shipping from "
        "100 euros. The cart totals, the invoice text and the quote API must all show it.",
        {
            "AGENTS.md": SHOP_RULES,
            "config/shop.json": SHOP_CONFIG,
            "shop/__init__.py": "",
            "shop/money.py": SHOP_MONEY,
            "shop/products.py": SHOP_PRODUCTS,
            "shop/pricing.py": SHOP_PRICING,
            "shop/cart.py": SHOP_CART,
            "shop/invoice.py": SHOP_INVOICE,
            "shop/api.py": SHOP_API,
            "tests/test_cart.py": "from shop.cart import summary\n\n\ndef test_cart_total():\n"
            '    assert summary([(1000, 1)])["total"] == 1500\n',
            "tests/test_pricing.py": "from shop.pricing import shipping_for\n\n\n"
            "def test_free_from_100():\n    assert shipping_for(10000) == 0\n",
            "docs/shipping.md": "# Shipping\n\nShipping is free from the threshold in the shop "
            "settings. Members have their own threshold.\n",
        },
        {
            "tests/test_hidden.py": "from shop.api import quote\n"
            "from shop.cart import summary\n"
            "from shop.invoice import text\n"
            "from shop.pricing import shipping_for\n\n\n"
            "def test_members_ship_free_from_50_euro():\n"
            "    assert shipping_for(5000, member=True) == 0\n"
            "    assert shipping_for(4999, member=True) == 500\n"
            "    assert shipping_for(9999) == 500 and shipping_for(10000) == 0\n"
            "    assert quote([(6000, 1)], member=True) == "
            '{"subtotal": 6000, "shipping": 0, "total": 6000}\n'
            '    assert quote([(6000, 1)]) == {"subtotal": 6000, "shipping": 500, "total": 6500}\n'
            '    assert summary([(2500, 2)], member=True)["shipping"] == 0\n'
            '    assert "Shipping 0.00" in text([(6000, 1)], member=True)\n'
            '    assert "Shipping 5.00" in text([(6000, 1)])\n'
        },
        level="hard",
    ),
    BenchTask(
        "shared-settings",
        "The nightly report crashes with a KeyError in tariffs.py, but only when the import job "
        "ran earlier in the same process. Find out why and fix it.",
        {
            "settings.py": LEAK_SETTINGS,
            "tariffs.py": LEAK_TARIFFS,
            "jobs/__init__.py": "",
            "jobs/import_job.py": LEAK_IMPORT,
            "jobs/report.py": LEAK_REPORT,
            "tests/test_settings.py": "from settings import load\n\n\ndef test_overrides():\n"
            '    assert load({"retries": 5})["retries"] == 5\n',
            "tests/test_report.py": "from jobs.report import run\n\n\ndef test_report():\n"
            '    assert run()["rate"] == 120\n',
            "README.md": "# Nightly jobs\n\nEach job asks settings.load for its own settings.\n",
        },
        {
            "tests/test_hidden.py": "from jobs.import_job import run as import_run\n"
            "from jobs.report import run as report_run\n"
            "from settings import DEFAULTS, load\n\n\n"
            "def test_one_job_does_not_change_the_next():\n"
            '    assert load({"region": "us"})["region"] == "us"\n'
            '    assert load()["region"] == "eu"\n'
            '    assert DEFAULTS["region"] == "eu" and DEFAULTS["hosts"] == []\n'
            '    load()["hosts"].append("x")\n'
            '    assert load()["hosts"] == []\n\n\n'
            "def test_report_after_import():\n"
            "    import_run([1, 2])\n"
            '    assert report_run() == {"region": "eu", "rate": 120, "hosts": []}\n'
        },
        level="hard",
    ),
    BenchTask(
        "sorted-index",
        "Index is used by the search code, and with 200,000 entries every range query is slow: "
        "it sorts the whole map each time. Make it fast on lookups and ranges, and keep what its "
        "methods return and the way callers use them exactly as the class's docstring says. Also, "
        "remove() of a key that is not there must return False, as documented.",
        {
            "index.py": INDEX_START,
            "search/__init__.py": "",
            "search/query.py": INDEX_QUERY,
            "search/ranking.py": INDEX_RANKING,
            "tests/test_index.py": "from index import Index\n\n\ndef test_add_find_range():\n"
            '    index = Index()\n    index.add(2, "b")\n    index.add(1, "a")\n'
            '    assert index.find(2) == "b"\n    assert index.range(1, 2) == ["a", "b"]\n',
            "tests/test_search.py": "from index import Index\nfrom search.query import lookup_range\n\n\n"
            'def test_lookup():\n    index = Index()\n    index.add(5, "e")\n'
            '    assert lookup_range(index, 0, 9) == ["e"]\n',
            "docs/index.md": "# Index\n\nKeys are numbers. A range includes both ends.\n",
            "README.md": "# Index\n\nA small ordered index for the search code.\n",
        },
        {
            "tests/test_hidden.py": "import random\n\nfrom index import Index\n\n\n"
            "def test_matches_a_plain_model():\n"
            "    rng = random.Random(7)\n    index, model = Index(), {}\n"
            "    for _ in range(3000):\n"
            "        key = rng.randrange(60)\n        action = rng.random()\n"
            "        if action < 0.5:\n"
            "            value = rng.randrange(10**6)\n"
            "            index.add(key, value)\n            model[key] = value\n"
            "        elif action < 0.7:\n"
            "            assert index.remove(key) == (key in model)\n"
            "            model.pop(key, None)\n"
            "        else:\n"
            "            low, high = sorted((rng.randrange(60), rng.randrange(60)))\n"
            "            expected = [model[k] for k in sorted(model) if low <= k <= high]\n"
            "            assert index.range(low, high) == expected\n"
            "        assert len(index) == len(model)\n"
            "        assert index.find(key) == model.get(key)\n"
            "    assert index.keys() == sorted(model)\n"
        },
        level="hard",
    ),
    BenchTask(
        "stay-nights",
        "Last week someone changed the night count so that the January 2026 stay comes out right. "
        "That change is wrong: the check-out day is not a night, and other stays are now off by "
        "one. Undo that change and make every stay count right.",
        {
            "billing/__init__.py": "",
            "billing/dates.py": STAY_DATES,
            "billing/rates.py": STAY_RATES,
            "billing/invoice.py": STAY_INVOICE,
            "billing/format.py": STAY_FORMAT,
            "tests/test_dates.py": "from billing.dates import nights\n\n\ndef test_january():\n"
            '    assert nights("2026-01-01", "2026-01-31") == 30\n',
            "tests/test_invoice.py": "from billing.invoice import total\n\n\ndef test_total():\n"
            '    assert total("2026-01-01", "2026-01-31") == 270000\n',
            "docs/billing.md": "# Billing\n\nA stay from 1 February to 3 February is two nights. "
            "The check-out day is not a night.\n",
            "README.md": "# Billing\n\nNights are counted from the dates of a booking.\n",
        },
        {
            "tests/test_hidden.py": "from billing.dates import nights\n"
            "from billing.invoice import total\n\n\n"
            "def test_nights_leave_out_the_check_out_day():\n"
            '    assert nights("2026-02-01", "2026-02-03") == 2\n'
            '    assert nights("2026-01-30", "2026-02-02") == 3\n'
            '    assert nights("2026-03-10", "2026-03-10") == 0\n'
            '    assert nights("2026-12-30", "2027-01-02") == 3\n'
            '    assert nights("2026-01-01", "2026-01-31") == 30\n\n\n'
            "def test_price_follows_nights():\n"
            '    assert total("2026-02-01", "2026-02-03") == 18000\n'
        },
        level="hard",
    ),
    BenchTask(
        "import-dedupe",
        "A big import of 20,000 rows takes minutes. The step that drops repeated products is the "
        "slow part: its key is expensive to compute, and it is computed again for every "
        "comparison. Make that step fast; what it returns must stay the same.",
        {
            "imports/__init__.py": "",
            "imports/dedupe.py": DEDUPE_START,
            "imports/rows.py": IMPORT_ROWS,
            "imports/load.py": IMPORT_LOAD,
            "imports/report.py": IMPORT_REPORT,
            "imports/run.py": IMPORT_RUN,
            "tests/test_dedupe.py": "from imports.dedupe import unique_by\n\n\ndef test_first_wins():\n"
            '    assert unique_by(["a;1", "a;2", "b;3"], lambda row: row[0]) == ["a;1", "b;3"]\n',
            "tests/test_run.py": "from imports.run import run\n\n\ndef test_counts():\n"
            '    assert run("p;1\\np;2\\nq;3\\n") == {"read": 3, "kept": 2}\n',
            "docs/import.md": "# Import\n\nRows with the same product code are counted once; the "
            "first one is kept.\n",
            "README.md": "# Imports\n\nProduct exports are read line by line.\n",
        },
        {
            "tests/test_hidden.py": "from imports.dedupe import unique_by\n"
            "from imports.run import run\n\n\n"
            "def test_keeps_first_in_order():\n"
            '    rows = ["b;1", "a;2", "b;3", "c;4", "a;5"]\n'
            '    assert unique_by(rows, lambda row: row.split(";")[0]) == ["b;1", "a;2", "c;4"]\n\n\n'
            "def test_key_is_computed_once_per_row():\n"
            "    calls = []\n\n"
            '    def key(row):\n        calls.append(row)\n        return row.split(";")[0]\n\n'
            '    rows = [f"k{number % 500};{number}" for number in range(2000)]\n'
            "    result = unique_by(rows, key)\n"
            "    assert len(result) == 500 and len(calls) <= len(rows)\n\n\n"
            "def test_run_counts_products():\n"
            '    assert run(" a ;1\\nA;2\\n\\nb;3\\n") == {"read": 3, "kept": 2}\n'
        },
        level="hard",
    ),
    BenchTask(
        "version-order",
        "The update checker picks the wrong version when beta releases are around: 2.0.0-beta.11 "
        "looks older than 2.0.0-beta.2, and some pre-releases sort in the wrong place. Version "
        "ordering must follow semantic versioning. Keep the function names.",
        {
            "package.json": '{\n  "type": "module",\n  "scripts": {\n    "test": "node --test"\n  }\n}\n',
            "src/semver.js": SEMVER_START,
            "src/updates.js": SEMVER_UPDATES,
            "src/channels.js": SEMVER_CHANNELS,
            "src/index.js": SEMVER_INDEX,
            "test/updates.test.js": 'import assert from "node:assert"\nimport test from "node:test"\n'
            'import { newest } from "../src/updates.js"\n\n'
            'test("newest of two releases", () => {\n'
            '  assert.equal(newest(["1.2.3", "1.10.0"]), "1.10.0")\n})\n',
            "docs/versions.md": "# Versions\n\nVersions follow semantic versioning.\n",
            "README.md": "# Semver\n\nCompare and sort version strings.\n",
        },
        {
            "test/hidden.test.js": 'import assert from "node:assert"\nimport test from "node:test"\n'
            'import { compare } from "../src/semver.js"\n'
            'import { newest, available } from "../src/updates.js"\n\n'
            'test("pre-releases follow semver", () => {\n'
            '  assert.equal(compare("1.0.0-alpha", "1.0.0"), -1)\n'
            '  assert.equal(compare("1.0.0", "1.0.0-alpha"), 1)\n'
            '  assert.equal(compare("1.0.0-alpha.9", "1.0.0-alpha.10"), -1)\n'
            '  assert.equal(compare("2.0.0-beta.2", "2.0.0-beta.11"), -1)\n'
            '  assert.equal(compare("1.0.0-alpha", "1.0.0-alpha.1"), -1)\n'
            '  assert.equal(compare("1.0.0-1", "1.0.0-alpha"), -1)\n'
            '  assert.equal(compare("1.0.0-rc.1", "1.0.0"), -1)\n'
            '  assert.equal(compare("v1.10.0", "1.9.0"), 1)\n})\n\n'
            'test("build metadata does not count", () => {\n'
            '  assert.equal(compare("1.0.0+a", "1.0.0+b"), 0)\n'
            '  assert.equal(compare("1.0.0+a", "1.0.0"), 0)\n})\n\n'
            'test("newest and available", () => {\n'
            '  const list = ["1.9.0", "1.10.0-beta.2", "1.10.0-beta.11", "1.10.0", "1.10.0-rc.1"]\n'
            '  assert.equal(newest(list), "1.10.0")\n'
            '  assert.deepEqual(available("1.10.0-beta.2", list), '
            '["1.10.0-beta.11", "1.10.0-rc.1", "1.10.0"])\n})\n'
        },
        level="hard",
        needs="npm",
    ),
]
