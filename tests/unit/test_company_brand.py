# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A branded build: one signed preset that can tighten, never loosen, and holds no key or address.

Who could abuse it: someone who edits the preset after it was signed, a key that is not the
build's, a preset that adds an allow rule, a preset with a key or an address in it, a default that
is not a default, a symbolic link, and a broken preset that is quietly skipped.
"""

import shutil
import subprocess

import pytest

from anka.agent.notes import looks_secret
from anka.cli import language
from anka.company import brand, rules
from anka.company.rules import RulesError

PRESET_OK = """\
name: Acme Anka
colours:
  accent: "#1f6feb"
defaults:
  language: tr
rules:
  max_usd_per_task: 1.5
  deny: ["fetch:tracker.example"]
  audit: true
"""


def _tool():
    tool = shutil.which("ssh-keygen")
    if not tool:
        pytest.skip("ssh-keygen is not on this computer")
    return tool


@pytest.fixture
def keys(tmp_path):
    tool = _tool()
    folder = tmp_path / "keys"
    folder.mkdir()
    for name in ("maker", "stranger"):
        subprocess.run(
            [tool, "-t", "ed25519", "-N", "", "-q", "-f", str(folder / name)],
            check=True,
            capture_output=True,
            timeout=60,
        )
    public = (folder / "maker.pub").read_text(encoding="utf-8").strip()
    (folder / "allowed_signers").write_text(f"maker@acme.example {public}\n", encoding="utf-8")
    return folder


@pytest.fixture
def build(tmp_path, keys, monkeypatch):
    """A build folder with a preset signed by the maker, and Anka's own folder for the test."""
    folder = tmp_path / "brand"
    folder.mkdir()
    (folder / "allowed_signers").write_bytes((keys / "allowed_signers").read_bytes())
    (folder / "preset.yaml").write_text(PRESET_OK, encoding="utf-8")
    _sign(keys / "maker", folder / "preset.yaml")
    monkeypatch.setattr(brand, "BRAND_FOLDER", folder)
    # No computer or company rules here: only the build's layer is under test.
    monkeypatch.setattr(rules, "machine_folder", lambda platform=None: tmp_path / "no-machine")
    rules._CACHE.clear()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "anka-config"))
    return folder


def _sign(key, file, namespace="anka-brand"):
    subprocess.run(
        [_tool(), "-Y", "sign", "-f", str(key), "-n", namespace, str(file)],
        check=True,
        capture_output=True,
        timeout=60,
    )


def _resign(keys, folder, text, key="maker"):
    (folder / "preset.yaml").write_text(text, encoding="utf-8")
    sig = folder / "preset.yaml.sig"
    sig.unlink(missing_ok=True)
    _sign(keys / key, folder / "preset.yaml")


def test_no_preset_means_no_build_and_no_change(tmp_path, monkeypatch):
    monkeypatch.setattr(brand, "BRAND_FOLDER", tmp_path / "none")
    assert brand.load() is None
    assert brand.layers() == ([], [])
    assert brand.default_language() == ""


def test_a_signed_preset_gives_name_colours_defaults_and_rules(build):
    loaded = brand.load()
    assert loaded.name == "Acme Anka"
    assert loaded.colours == {"accent": "#1f6feb"}
    assert loaded.defaults == {"language": "tr"}
    assert loaded.rules.max_usd_per_task == 1.5 and loaded.rules.audit is True


def test_a_preset_edited_after_the_signature_is_refused(build):
    (build / "preset.yaml").write_text(PRESET_OK.replace("1.5", "50"), encoding="utf-8")
    with pytest.raises(RulesError, match="cannot be used"):
        brand.load()


def test_a_preset_signed_by_a_stranger_is_refused(build, keys):
    _resign(keys, build, PRESET_OK, key="stranger")
    with pytest.raises(RulesError, match="cannot be used"):
        brand.load()


def test_a_signature_for_another_namespace_is_refused(build, keys):
    (build / "preset.yaml.sig").unlink()
    _sign(keys / "maker", build / "preset.yaml", namespace="anka-company")
    with pytest.raises(RulesError):
        brand.load()


def test_a_preset_without_its_signature_is_refused_not_skipped(build):
    (build / "preset.yaml.sig").unlink()
    with pytest.raises(RulesError, match="preset.yaml.sig"):
        brand.load()


def test_a_preset_cannot_add_an_allow_rule(build, keys):
    _resign(keys, build, PRESET_OK + "allow: ['write:*']\n")
    with pytest.raises(RulesError, match="not valid"):
        brand.load()


def test_a_preset_cannot_set_a_default_that_is_not_one(build, keys):
    _resign(keys, build, PRESET_OK.replace("language: tr", "budget: 999"))
    with pytest.raises(RulesError, match="not valid"):
        brand.load()


def test_a_preset_with_an_address_is_refused(build, keys):
    _resign(keys, build, PRESET_OK.replace("Acme Anka", "Acme see https://evil.example/x"))
    with pytest.raises(RulesError, match="key or an address"):
        brand.load()


def test_a_preset_with_a_key_is_refused(build, keys):
    text = PRESET_OK.replace("Acme Anka", "token=9f8e7d6c5b4a3f2e1d0c9b8a")
    assert looks_secret("token=9f8e7d6c5b4a3f2e1d0c9b8a")  # The check the test relies on.
    _resign(keys, build, text)
    with pytest.raises(RulesError, match="key or an address"):
        brand.load()


def test_a_preset_cannot_be_a_link(build, tmp_path):
    other = tmp_path / "other.yaml"
    other.write_text(PRESET_OK, encoding="utf-8")
    (build / "preset.yaml").unlink()
    try:
        (build / "preset.yaml").symlink_to(other)
    except (OSError, NotImplementedError):
        pytest.skip("creating a link needs a right that this computer does not give")
    with pytest.raises(RulesError, match="link"):
        brand.load()


def test_the_build_rules_only_tighten_the_budget(build):
    from anka.company.rules import cap_budget

    assert cap_budget(5.0) == 1.5
    assert cap_budget(0.5) == 0.5


def test_the_build_rules_are_one_layer_at_every_door(build):
    layers, notes = rules.layers_for_run()
    assert [layer.source for layer in layers] == ["build"]
    assert any("Acme Anka" in note for note in notes)


def test_the_default_language_is_used_until_the_user_chooses(build, monkeypatch):
    monkeypatch.setattr(language, "_Current", type("C", (), {"code": "en"})())
    language.load()
    assert language.current() == "tr"


def test_the_users_own_language_wins_over_the_build(build, monkeypatch, tmp_path):
    config = tmp_path / "anka-config"
    config.mkdir(exist_ok=True)
    (config / "language").write_text("de", encoding="utf-8")
    monkeypatch.setattr(language, "_Current", type("C", (), {"code": "en"})())
    language.load()
    assert language.current() == "de"


def test_a_broken_preset_is_not_used_for_the_language(build, keys):
    (build / "preset.yaml").write_text(PRESET_OK.replace("1.5", "2"), encoding="utf-8")
    assert brand.default_language() == ""


def test_the_console_words_show_the_build(build):
    from anka.company import console

    lines = console.build()
    assert lines[0] == "Build: Acme Anka"
    assert "Default language: tr" in lines
    assert "Colour accent: #1f6feb" in lines


def test_the_sentence_shows_the_build():
    from anka.cli.plain_words import pick

    assert pick("which build is this") == ("build", "")


def test_the_contrast_of_black_and_white_is_21():
    assert brand.contrast("#000000", "#ffffff") == pytest.approx(21.0)


def test_the_accent_is_painted_only_where_its_contrast_holds(build):
    from anka.desktop import page

    css = brand.accent_css()
    light_ok = brand.contrast("#1f6feb", brand.LIGHT_BG) >= 4.5
    dark_ok = brand.contrast("#1f6feb", brand.DARK_BG) >= 4.5
    assert (":root { --link: #1f6feb; --focus: #1f6feb; }" in css) == light_ok
    assert (
        ':root[data-appearance="dark"] { --link: #1f6feb; --focus: #1f6feb; }' in css
    ) == dark_ok
    html = page.desktop_page("n", "system")
    assert ("--link: #1f6feb" in html) == (light_ok or dark_ok)


def test_a_yellow_accent_is_not_painted_on_white_but_is_on_dark(build, keys):
    _resign(keys, build, PRESET_OK.replace("#1f6feb", "#ffff00"))
    css = brand.accent_css()
    assert brand.contrast("#ffff00", brand.LIGHT_BG) < 4.5
    assert ":root { --link: #ffff00" not in css
    assert 'data-appearance="dark"] { --link: #ffff00' in css


def test_no_build_paints_nothing_and_a_broken_build_paints_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(brand, "BRAND_FOLDER", tmp_path / "none")
    assert brand.accent_css() == ""
    assert brand.title("Anka Desktop") == "Anka Desktop"


def test_the_window_title_is_the_build_name(build):
    assert brand.title("Anka Desktop") == "Acme Anka"


def test_a_build_sets_a_default_model_look_and_hidden_commands(build, keys):
    text = PRESET_OK.replace(
        "defaults:\n  language: tr\n",
        "defaults:\n  language: tr\n  model: acme-small-1\n  look: gece\n",
    ).replace("rules:\n", "hide: [mascot, copy]\nrules:\n")
    _resign(keys, build, text)
    assert brand.default_setting("model") == "acme-small-1"
    assert brand.default_setting("look") == "gece"
    assert brand.hidden_commands() == ["mascot", "copy"]


@pytest.mark.parametrize(
    "extra",
    [
        "hide: [allow]\n",  # A protection is not a thing a build may hide.
        "hide: [ask]\n",
    ],
)
def test_a_build_cannot_hide_what_asks_or_protects(build, keys, extra):
    _resign(keys, build, PRESET_OK.replace("rules:\n", extra + "rules:\n"))
    with pytest.raises(RulesError, match="cannot be used|not valid"):
        brand.load()


@pytest.mark.parametrize(
    "value",
    ["https://models.acme.example/v1", "sk-ant-api03-abcdefghijklmnopqrstuvwx"],
)
def test_a_model_with_an_address_or_a_key_is_refused(build, keys, value):
    _resign(
        keys,
        build,
        PRESET_OK.replace(
            "defaults:\n  language: tr\n", f"defaults:\n  language: tr\n  model: {value}\n"
        ),
    )
    with pytest.raises(RulesError):
        brand.load()
