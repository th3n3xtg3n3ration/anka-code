# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Features that were reachable only by a command, now by a plain sentence: one table for all.

Each row says what a person means (its sentences in English and Turkish), what the console shows
them as a question, which command runs and which values it needs, and what kind of effect it has:

- looks: shows something; runs without a question.
- changes: changes something here; asks once, No first.
- leaves: leaves the computer, costs money, publishes, deletes, or starts at login; always asks.
- secret: needs a key; the console's hidden prompt asks for it, never the sentence.

A value from the sentence is never an option: a value that begins with "-" is refused. A value the
sentence does not give is asked for. The table is checked against every command by
tests/unit/test_more_features.py, so a new command cannot be out of a person's reach silently.
"""

import asyncio
import json
import re
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from anka.agent.engine import THINKING
from anka.cli import route
from anka.cli.language import t
from anka.cli.typed_key import typed_key
from anka.gateway.base import GatewayRequest
from anka.protocols.messages import AnkaMessage, MessageRole

QUOTES = route.QUOTES

LOOKS = "looks"
CHANGES = "changes"
LEAVES = "leaves"
SECRET = "secret"
KINDS = (LOOKS, CHANGES, LEAVES, SECRET)
# Console commands that ask their own yes, with the whole effect in it: no second question here.
ASKS_ITSELF = frozenset({"folder_write", "plugin_add"})

# Words of a sentence that name code, files or things to build: such a request is never sent to the
# second question, whose one answer is a command of Anka only.
CODE = re.compile(
    r"\b(?:code|function|class|module|script|program|app|website|page|bug|test\w*|check\w*|valid\w*|"
    r"email|password|build|write|fix|implement\w*|refactor\w*|file|files|folder|repo\w*|api|endpoint|"
    r"variable|line|lines|commit|branch|pull request|kod\w*|dosya\w*|fonksiyon\w*|sınıf\w*|"
    r"yaz\w*|düzelt\w*|geliştir\w*|oluştur\w*|kontrol\w*|doğrula\w*)\b"
    r"|\.\w{1,5}\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Feature:
    key: str  # The short name; the second question answers with it.
    plain: str  # What the console asks, in plain words; {values} are filled in.
    command: (
        str  # "anka issue {number}" for a terminal command; "/versions {file}" for a console one.
    )
    values: Tuple[str, ...]  # The values the command needs, in the order it takes them.
    kind: str
    sentences: Tuple[str, str]  # One English and one Turkish sentence that mean it.
    patterns: Tuple[str, ...]  # Whole-sentence patterns; named groups give the values.
    background: bool = False  # A long-running program: started, and shown in /programs.


def _f(key, plain, command, values, kind, sentences, patterns, background=False):
    return Feature(
        key, plain, command, tuple(values), kind, tuple(sentences), tuple(patterns), background
    )


_VERSION = r"(?P<version>v?\d+\.\d+(?:\.\d+)?)"
_NAME = r"(?P<name>[\w.-]+)"
_NUMBER = r"#?(?P<number>\d+)"

FEATURES: Tuple[Feature, ...] = (
    _f(
        "issue",
        "Work on issue {number} here? The work may change code and costs model calls.",
        "anka issue {number}",
        ("number",),
        LEAVES,
        ("work on issue 12", "12 numaralı issue'yu çöz"),
        (rf"work on (?:the )?issue {_NUMBER}", rf"{_NUMBER} numaralı issue\S* çöz\w*"),
    ),
    _f(
        "screen",
        "Open the screen so you can watch the work? It runs in the background.",
        "anka screen",
        (),
        LOOKS,
        ("open the screen so I can watch", "ekranı aç, ben izleyeyim"),
        (r"open the screen(?: so i can watch| to watch)?", r"ekranı aç(?:, ben izleyeyim)?"),
        background=True,
    ),
    _f(
        "plugin_add",
        "Install the plugin {source} from GitHub? Its code is downloaded and can run.",
        "/plugins add {source}",
        ("source",),
        LEAVES,
        ("install the plugin acme/tools", "eklentiyi acme/tools'dan kur"),
        (
            r"install the plugin (?P<source>[\w.-]+/[\w.-]+)",
            r"eklentiyi (?P<source>[\w.-]+/[\w.-]+)(?:'?(?:dan|den|tan|ten))? kur",
        ),
    ),
    _f(
        "plugin_update",
        "Update the plugin {name}? Its code is downloaded again.",
        "anka plugin update {name} --yes",
        ("name",),
        LEAVES,
        ("update the plugin acme-tools", "acme-tools eklentisini güncelle"),
        (rf"update the plugin {_NAME}", rf"{_NAME} eklentisini güncelle"),
    ),
    _f(
        "plugin_remove",
        "Remove the plugin {name}? Its files are deleted.",
        "anka plugin remove {name} --yes",
        ("name",),
        LEAVES,
        ("remove the plugin acme-tools", "acme-tools eklentisini kaldır"),
        (rf"remove the plugin {_NAME}", rf"{_NAME} eklentisini kaldır"),
    ),
    _f(
        "mcp_login",
        "Sign in to the tool server {server}? A browser window opens for it.",
        "anka mcp login {server}",
        ("server",),
        LEAVES,
        ("sign in to the tool server github", "mcp sunucusuna giriş yap"),
        (r"sign in to the tool server (?P<server>[\w.-]+)", r"mcp sunucusuna giriş yap"),
    ),
    _f(
        "secret_set",
        "Save a key for {name} in the hidden prompt? The key is not shown and not sent to a model.",
        "anka secret set {name}",
        ("name",),
        SECRET,
        ("save a secret key for the API", "bir anahtar kaydet"),
        (
            r"(?:save|store) a (?:secret )?key for (?:the )?(?P<name>[\w .-]+?)",
            r"(?:save|store) a (?:secret )?key",
            r"bir anahtar kaydet(?: (?P<name>[\w.-]+))?",
        ),
    ),
    _f(
        "always_on",
        "Start Anka by itself when you log in to this computer?",
        "anka always on --yes",
        (),
        LEAVES,
        ("start on login, by itself", "girişte kendiliğinden başlasın"),
        (r"start (?:anka )?on login(?:, by itself)?", r"girişte kendiliğinden başlasın"),
    ),
    _f(
        "always_off",
        "Stop starting Anka when you log in?",
        "anka always off --yes",
        (),
        CHANGES,
        ("don't start on login anymore", "girişte başlamasın"),
        (
            r"(?:don't|do not) start (?:anka )?on login(?: anymore)?",
            r"girişte başlamasın",
        ),
    ),
    _f(
        "always_run",
        "Run the due looks now? They may call models and cost money.",
        "anka always run",
        (),
        LEAVES,
        ("run the due looks now", "bakışları şimdi çalıştır"),
        (r"run the due looks now", r"bakışları şimdi çalıştır"),
    ),
    _f(
        "always_log",
        "Show the log of look {number}?",
        "anka always log {number}",
        ("number",),
        LOOKS,
        ("show the log of look 3", "3 numaralı bakışın kaydını göster"),
        (rf"show the log of look {_NUMBER}", rf"{_NUMBER} numaralı bakışın kaydını göster"),
    ),
    _f(
        "always_pause",
        "Pause look {number}?",
        "anka always pause {number}",
        ("number",),
        CHANGES,
        ("pause look 3", "3 numaralı bakışı duraklat"),
        (rf"pause look {_NUMBER}", rf"{_NUMBER} numaralı bakışı duraklat"),
    ),
    _f(
        "always_remove",
        "Remove look {number} for good? Its settings are deleted.",
        "anka always remove {number}",
        ("number",),
        LEAVES,
        ("remove look 3", "3 numaralı bakışı kaldır"),
        (rf"remove look {_NUMBER}", rf"{_NUMBER} numaralı bakışı kaldır"),
    ),
    _f(
        "update_check",
        "Look for a newer Anka? The computer asks the internet for the latest version.",
        "anka update --check",
        (),
        LOOKS,
        ("is there a newer version of anka?", "yeni sürüm var mı bir bakar mısın"),
        (
            r"is there a (?:newer|new) version(?: of anka)?",
            r"yeni sürüm var mı(?: bir bakar mısın)?",
        ),
    ),
    _f(
        "versions",
        "Show the older versions of {file}?",
        "/versions {file}",
        ("file",),
        LOOKS,
        ("show the older versions of notes.md", "notes.md'nin eski sürümlerini göster"),
        (
            r"show the older versions of (?P<file>\S+)",
            r"(?P<file>[^\s']+)'?\S* eski sürümlerini göster",
        ),
    ),
    _f(
        "permissions_list",
        "Show the permission rules of this project?",
        "anka permissions list",
        (),
        LOOKS,
        ("show my permission rules", "izin kurallarımı göster"),
        (r"show (?:my )?permission rules", r"izin kurallarımı göster"),
    ),
    _f(
        "play",
        "Play the recording {words} back in a browser? It acts on the web.",
        "anka play {words}",
        ("words",),
        LEAVES,
        ("play the recording login-flow back", "login-flow kaydını oynat"),
        (rf"play the recording {_NAME}(?: back)?", rf"{_NAME} kaydını oynat"),
    ),
    _f(
        "voice_file",
        "Write down what is said in {sound}? A speech model may be downloaded first.",
        "anka voice {sound}",
        ("sound",),
        LEAVES,
        ("transcribe the meeting.mp3 file", "ses dosyasını yazıya çevir: toplantı.mp3"),
        (
            r"transcribe the (?P<sound>\S+) file",
            r"ses dosyasını yazıya çevir: ?(?P<sound>\S+)",
        ),
    ),
    _f(
        "together",
        "Work on this with {names} in copies of their own? The copies are made here.",
        "/together {names}",
        ("names",),
        CHANGES,
        ("work together with helper ana on this", "birlikte çalış ana ile bu işte"),
        (
            r"work together with (?P<names>[\w ,-]+?) on this",
            r"birlikte çalış (?P<names>[\w ,-]+?) ile bu işte",
        ),
    ),
    _f(
        "copy_setup",
        "Make a copy of this project and try its setup? The setup commands run in the copy.",
        "anka copy setup --try",
        (),
        LEAVES,
        ("make a copy and try its setup", "bir kopya yap ve kurulumunu dene"),
        (r"make a copy and try its setup", r"bir kopya yap ve kurulumunu dene"),
    ),
    _f(
        "review_pr",
        "Review pull request {number}? It is read from GitHub and a model reviews it.",
        "anka review --pr {number}",
        ("number",),
        LEAVES,
        ("review pull request 12", "12 numaralı çekme isteğini gözden geçir"),
        (
            rf"review (?:pull request|pr) {_NUMBER}",
            rf"{_NUMBER} numaralı (?:çekme isteğini|pr'ı|PR'ı) gözden geçir",
        ),
    ),
    _f(
        "doctor",
        "Check that Anka works on this computer?",
        "/doctor",
        (),
        LOOKS,
        ("check that anka works here", "anka burada düzgün çalışıyor mu"),
        (
            r"check (?:that )?anka works(?: here| on this computer)?",
            r"anka burada düzgün çalışıyor mu",
        ),
    ),
    _f(
        "audit_export",
        "Write the audit log to {target}?",
        "anka audit export {target}",
        ("target",),
        CHANGES,
        ("export the audit log to audit.json", "denetim kaydını audit.json dosyasına aktar"),
        (
            r"export the audit log to (?P<target>\S+)",
            r"denetim kaydını (?P<target>\S+) dosyasına aktar",
        ),
    ),
    _f(
        "spec_list",
        "List the specs of this project?",
        "anka spec list",
        (),
        LOOKS,
        ("list my specs", "spec'lerimi listele"),
        (r"list my specs", r"spec'?lerimi listele"),
    ),
    _f(
        "spec_run",
        "Run the spec {name}? The work changes code and costs model calls.",
        "anka spec run {name}",
        ("name",),
        LEAVES,
        ("run the spec login", "login spec'ini çalıştır"),
        (rf"run the spec {_NAME}", rf"{_NAME} spec'?ini çalıştır"),
    ),
    _f(
        "spec_check",
        "Test the spec {name} against its checks? Model calls are made.",
        "anka spec check {name}",
        ("name",),
        LEAVES,
        ("test the spec login", "login spec'ini test et"),
        (rf"test the spec {_NAME}", rf"{_NAME} spec'?ini test et"),
    ),
    _f(
        "queue_show",
        "Show task {number} of the queue?",
        "anka queue show {number}",
        ("number",),
        LOOKS,
        ("show queue task 3", "3 numaralı kuyruk işini göster"),
        (rf"show queue task {_NUMBER}", rf"{_NUMBER} numaralı kuyruk işini göster"),
    ),
    _f(
        "queue_answer",
        "Answer the question of queue task {number} with {text}?",
        "anka queue answer {number} {text}",
        ("number", "text"),
        CHANGES,
        ("answer queue task 3 with yes", "3 numaralı kuyruk işine evet diye cevap ver"),
        (
            rf"answer queue task {_NUMBER} with (?P<text>.+)",
            rf"{_NUMBER} numaralı kuyruk işine (?P<text>.+?) diye cevap ver",
        ),
    ),
    _f(
        "worktree_list",
        "List the side-by-side copies of this project?",
        "anka worktree list",
        (),
        LOOKS,
        ("list the side-by-side copies", "yan yana kopyaları listele"),
        (r"list the side-by-side copies", r"yan yana kopyaları listele"),
    ),
    _f(
        "worktree_remove",
        "Remove the side-by-side copy {name}? Its files that were not saved are deleted.",
        "anka worktree remove {name}",
        ("name",),
        LEAVES,
        ("remove the side-by-side copy anka-2", "anka-2 yan yana kopyasını kaldır"),
        (
            r"remove the side-by-side copy (?P<name>[\w.-]+)",
            rf"{_NAME} yan yana kopyasını kaldır",
        ),
    ),
    _f(
        "folder_write",
        "Let the agent change the files in {path}? It may write there from now on.",
        "/folder write {path}",
        ("path",),
        LEAVES,
        ("let the agent write in ~/Notes", "~/Notes klasörüne yazmaya izin ver"),
        (
            r"let the agent write in (?P<path>(?:/|~|\.{1,2}/)\S+)",
            r"(?P<path>(?:/|~|\.{1,2}/)\S+) klasörüne yazmaya izin ver",
        ),
    ),
    _f(
        "recipe_list",
        "List the recipes saved in this project?",
        "anka recipe list",
        (),
        LOOKS,
        ("list my recipes", "tariflerimi listele"),
        (r"list my recipes", r"tariflerimi listele"),
    ),
    _f(
        "recipe_check",
        "Check the recipe {name} without running it?",
        "anka recipe check {name}",
        ("name",),
        LOOKS,
        ("check the recipe deploy", "deploy tarifini kontrol et"),
        (rf"check the recipe {_NAME}", rf"{_NAME} tarifini kontrol et"),
    ),
    _f(
        "always_resume",
        "Start look {number} again?",
        "anka always resume {number}",
        ("number",),
        CHANGES,
        ("resume look 3", "3 numaralı bakışı yeniden başlat"),
        (rf"resume look {_NUMBER}", rf"{_NUMBER} numaralı bakışı yeniden başlat"),
    ),
    _f(
        "always_dismiss",
        "Drop proposal {number} of the looks? It is not offered again.",
        "anka always dismiss {number}",
        ("number",),
        CHANGES,
        ("drop proposal 2", "2 numaralı öneriyi at"),
        (rf"drop proposal {_NUMBER}", rf"{_NUMBER} numaralı öneriyi at"),
    ),
    _f(
        "helper_list",
        "List your helpers?",
        "anka helper list",
        (),
        LOOKS,
        ("list my helpers", "yardımcılarımı listele"),
        (r"list my helpers", r"yardımcılarımı listele"),
    ),
)

BY_KEY: Dict[str, Feature] = {feature.key: feature for feature in FEATURES}

# Words of the sentences, as the second question is shown the closest rows.
WORD = re.compile(r"[^\W\d_]+")
TOP = 6
# Words that say nothing about a feature: sharing only these asks no second question.
COMMON = frozenset(
    "about again anymore back here itself make open show start this that with what when your "
    "bana bana bunu için ile olarak şimdi göster listele yeni".split()
)
# The second question: one name of the six rows, or none. Kept short for small models.
ASK_FEATURE = """A user typed a request to a coding agent called Anka. Which command of Anka does it mean? Reply with the one name from the list, or none.

{rows}"""


def clean(text: str) -> str:
    """The sentence without its surrounding space and its closing marks."""
    return text.strip().rstrip("?.! ").strip()


def pick(text: str) -> Optional[Tuple[Feature, Dict[str, str]]]:
    """The feature a whole sentence means by its patterns, with the values the sentence gives."""
    line = clean(text)
    if not line or "\n" in line:
        return None
    for feature in FEATURES:
        for pattern in feature.patterns:
            found = re.fullmatch(pattern, line, re.IGNORECASE)
            if found:
                given = {name: value for name, value in found.groupdict().items() if value}
                return feature, {key: value.strip() for key, value in given.items()}
    return None


def asks_second(text: str) -> bool:
    """Whether the second question may be asked: a sentence about Anka or about nothing in the code."""
    return bool(text.strip()) and not CODE.search(text) and not typed_key(text)


def closest(text: str, count: int = TOP) -> List[Feature]:
    """The rows that share the most words with the sentence; none without a shared word."""
    words = {word for word in WORD.findall(text.lower()) if len(word) > 3} - COMMON
    scored = []
    for position, feature in enumerate(FEATURES):
        known = set(
            WORD.findall(" ".join((feature.key.replace("_", " "), *feature.sentences)).lower())
        )
        shared = len(words & known)
        if shared:
            scored.append((-shared, position, feature))
    return [feature for _, _, feature in sorted(scored)[:count]]


def question_for(rows: Sequence[Feature]) -> str:
    """The second question with the rows it may answer with."""
    listed = "\n".join(f"{feature.key}: {feature.sentences[0]}" for feature in rows)
    return ASK_FEATURE.format(rows=listed + "\nnone: none of these")


def schema_for(rows: Sequence[Feature]) -> Dict[str, Any]:
    names = [feature.key for feature in rows] + ["none"]
    return {
        "type": "object",
        "properties": {"answer": {"type": "string", "enum": names}},
        "required": ["answer"],
    }


def parse(reply: str, rows: Iterable[Feature]) -> Optional[Feature]:
    """The one row the answer names, or None for none, or for anything else."""
    body = THINKING.sub("", reply or "").strip()
    if body.startswith("{"):
        try:
            body = str(json.loads(body).get("answer", ""))
        except (ValueError, AttributeError):
            return None
    name = body.strip(QUOTES).rstrip(".").strip().lower()
    return next((feature for feature in rows if feature.key == name), None)


def refusal(feature: Feature, values: Dict[str, str]) -> str:
    """Why the values cannot be used, or nothing: a value is never an option of the command."""
    for name in feature.values:
        value = values.get(name, "")
        if value.startswith("-"):
            return t("a value cannot begin with a dash: {value}", value=value)
        if "\n" in value or "\r" in value:
            return t("a value must be one line")
    return ""


def argv(feature: Feature, values: Dict[str, str]) -> List[str]:
    """The arguments of a terminal command, each value one argument; empty for a console command."""
    if feature.command.startswith("/"):
        return []
    parts = feature.command.split()
    return [part.format(**values) for part in parts[1:]]


def console_text(feature: Feature, values: Dict[str, str]) -> str:
    """The console command with its arguments, as a person would type it."""
    return feature.command.format(**values)


def missing(feature: Feature, values: Dict[str, str]) -> List[str]:
    return [name for name in feature.values if not values.get(name)]


# The console command that a terminal command is the same as. A terminal command with a child word
# (queue add) is covered by the console action of that word (queue_add): see reached_by_action.
SAME_AS_CONSOLE: Dict[str, str] = {
    "status": "/status",
    "usage": "/usage",
    "undo": "/undo",
    "why": "/why",
    "review-guide": "/guide",
    "merge": "/merge",
    "scan": "/scan",
    "comments": "/comments",
    "ci": "/ci",
    "review": "/review",
    "work": "/work",
    "watch": "/when",
    "sync": "/sync",
    "log": "/log",
    "bug-report": "/bugreport",
    "import": "/import",
    "feedback": "/feedback",
    "models": "/models",
    "changes": "/changes",
    "keep": "/keep",
    "approve": "/approve",
    "config": "/config",
    "help": "/help",
    "away": "/away",
    "chat": "/chat",
    "desktop": "/desktop",
    "phone": "/phone",
    "voice": "/voice",
    "link": "/link",
    "login": "/login",
    "backup": "/backup",
    "all": "/all",
    "sessions": "/live",
    "queue": "/queue",
    "always": "/always",
    "pair": "/pair",
    "webcall": "/webcall",
    "telegram": "/chat",
    "packages": "/packages",
    "mcp": "/mcp",
    "auth": "/logout",
    "company": "/company",
    "team": "/team",
    "spec": "/spec",
    "recipe": "/recipe",
    "helper": "/helper",
    "plugin": "/plugins",
    "audit": "/audit",
    "copy": "/copy",
    "worktree": "/together",
}

# A terminal command that the console's action of another name does: no second sentence for it.
SAME_ACTION: Dict[str, str] = {
    "packages check": "packages",
    "audit check": "audit",
    "company status": "company",
    "auth remove": "logout",
    "webcall add": "webcall",
    "recipe run": "recipe",
    "recipe again": "recipe_go_on",
    "spec update": "spec",
    "spec run": "spec",
    "helper task": "helper",
    "helper work": "helper",
    "helper goal": "helper",
    "helper find": "helper",
    "plugin list": "plugins_list",
}

# Terminal commands and console commands that no plain sentence starts, with the reason.
EXCEPTIONS: Dict[str, str] = {
    "shell": "is the console itself",
    "next-edit": "is the editor's own protocol, not a person's request",
    "acp": "is the editor server; an editor starts it, not a sentence",
    "attach": "shows the console to another program; it is started from the terminal",
    "run": "runs the project's own test program; /test is the sentence for it",
    "inspect": "needs an address and a page, which a sentence cannot name",
    "bench": "measures models with paid calls; it is the maker's check, see TESTING.md",
    "experiments": "lists the maker's experiments; not used by people",
    "secret list": "lists the saved names; the console's /login and secret_set sentences cover keys",
    "secret remove": "removes a saved secret; a command with its own question",
    "permissions check": "needs what to check and a decision; no plain sentence yet",
    "pair issue": "makes an access key for an outside program; a command on purpose",
    "pair serve": "starts a server for outside programs; a command on purpose",
    "webcall serve": "starts a server for web services; a command on purpose",
    "mcp logout": "signs out of one tool server; no sentence yet, /mcp shows the servers",
    "webcall list": "lists the web services that may start work here; a command on purpose",
    "webcall remove": "takes away a web service's right to start work; a command on purpose",
    "helper export": "writes a helper to a file: a path and a yes, so a command",
    "helper import": "reads a helper from a file: a path and a yes, so a command",
    "helper forget": "deletes what a helper knows; a command with its own question",
    "helper clear": "deletes what a helper knows; a command with its own question",
    "/answers": "shows the answers view; /ask-me and the answers screen show them",
    "/attach": "attaches a file to the next request; a file is picked in the console",
    "/btw": "asks a side question; /side is the sentence for it",
    "/chats": "is the chat list; /resume shows the earlier conversations",
    "/clear": "clears the screen; a sentence has no need for it",
    "/exit": "leaves the console; Esc or Ctrl+C does it",
    "/inbox": "is the chat inbox; the chat sentences show it",
    "/permissions": "is the permission view; permissions list is its sentence",
    "/source": "shows where a rule came from; /rule is the sentence",
}


def action_for(path: str, actions: Dict[str, Any]) -> Optional[str]:
    """The console action of a terminal command, by its head and child word, or None."""
    if path in SAME_ACTION:
        return SAME_ACTION[path] if SAME_ACTION[path] in actions else None
    head, _, child = path.partition(" ")
    slash = SAME_AS_CONSOLE.get(head)
    if slash is None:
        return None
    if not child:
        names = [name for name, action in actions.items() if action.command == slash]
        return names[0] if names else None
    name = f"{head}_{child}".replace("-", "_")
    if name in actions:
        return name
    if child in actions and actions[child].command == slash:  # worktree together is /together.
        return child
    for other, action in actions.items():
        if action.command == slash and action.prefix.split()[:1] == [child]:
            return other
    return None


def terminal_row(path: str) -> Optional[Feature]:
    """The row whose command is this terminal path: anka <path> ..., or the console command of it."""
    words = path.split()
    for feature in FEATURES:
        parts = feature.command.split()
        if parts[:1] == ["anka"] and parts[1 : 1 + len(words)] == words:
            return feature
        same = [SAME_AS_CONSOLE.get(words[0], ""), *words[1:]]  # plugin add is /plugins add.
        if len(words) > 1 and parts[: len(words)] == same:
            return feature
        if (
            feature.command.startswith("/")
            and parts[0][1:].split() == words[:1]
            and len(words) == 1
        ):
            return feature
    return None


# What the console asks for a value the sentence does not give; the words are in language.py.
VALUE_WORDS: Dict[str, str] = {
    "number": "issue or task number",
    "source": "owner/repo",
    "name": "name",
    "server": "tool server name",
    "file": "file",
    "words": "recording name",
    "sound": "sound file",
    "names": "helper names",
    "text": "answer",
    "path": "folder",
    "target": "file",
}


async def ask(gateway: Any, model: str, text: str, usage: Any = None) -> Optional[Feature]:
    """The second question: the feature the words mean, from the six closest rows, or None.

    Only for a sentence without code, files or things to build. One attempt; any error is None.
    """
    if not asks_second(text):
        return None
    rows = closest(text)
    if not rows:
        return None
    request = GatewayRequest(
        messages=[AnkaMessage(MessageRole.USER, text)],
        system_prompt=question_for(rows),
        model_name=model,
        max_tokens=route.MAX_TOKENS_LOCAL if route.is_local_model(model) else route.MAX_TOKENS,
        tools=[],
        schema=schema_for(rows),
        timeout_seconds=route.TIMEOUT_SECONDS,
        max_attempts=1,
        allow_fallbacks=False,
    )
    try:
        response = await asyncio.wait_for(gateway.execute_request(request), route.TIMEOUT_SECONDS)
    except Exception:
        return None
    if usage is not None:
        usage.record(response)
    return parse(response.text, rows)
