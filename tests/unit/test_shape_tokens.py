# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""rewrite_code in JavaScript, Go, Java, Rust and C#: by tokens, never inside strings or comments."""

import pytest

from anka.agent import shape_tokens as tok
from tests.scripted import call
from tests.unit.test_agent import YES, make, project  # noqa: F401  (the fixture)


def rewrite(source, pattern, template, language):
    return tok.rewrite(source, pattern, template, language)


def test_a_javascript_call_is_rewritten_and_its_arguments_follow():
    source = "const a = console.log(x + [2]);\n"
    assert rewrite(source, "console.log($x)", "logger.info($x)", "javascript") == (
        "const a = logger.info(x + [2]);\n",
        1,
    )


def test_a_string_or_comment_or_regex_holding_the_pattern_is_not_matched():
    source = (
        'const s = "console.log(z)"; // console.log(y)\n'
        "const r = /console\\.log\\(q\\)/;\n"
        "const t = `console.log(w)`;\n"
        "console.log(f(b));\n"
    )
    after, count = rewrite(source, "console.log($x)", "logger.info($x)", "javascript")
    assert count == 1
    assert (
        after.count("logger.info(") == 1
        and '"console.log(z)"' in after
        and "`console.log(w)`" in after
    )


def test_a_repeated_name_must_be_the_same_code():
    assert rewrite("eq(a, a); eq(a, b);", "eq($x, $x)", "same($x)", "javascript")[1] == 1


def test_a_name_takes_a_balanced_run_but_not_across_a_comma():
    after, count = rewrite("f(g(1, 2));", "f($x)", "h($x)", "javascript")
    assert (after, count) == ("h(g(1, 2));", 1)
    assert rewrite("f(a, b);", "f($x)", "h($x)", "javascript") == ("f(a, b);", 0)


def test_go_calls_and_raw_strings_are_read_by_tokens():
    source = "func main() {\n\tfmt.Println(a)\n\ts := `fmt.Println(b)`\n}\n"
    after, count = rewrite(source, "fmt.Println($x)", "log.Print($x)", "go")
    assert count == 1 and "log.Print(a)" in after and "`fmt.Println(b)`" in after


def test_java_string_and_comment_are_skipped():
    source = 'class A { void f() { System.out.println("x"); /* System.out.println(y) */ } }\n'
    after, count = rewrite(source, "System.out.println($x)", "Log.d($x)", "java")
    assert count == 1 and 'Log.d("x")' in after and "/* System.out.println(y) */" in after


def test_rust_lifetimes_chars_and_raw_strings_are_read():
    source = "fn f<'a>(x: &'a str) { let c = 'x'; let r = r#\"vec![q]\"#; let v = vec![a]; }\n"
    after, count = rewrite(source, "vec![$x]", "list($x)", "rust")
    assert count == 1 and "list(a)" in after and 'r#"vec![q]"#' in after


def test_csharp_verbatim_strings_are_read():
    source = 'class A { void F() { Console.WriteLine(@"a""b"); } }\n'
    after, count = rewrite(source, "Console.WriteLine($x)", "Out.Line($x)", "csharp")
    assert count == 1 and 'Out.Line(@"a""b")' in after


@pytest.mark.parametrize(
    "source, language",
    [
        ('const a = "unclosed;\n', "javascript"),
        ("function f() { g(\n", "javascript"),
        ("const r = /never ends\n", "javascript"),
        ("const t = `a ${b} c`;\n", "javascript"),
        ("/* open comment", "go"),
        ('class A { String s = """\n x\n"""; }', "java"),
        ('var s = $"{d["k"]}";', "csharp"),
        ("fn f() { let x = (1]; }", "rust"),
    ],
)
def test_a_file_not_read_with_certainty_is_refused(source, language):
    with pytest.raises(ValueError):
        tok.tokenize(source, language)


def test_a_slash_after_a_brace_is_not_guessed():
    with pytest.raises(ValueError):
        tok.tokenize("if (a) { b }\n/x/.test(c)", "javascript")


def test_a_rewrite_that_breaks_the_code_is_refused():
    with pytest.raises(ValueError, match="do not balance"):
        rewrite("f(a);", "f($x)", "g($x", "javascript")  # the template is refused first


def test_the_pattern_must_have_code_and_known_names():
    with pytest.raises(ValueError, match="besides the names"):
        tok.check("$a", "$a", "javascript")
    with pytest.raises(ValueError, match="not a name of the pattern"):
        tok.check("f($a)", "g($b)", "javascript")
    with pytest.raises(ValueError, match="two names in a row"):
        tok.check("f($a $b)", "g($a)", "javascript")


def test_language_from_extension():
    assert tok.language_of("src/app.tsx") == "javascript"
    assert tok.language_of("main.go") == "go"
    assert tok.language_of("cart.py") is None


async def test_a_step_rewrites_each_language_and_names_the_file_left_out(project):  # noqa: F811
    (project / "app.js").write_text("console.log(a);\n", encoding="utf-8")
    (project / "bad.js").write_text("console.log(b;\n", encoding="utf-8")
    (project / "tool.go").write_text("package x\nfunc f() { fmt.Println(c) }\n", encoding="utf-8")
    agent, gateway, _events = make(
        project,
        call(
            "rewrite_code",
            pattern="console.log($x)",
            rewrite="logger.info($x)",
            language="javascript",
            apply=True,
        ),
        "Done.",
        answers=[YES],
    )
    report = await agent.run("rewrite the logs", model="m")
    text = gateway.results()[0]
    assert (project / "app.js").read_text(encoding="utf-8") == "logger.info(a);\n"
    assert (project / "bad.js").read_text(encoding="utf-8") == "console.log(b;\n"
    assert "bad.js: left out" in text
    assert (project / "tool.go").read_text(encoding="utf-8").endswith("fmt.Println(c) }\n")
    assert report.changed == ["app.js"]
