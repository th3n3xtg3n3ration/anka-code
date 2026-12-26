# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Rules and network access: a rule written before "net" existed must not grant it."""

from anka.agent.policy import Policy, parse_rule


def allow(text, source="user settings"):
    return parse_rule(text, "allow", source)


def deny(text, source="user settings"):
    return parse_rule(text, "deny", source)


def verdict_for(rules, command, access, only=()):
    return Policy(rules, only=list(only)).command(command, access)


def test_an_allow_rule_without_a_word_does_not_grant_network_access():
    verdict = verdict_for([allow("pip install *")], "pip install requests", "net")
    assert verdict.level != "allow"


def test_an_allow_rule_without_a_word_still_grants_writes_as_before():
    assert verdict_for([allow("pip install *")], "pip install requests", "write").level == "allow"


def test_an_allow_rule_for_write_does_not_grant_network_access():
    verdict = verdict_for([allow("write: pip install *")], "pip install requests", "net")
    assert verdict.level != "allow"


def test_a_net_allow_rule_grants_network_access():
    rule = allow("net: pip install *")
    assert rule.access == "net"
    assert verdict_for([rule], "pip install requests", "net").level == "allow"


def test_a_full_allow_rule_grants_network_access_as_it_always_did():
    verdict = verdict_for([allow("full: pip install *")], "pip install requests", "net")
    assert verdict.level == "allow"


def test_deny_and_ask_rules_without_a_word_still_cover_network_access():
    assert verdict_for([deny("pip install *")], "pip install x", "net").level == "deny"
    ask = parse_rule("pip install *", "ask", "user settings")
    assert verdict_for([ask], "pip install x", "net").level == "ask"


def test_a_net_deny_rule_covers_network_access_only():
    rule = deny("net: pip install *")
    assert verdict_for([rule], "pip install x", "net").level == "deny"
    assert verdict_for([rule], "pip install x", "write").level != "deny"


def test_the_command_line_allow_list_needs_the_word_for_network_access():
    # --allow "pip install *" means: only these commands, with the access they were given.
    bare = verdict_for([], "pip install x", "net", only=[allow("pip install *", "--allow")])
    assert bare.level == "deny" and bare.why == "narrowed"
    # Named with the word, the command is in the list; --allow narrows, it does not grant.
    named = verdict_for([], "pip install x", "net", only=[allow("net: pip install *", "--allow")])
    assert named.level != "deny"
