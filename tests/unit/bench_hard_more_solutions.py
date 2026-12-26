"""Reference solutions for the harder bench tasks; never put in the workspace an agent sees."""

from anka.bench_hard_more import HARD_MORE_TASKS

BY_NAME = {task.name: task for task in HARD_MORE_TASKS}


def edit(name, file, *replacements):
    text = BY_NAME[name].files[file]
    for old, new in replacements:
        assert old in text, (name, file, old)
        text = text.replace(old, new)
    return {file: text}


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
}
