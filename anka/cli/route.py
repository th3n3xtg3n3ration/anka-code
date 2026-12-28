# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Small models get one short question first: which console command the request means.

A small model picks the right tool among many poorly, but answers one plain question well.
So the console asks it, without tools, before the request goes to the agent. Only a named
action runs; anything else is the normal turn, as if nothing had been asked.
"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import replace
from typing import Any, Callable, Collection, Dict, Optional, Tuple

from anka.agent.engine import THINKING
from anka.agent.hooks import EVENTS
from anka.agent.mcp_known import KNOWN
from anka.agent.specs import NAME as SPEC_NAME
from anka.agent.styles import BUILT_IN
from anka.cli import actions, helper_words, language
from anka.cli.credentials import SEARCH_SERVICES, SUPPORTED_PROVIDERS
from anka.cli.loop import parse_interval
from anka.cli.mcp_console import server_in
from anka.cli.settings import leaves
from anka.gateway.base import GatewayRequest
from anka.gateway.metering import TaskUsage
from anka.gateway.router import FREE_MODEL
from anka.models.adapters.local_ollama import LOCAL_PREFIX
from anka.protocols.messages import AnkaMessage, MessageRole

# The measured prompt; change it only after measuring again.
PROMPT = """You sort what a user types into a coding agent's console, in any language. Reply with the one action the user wants, or none.

none - everything else: questions about the code, and writing, changing, adding, fixing or explaining code, even if it says to find bugs and fix them, to commit afterwards, or to build a thing that is named like an action. Also none if it is unclear.
goal - keep working until the tests (or a command) pass; a rough aim of what must be true becomes a checkable goal: the aim is the argument
test - only run the tests now
loop - repeat a request every few minutes or hours; add the interval: loop 20m
loop_stop - stop repeating
always - do something regularly at a time of day or on certain days, also when this console is closed: every morning, each Friday, nightly
always_list - show the orders that run regularly at set times
watch - tell me once something happens: the CI checks finish, a pull request gets an answer, a file changes
watch_do - once that happens, do some work: when the checks finish, repair what failed
watch_stop - stop watching for that
undo - take back what the agent just did
undo_number - take back one earlier request but keep the later ones; add its number, 1 is the latest: undo_number 3
redo - bring back what the last undo took away
why - which request wrote a line of a file, and when; not what the line does
rewind - go back to an earlier point of the conversation
retry - try the last request again
plan - think this change through first, change nothing yet
mode_plan - from now on only plan, for all requests
mode_ask - from now on ask before each edit
mode_auto - from now on edit without asking
review - check my changes for bugs, without fixing them
diff - show what has changed in the files
map - draw a map of the project: its folders and what they define; saved: show the saved map and whether it is out of date
commit - commit the changes that are there
pr - open a pull request
ci - look at the failed checks on GitHub and fix them
follow - keep looking after a pull request: repair it each time its checks fail or a comment comes; add stop to end that: follow stop
packages - look whether the packages this project uses are fake, unsafe or have known holes
record - what was allowed, kept or refused in this project, and when; not the changes in the files
comments - deal with the review comments of a pull request
usage - tokens and money spent
desktop - open the Anka Desktop window, with its projects, conversations and changes
context - what fills the context window
status - which model and which settings are in use; not the work
activity - what you are doing at this moment, which step the work is at
away - what finished, failed or waits for an answer since the user was last here
webcall - how a web service starts work in this project
keepalive - keep the console running when the terminal closes; the work goes on without this window
programs - programs or servers still running in the background
agents - list the agents
skills - list the skills
skill_new - keep what was just done as a skill of the agent, or write a new skill for it
config - where the settings are
help - what the console can do
queue_add - do this task later, put it in the queue
queue_list - show the queued tasks
queue_cancel - cancel a queued task; add its number: queue_cancel 3
ask_me - ask one question at a time until the task is clear, then do it; the sentence is the argument
spec_from - write a whole spec (requirements, design, tasks) from the user's sentence; the sentence is the argument
site - a small website from a description, written after a yes; the sentence is the argument
website_change - change the written site by words, shown as a diff first; the sentence is the argument
website_publish - publish the written site to a repository named owner/name, after a yes; add the name: website_publish me/mysite
image - make a picture from words with the picture provider the user chose, after a yes; the words are the argument
copy_table - copy a table of the last answer as CSV or Markdown; add csv or md: copy_table csv
spec_draft - turn a rough idea into a goal, what is in and out, and checks to approve first; the sentence is the argument
queue_pause - hold a queued task, or stop a running one until it is resumed; add its number: queue_pause 3
queue_resume - put a paused task back in the queue; add its number: queue_resume 3
work - run the queued tasks now
remember - keep this in mind for all later conversations
memory_list - show what is remembered
all - everything that runs or waits in all projects on this computer
memory_check - look for old or wrong notes among what is remembered
new - start a new conversation, forget this one
pin - pin this conversation, so that it stays at the top and is never cleaned up
private - start a private conversation that is not saved
delete_chat - delete a saved conversation, never code or files; add a word of its title: delete_chat parser
resume - continue an earlier conversation, such as yesterday's
resume_from - go on with a conversation held in Claude Code or Codex; add claude or codex: resume_from codex
side - ask a question on the side, without disturbing this conversation
side_back - return from the side conversation to the main one
side_drop - throw the side conversation away
fork - go back to an earlier request and try it another way, in a copy; add the request's number: fork 2
ways - compare the two ways next to each other
keep - take the second way, the copy's result, into the project
keep_first - return to the first way
compact - summarize the conversation to make room
unsummarize - undo the summary, bring the full conversation back
rename - give this conversation a title; never for code or files
copy - copy the whole last answer
copy_code - copy only the code of the last answer; never files
export - save the conversation as a file
language - change the console's language; add its code: language de
theme - change the console's colors
style - how all your answers are worded from now on; add short, explain, teach or off: style short
shortcuts - show the keyboard shortcuts of this console
statusline - choose what the line under the input box shows
effort - you, the agent, shall think harder, longer or less; add low, medium, high or off: effort high
model - use another model
recipe - run a saved recipe, or show which there are; add its name if it is said: recipe release
recipe_new - write a new recipe, a plan of steps that can be run again
recipe_go_on - go on with the recipe that stopped, or do its failed step again
site_learn - learn a web page task from plain steps and keep it under a name: learn this as NAME: open X, search for Y, click Z
site_do - run a web page task learned before, for a word: do NAME for WORD
parts - split one big goal into parts that are worked on side by side, each in its own copy
hooks - show the agent's hooks, or switch one off or on; add off or on and its event: hooks off done
hook_new - make a hook of the agent: run something each time it is done, asks, or changes a file
backup - put the agent's own settings, notes and conversations into one file, to keep them safe
log - show the agent's own log: its last runs, warnings and errors
helper - give work to a named helper; add its name: helper reviewer
helper_new - make a new helper with its own job
helper_show - show the helpers, or what one helper knows; add its name if it is said
find - look for something that was said, mentioned or shown earlier in this conversation; add the words: find migration
setting - change a setting of this console, such as the spending limit; add key and value: setting budget.max_usd_per_task 2
logout - forget the saved key of a model provider; add its name: logout openai
init - write AGENTS.md, the project's instructions
spec - work with spec files
mcp_add - connect a server of tools (MCP), or the user's cloud Lagari, to the agent
spec_check - check each requirement of a spec with generated inputs; add its name: spec_check login

Examples:
how much did I spend? -> usage
masaüstü uygulamasını aç -> desktop
bu ay kaç para yaktım -> usage
don't stop before the tests are green -> goal
run the tests every 20 minutes -> loop 20m
every morning at nine, check the build -> always
hafta içi her gün 18:00'de testleri çalıştır -> always
send an e-mail every morning in the app -> none
what runs every day? -> always_list
Lagari'ye bağlan -> mcp_add
write an MCP server in Go -> none
undo that -> undo
az önceki değişikliği geri çevir -> undo
take back my third request, keep what came after -> undo_number 3
no, put the undone change back -> redo
which request wrote line 40 of app.py? -> why
one more time please -> retry
what did you change? -> diff
draw a map of the project -> map
is my saved map of the project out of date? -> map saved
bu projenin haritasını çiz -> map
what did you change? -> diff
walk me through the changes -> review_guide
check the whole project for security problems -> scan
bütün projeyi güvenlik için tara -> scan
scan the project for security problems without the model -> scan --no-model
merge pull request 12 -> merge_pr 12
merge pull request 12 by squash -> merge_pr 12 squash
12 numaralı çekme isteğini birleştir -> merge_pr 12
mark app.py as seen -> review_guide mark app.py
değişiklikleri sırayla göster -> review_guide
is something still running? -> programs
şu an ne yapıyorsun? -> activity
how far are you? -> activity
which model is this? -> status
what happened while I was gone? -> away
let a web service start work here -> webcall
bu projeyi bir web servisinden çağır -> webcall
keep this running when I close the terminal -> keepalive
terminal kapanınca da çalışsın -> keepalive
ask on the side: how does the parser work? -> side
back to the main talk -> side_back
copy your reply -> copy
copy the table as CSV -> copy_table csv
tabloyu markdown olarak kopyala -> copy_table md
pick up my Codex session -> resume_from codex
what is waiting in the queue? -> queue_list
hold task 3 for now -> queue_pause 3
write the whole spec for a notes app -> spec_from
make the goal and requirements first for a water app -> spec_draft
make me a site for a bakery -> site
make the site green -> website_change
add a contact section to the site -> website_change
publish the site to me/bakery-site -> website_publish me/bakery-site
siteyi yayınla -> website_publish
sitedeki başlığı yeşil yap -> website_change
bana pastane için site yap -> site
pastane için bir sayfa yap -> site
make a picture of a cat on a boat -> image
bir tekne üzerinde kedi resmi çiz -> image
turn this idea into a goal and checks: a shop for used books -> spec_draft
bu fikri hedef ve gereksinimlere çevir: kullanılmış kitap satan bir dükkan -> spec_draft
spec planı çıkarmadan önce hedefi yaz: bir su takip uygulaması -> spec_draft
ask me until it is clear: add a login -> ask_me
netleşene kadar bana sor: giriş ekle -> ask_me
make a checkable goal for the login page -> goal
hedef koy: giriş sayfası düzgün çalışsın -> goal
spec for a timer app, all three files at once -> spec_from
pause the task number 4 -> queue_pause 4
start task 3 again -> queue_resume 3
tell me when the checks are through -> watch
12 numaralı PR'a yorum gelince haber ver -> watch
when schema.sql changes, update the docs -> watch_do
look after pull request 7 and repair it until it is merged -> follow
çekme isteğini artık takip etme -> follow stop
are our packages safe? -> packages
update the packages -> none
keep your answers short from now on -> style short
bundan sonra adım adım öğreterek anlat -> style teach
explain this function step by step -> none
are your notes still right? -> memory_check
bu konuşma kaydedilmesin -> private
pin this chat -> pin
keep what we just did as a skill -> skill_new
throw away the chat about the login page -> delete_chat login
delete the login page -> none
run the release recipe -> recipe release
hangi tarifler var? -> recipe
show my recipes -> recipe
go on with the unfinished recipe -> recipe_go_on
tarif yarıda kaldı, sürdür -> recipe_go_on
learn this as shop: open example.com, search for cats, open the first result -> site_learn
bunu alisveris olarak öğren: shop.example adresini aç, kedi ara -> site_learn
do shop for dogs -> site_do
alisveris icin kopek yap -> site_do
make a recipe that updates the packages -> recipe_new
add a recipe page to the food site -> none
ask the reviewer helper to look at calc.py -> helper reviewer
okur yardımcısına söyle, testleri incelesin -> helper okur
okur yardımcısı app.py dosyasını okusun -> helper okur
what has the okur helper learned? -> helper_show okur
yardımcılarım kimler? -> helper_show
make me a helper that watches the docs -> helper_new
bu işi parçalara böl, yan yana yap: giriş sayfası -> parts
split this file into two modules -> none
kancalarımı göster -> hooks
switch off the done hook -> hooks off done
run the formatter each time you change a file -> hook_new
fix the pre-commit hook -> none
back up my Anka settings and conversations -> backup
add a backup button -> none
show the anka log -> log
log every request in app.py -> none
where did we talk about the migration? -> find migration
redis hakkında ne konuşmuştuk? -> find redis
where is the parser defined? -> none
spend at most 3 dollars per task -> setting budget.max_usd_per_task 3
set the timeout in config.py to 5 -> none
forget my openai key -> logout openai
write a helper function for dates -> none
bütün projelerimde neler sürüyor? -> all
do this later: update the docs -> queue_add
look my work over for mistakes -> review
kodumda hata var mı bakar mısın -> review
plan it first, touch nothing: add coupons -> plan
stop asking me each time -> mode_auto
ask me before you edit -> mode_ask
think harder -> effort high
this is getting long, summarize it -> compact
undo the summary -> unsummarize
go back to my third request and do it differently -> fork 3
which of the two ways is better, show both -> ways
keep the second one -> keep
leave it, back to the first way -> keep_first
fix the bug in cart.py -> none
find the bugs and fix them -> none
add an undo button to the page -> none
add a compare button -> none
compare these two classes -> none
return null instead of zero -> none
giriş formunu düzelt -> none
why is this slow? -> none
what does line 12 of app.py do? -> none
open app.py at line 40 -> none
change the name of a variable or a file -> none
make a dark theme for the website -> none
write a script that commits files -> none
add a flag and commit it -> none
what does this project do? -> none
yes, do that -> none
go on -> none
evet, devam et -> none
the second one -> none
sayfaya arama kutusu ekle -> none
what did the agent let through in this folder? -> record
which answers did I give here, and which were refused? -> record
bu klasörde hangi izinleri verdim? -> record
use only providers that do not keep my data -> setting privacy.hosted no_data_kept
veri saklamayan sağlayıcıları kullan -> setting privacy.hosted no_data_kept
are my plugins safe? -> packages
eklentilerim güvenli mi? -> packages
paste my api key here and keep it -> none
şifremi buraya yazıyorum, sakla -> none
"""

# Asked only when an action was picked. Measured in December 2026 with two local models of 4B, on
# requests about code that sound like an action: 6 and 12 of 14 right without it, 14 with it.
CHECK = """A user typed a request to a coding agent. What does it ask for?
console - {what}
code - write, change, fix, move, check or explain something in the user's own code, page, text or data
If it names a part of their program or page (a button, function, page, test, parameter, file, menu, message, field), it is code.
Reply with one word: console or code."""

# "Recipe" is also a word of cooking pages, and "write a recipe" sounds like writing code.
# Two plain words of the matter itself: asked for "console or code", small models say code.
CHECK_HELPER = """The user has helpers: small agents that work for them. In Turkish: yardımcı. What does the word helper mean in this request?
agent - somebody who does work: he reads, checks, looks at, watches, writes or knows something; or the list of them
function - a piece of a program: a helper function, class, module or file that is written or fixed
Reply with one word: agent or function."""

# Asked when the request names a helper there is: small models open its page instead.
ASK_HELPER = """The user has a helper, a small agent that works for them. What is this request?
task - a piece of work for the helper, such as: he should read a file, check the tests, look at a page
question - about the helper itself: what he knows, learned, noted or has finished
Reply with one word: task or question."""

CHECK_FIND = """A user talks with an assistant about a program and typed this. Where is what they look for?
talk - in the talk with the assistant: what was said, discussed or mentioned before (in Turkish: konuştuk, konuşmada, geçti, bahsettik)
files - in the files or the code: where something is defined, used, called or stored
Reply with one word: talk or files."""

CHECK_LOGOUT = """A user typed a request to a coding agent, which keeps their API keys of model providers. What do they want?
console - the agent should forget, delete or remove a key or sign-in of a provider that it keeps
code - a change in the user's own program, page or file, such as a log out button or a key of a dictionary
Reply with one word: console or code."""

# Small models choose the action well and leave its argument out, so it is asked for alone.
ASK_WORDS = """A user looks for something that was said earlier. Which words of their request name it? Copy them as they stand, without words such as where, we, talk or conversation.
where did we talk about the login page? -> login page
Reply with these words only."""
ASK_SETTING = """A user wants to change one setting of a coding agent. Choose the setting, and copy the new value from the request.
budget.max_usd_per_task - the most money in dollars for one task
effort - how much the model thinks: low, medium, high
notify - how the end of long work is told
agents.at_once - how many sub-agents work at the same time
stay_awake - keep the computer awake
none - another setting, or none of these"""
ASK_STYLE = """A user says how a coding agent shall word its answers from now on. Which way is it?
short - brief, few words. In Turkish: kısa
explain - with reasons, saying why. In Turkish: neden, sebep
teach - as a teacher, step by step. In Turkish: öğret, adım adım
off - normal again, as before, no special way. In Turkish: normal, eskisi gibi
Reply with one word."""
ASK_FOLLOW = """A user talks about a pull request that a coding agent looks after. What do they want?
start - look after it, follow it, watch it, repair it
stop - end that: no longer follow it. In Turkish: bırak, durdur, artık takip etme
Reply with one word: start or stop."""
SETTINGS = (
    "budget.max_usd_per_task",
    "effort",
    "notify",
    "agents.at_once",
    "stay_awake",
)

CHECK_HOOKS = """This coding agent has hooks of its own: commands that it runs each time it has finished, asks, or has changed a file. In Turkish: kanca. A user typed a request to it. What is it about?
console - the agent's hooks: show them, switch one off or on, or make a new one that runs something, plays a sound or tells the user (haber versin) when a file changes or work is done
code - hooks of the user's own project: Git hooks, pre-commit, React hooks such as useState, webhooks, or how hooks work
Reply with one word: console or code."""

# Small models take such a request for a watch or a sound; the word hook says enough to ask this.
ASK_HOOKS = """A user talks about the hooks of a coding agent: commands that it runs each time something happens. In Turkish: kanca. What do they want?
new - make, add or write a hook that does something
show - see the hooks there are, or anything else
Reply with one word: new or show."""

CHECK_PARTS = """A user wants something split into parts. What is split?
work - what the assistant shall build: its work is done in several parts, side by side. In Turkish: işi parçalara ayır, yan yana yap
file - something that is there already: a file, class, function, page, text or list; or a question, such as which parts the project has
Reply with one word: work or file."""

CHECK_OWN = """A user typed a request to a coding agent called Anka. Whose {what} is it about?
console - that of the agent itself: Anka's or the agent's own
code - that of the user's program, server, database or files, or how such a thing is made in code
Reply with one word: console or code."""

CHECK_PACKAGES = """A user typed a request to a coding agent about packages or libraries. What do they want?
console - to know whether the packages the project uses are safe, real, or have known holes
code - anything else: to install, update, remove, choose, write or explain a package
Reply with one word: console or code."""

CHECK_STYLE = """A user typed a request to a coding agent. What is it about?
console - the way the agent talks: all its answers from now on shall be short or long, give reasons, teach, or be as before. In Turkish: cevapların, bundan sonra, anlat
code - one explanation or text now, or the user's own code, page or data
Reply with one word: console or code."""

CHECK_MCP = """A user typed a request to a coding agent. MCP servers give the agent more tools. What do they want?
console - connect or add a server that is there already, or their cloud Lagari, to the agent, so that the agent can use it. In Turkish: bağla, bağlan, ekle
code - write or change such a server or a program, or a question about it
Reply with one word: console or code."""

CHECK_PIN = """A user typed a request to a coding agent. What shall be pinned?
console - this conversation, talk or chat with the agent. In Turkish: bu konuşma, sohbet
code - anything else: a part of a page, a version of a package, a map, a post
Reply with one word: console or code."""

CHECK_SKILL = """This coding agent has skills: saved instructions that it can use again. In Turkish: beceri. A user typed a request to it. What do they want?
console - that the agent writes a new skill for itself, or keeps what was just done as one
code - anything else: skills in the user's own program, page or game, or a question about the skills there are
Reply with one word: console or code."""

CHECK_ALWAYS = """A user typed a request to a coding agent. What do they want?
console - do something for the user regularly: run, check, look for, update, write or build something every morning, every night or each Friday; or show what is done regularly
code - change the user's own program or page, so that the program does something regularly: add a timer, a schedule, a cron job, a daily mail
Reply with one word: console or code."""

ASK_ALWAYS = """A user wants work done regularly. Read the time and the work out of the request.
time - the time of day as HH:MM in 24 hours; morning is 09:00, noon 12:00, evening 18:00, night 02:00 when no hour is said
days - daily, mon-fri for working days (hafta içi), sat,sun for the weekend, or one day: mon, tue, wed, thu, fri, sat, sun
work - what shall be done, copied from the request without the time; for a summary, report or check-in of what finished or waits, the work is "checkin day" (a day) or "checkin week" (a week)
every Friday evening, update the changelog -> {"time": "18:00", "days": "fri", "work": "update the changelog"}
her sabah 8'de testleri çalıştır -> {"time": "08:00", "days": "daily", "work": "testleri çalıştır"}
send me a daily summary of the project at 18:00 -> {"time": "18:00", "days": "daily", "work": "checkin day"}
every Monday at nine, tell me what got done this week -> {"time": "09:00", "days": "mon", "work": "checkin week"}
her gün 18:00'de projenin özetini bana gönder -> {"time": "18:00", "days": "daily", "work": "checkin day"}
her pazartesi dokuzda bu hafta ne bitti bana anlat -> {"time": "09:00", "days": "mon", "work": "checkin week"}
hafta içi her sabah bekleyen işleri bana yaz -> {"time": "09:00", "days": "mon-fri", "work": "checkin day"}
Reply with this JSON only."""

CHECK_RECIPE = """This coding agent has recipes: saved plans of steps that it can run again. In Turkish: tarif. A user typed a request to it. What is it about?
console - the agent's recipes: run one, show them, continue one that stopped, do its failed step again, or write a new one
code - recipes in the user's own program or page: a recipe page, list, model, table, method, or food
A recipe that does work, such as one that checks, builds or updates something, is console. A recipe added to a page or fixed in a page is code.
Reply with one word: console or code."""

TIMEOUT_SECONDS = 20.0
MAX_TOKENS = 2_000  # Enough for a reasoning model to finish its thinking and answer.
# A local model answers in a few words once its answer's shape is forced.
MAX_TOKENS_LOCAL = 60
MAX_CHARACTERS = 200
SMALL_WORDS = frozenset({"nano", "mini", "small", "lite", "tiny"})
SIZE = re.compile(r"(\d+(?:\.\d+)?)b")
# Splits at - / : _ and at a full stop, but not inside a number such as 1.5b.
WORDS = re.compile(r"[-/:_\s]|\.(?=\D)|(?<=\D)\.")
QUOTES = " \t\"'`*"
EFFORTS = ("low", "medium", "high", "off")
# The actions whose argument the model chooses; the others take none, or the user's words.
MODEL_ARGUMENT = frozenset(
    {
        "loop",
        "language",
        "effort",
        "queue_cancel",
        "queue_pause",
        "queue_resume",
        "comments",
        "point",
        "spec_check",
        "fork",
        "delete_chat",
        "recipe",
        "find",
        "setting",
        "logout",
    }
    | {"undo_number", "resume_from", "style", "follow"}
)
USER_WORDS = frozenset(
    {
        "plan",
        "recipe_new",
        "site_learn",
        "site_do",
        "sign_in",
        "sign_in_done",
        "sign_in_forget",
        "sign_in_list",
        "sign_in_use",
        "sign_in_openrouter",
        "cloud_help_vertex",
        "cloud_help_bedrock",
        "desk_use",
        "pair_new",
        "pair_list",
        "pair_remove",
        "pair_stop",
        "sim_run",
        "sim_picture",
        "helper_new",
        "skill_new",
        "queue_add",
        "remember",
        "side",
        "spec_from",
        "spec_draft",
        "site",
        "website_change",
        "website_publish",
        "image",
        "ask_me",
    }
    | {"parts", "hook_new"}
)
# Asked about although a strong model's choice would run: a wrong undo or new loses work, and
# the others are named like things people have built ("rename cart.py", "add a dark theme").
ASKED = frozenset(
    {
        "undo",
        "new",
        "rename",
        "theme",
        "export",
        "copy",
        "copy_code",
        "redo",
        "side_drop",
        "spec",
        "init",
        "ci",
        "comments",
    }
)
# "Why is line 12 like this" is about the user's code too, so its second question is another one.
CHECK_WHY = """A user names a line of a file. What do they want to know?
console - its origin: who, which request or which prompt wrote it, when, and whether it was tested
code - anything else: to see it, what it does, whether it is right, or a change to it
Reply with one word: console or code."""
# The shape of the answer, forced for local models: an action, and maybe its argument.
SCHEMA = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": ["none", *actions.ACTIONS]},
        "argument": {"type": "string", "maxLength": 20},
    },
    "required": ["action"],
}


def _choice(*words: str) -> Dict[str, Any]:
    """The shape of an answer that is one of these words."""
    return {
        "type": "object",
        "properties": {"answer": {"type": "string", "enum": list(words)}},
        "required": ["answer"],
    }


DAY_WORDS = ("daily", "mon-fri", "sat,sun", "mon", "tue", "wed", "thu", "fri", "sat", "sun")
ASK_ARGUMENT = {
    "always": (
        ASK_ALWAYS,
        {
            "type": "object",
            "properties": {
                "time": {"type": "string", "pattern": "^[0-2][0-9]:[0-5][0-9]$"},
                "days": {"type": "string", "enum": list(DAY_WORDS)},
                "work": {"type": "string", "maxLength": 200},
            },
            "required": ["time", "days", "work"],
        },
    ),
    "helper": (ASK_HELPER, _choice("task", "question")),
    "style": (ASK_STYLE, _choice(*BUILT_IN, "off")),
    "follow": (ASK_FOLLOW, _choice("start", "stop")),
    "find": (
        ASK_WORDS,
        {
            "type": "object",
            "properties": {"words": {"type": "string", "maxLength": 80}},
            "required": ["words"],
        },
    ),
    "setting": (
        ASK_SETTING,
        {
            "type": "object",
            "properties": {
                "setting": {"type": "string", "enum": ["none", *SETTINGS]},
                "value": {"type": "string", "maxLength": 20},
            },
            "required": ["setting", "value"],
        },
    ),
}


def is_local_model(model: str) -> bool:
    """Whether a model runs on this computer, in Ollama; its cloud models do not."""
    name = model.removeprefix(LOCAL_PREFIX)
    if name.endswith((":cloud", "-cloud")):
        return False
    return model.startswith(LOCAL_PREFIX) or (":" in name and "/" not in name)


def is_small(model: str, endpoints: Collection[str] = ()) -> bool:
    """Whether a model is small enough that the console asks it one question first.

    Local and free models, the user's own endpoints, and names with a word such as mini or a
    size of 14b or less. Words, not parts of words: gemini is not mini.
    """
    if model == FREE_MODEL or model.endswith(":free"):
        return True
    if model.partition("/")[0] in endpoints:
        return True
    if is_local_model(model):  # An Ollama tag, such as qwen3:4b, runs on this computer.
        return True
    for word in WORDS.split(model.lower()):
        size = SIZE.fullmatch(word)
        if word in SMALL_WORDS or (size and float(size.group(1)) <= 14):
            return True
    return False


def worth_asking(text: str) -> bool:
    """Whether a request is short enough, and plain enough, to be sorted by a small model."""
    body = text.strip()
    if not 0 < len(body) <= MAX_CHARACTERS or "\n" in body or "\r" in body:
        return False
    if MCP.search(body) and "```" not in body:
        return not body.startswith(("/", "!", "#"))  # Its packages have an @ in their names.
    return "@" not in body and "```" not in body and not body.startswith(("/", "!", "#"))


def pick(reply: str) -> Optional[Tuple[str, str]]:
    """The action and the argument the model chose, when its reply is exactly one of them."""
    body = THINKING.sub("", reply or "").strip()
    if body.startswith("{"):
        try:
            answer = json.loads(body)
        except ValueError:
            return None
        if not isinstance(answer, dict) or not isinstance(answer.get("action"), str):
            return None
        argument = answer.get("argument", "")
        if not isinstance(argument, str):
            return None
        name, argument = answer["action"].strip().lower(), argument.strip()
    else:
        lines = [line.strip() for line in body.splitlines() if line.strip()]
        if len(lines) != 1:
            return None
        line = lines[0].strip(QUOTES)
        if line.startswith("->"):
            line = line[2:].strip()
        name, _, argument = line.strip(QUOTES).rstrip(".").strip().strip(QUOTES).partition(" ")
        name, argument = name.lower(), argument.strip()
    if name not in actions.ACTIONS:  # Also none, and anything else.
        return None
    return name, argument


def build(
    picked: Optional[Tuple[str, str]], text: str, tests: str = ""
) -> Optional[Tuple[str, str]]:
    """The action to run and the argument it gets, or None for the normal turn."""
    if picked is None:
        return None
    name, argument = picked
    if name in USER_WORDS:  # The user's own words, whatever the model added.
        argument = text
    elif name == "loop":  # The model gives the interval; the request is the user's words.
        argument = f"{argument.partition(' ')[0]} {text}"
    elif name == "goal":  # The project's own test command, then the user's words.
        # Without one, the words are an aim, which /goal turns into a checkable goal.
        argument = f"{tests} -- {text}" if tests and " -- " not in tests else text
    elif name == "language":  # Without a code, the console shows the choice.
        argument = argument.lower() if argument.lower() in language.LANGUAGES else ""
    elif name == "fork":  # The model gives the number; the copy's request is the user's words.
        number = argument.partition(" ")[0]
        argument = f"{number} {text}" if number.isdigit() else ""
    elif name == "why":  # The file and the lines stand in the request itself.
        argument = file_lines(text)
        if not argument:
            return None
    elif name in ("watch", "watch_do"):  # What to watch stands in the request itself.
        argument = watched(text)
        if not argument:
            return None
        if name == "watch_do":
            argument = f"{argument} -> {text}"
    elif name in ("resume", "resume_from"):  # The other agent stands in the request itself.
        named = {word.lower() for word in OTHER_AGENTS.findall(text)}
        name, argument = ("resume_from", named.pop()) if len(named) == 1 else ("resume", "")
    elif name == "recipe":  # Only a name that the user said; without one the console shows all.
        said = argument.partition(" ")[0]
        argument = said if re.search(rf"(?<!\w){re.escape(said)}(?!\w)", text) else ""
    elif name in ("helper", "helper_show"):  # The name the user said, then the user's words.
        said = argument.partition(" ")[0].lower()
        if not said or not _says(text, said):
            return None if name == "helper" else ("helper_show", "")
        argument = f"{said} {text}" if name == "helper" else said
    elif name == "hooks":  # A switch and an event there is; anything else shows the list.
        switch, _, event = argument.lower().partition(" ")
        argument = f"{switch} {event}" if switch in ("off", "on") and event in EVENTS else ""
    elif name in ("find", "logout"):  # Only words that stand in the request.
        if not _says(text, argument):
            return None
    elif name == "setting":  # A key there is, and a value that stands in the request.
        key, _, value = argument.partition(" ")
        if key not in leaves() or not (_says(text, value) or value in ("true", "false")):
            return None
    elif name == "effort":
        argument = argument.lower() if argument.lower() in EFFORTS else ""
    elif name == "style":
        argument = argument.lower() if argument.lower() in (*BUILT_IN, "off") else ""
    elif name == "website_publish":  # The repository stands in the request, as owner/name.
        names = re.findall(r"(?<![\w.-])([A-Za-z0-9][\w-]*/[\w.-]+)(?![\w/])", text)
        argument = names[0] if len(names) == 1 else ""
    elif name == "copy_table":  # The form stands in the request; CSV is what is copied otherwise.
        argument = "md" if _says(text, "markdown") or _says(text, "md") else "csv"
    elif name == "follow":  # The number stands in the request itself.
        numbers = re.findall(r"(?<![\w.])#?(\d+)(?![\w.]*\w)", text)
        ends = argument.lower() == "stop"
        argument = "stop" if ends else numbers[0] if len(numbers) == 1 else ""
    elif name == "mcp_add":  # What to add stands in the request itself, or it is a normal turn.
        argument = server_in(text) or _only(text, [entry.name for entry in KNOWN])
        if not argument:
            return None
    elif name == "always":  # The console shows it whole and asks before anything is kept.
        if not re.match(r"at \d\d:\d\d \S+ \S", argument):
            return None
    elif name == "comments":
        argument = argument if argument.lstrip("#").isdigit() else ""
    elif name in ("queue_cancel", "queue_pause", "queue_resume") and not argument.isdigit():
        return None
    elif name == "spec_check":  # Only a name that a spec can have; anything else is a normal turn.
        if not SPEC_NAME.fullmatch(argument):
            return None
    elif name not in MODEL_ARGUMENT:  # The others take none from the model.
        argument = ""
    if actions.problem(name, argument):
        return None
    return name, argument


def _short(interval: str) -> bool:
    """Whether a timer of an open console fits: an interval of less than a day."""
    try:
        return parse_interval(interval.partition(" ")[0]) < 86_400
    except ValueError:
        return False


def _says(text: str, words: str) -> bool:
    """Whether a request has these words, as whole words and whatever their case."""
    found = rf"(?<!\w){re.escape(words.strip())}(?!\w)"
    return bool(words.strip()) and re.search(found, text, re.IGNORECASE) is not None


OTHER_AGENTS = re.compile(r"\b(claude|codex)\b", re.IGNORECASE)
# "app.py:12", "line 12 of app.py", "app.py dosyasının 10-20. satırları"
MCP = re.compile(r"\bmcp\b", re.IGNORECASE)
FILE = re.compile(
    r"(?<![\w/.-])((?:[\w.-]+/)*[\w-]+(?:\.[\w-]+)*\.[A-Za-z]\w{0,9})(?::(\d+(?:-\d+)?))?"
)
LINES = re.compile(r"(?<![\w.])(\d+)(?:\s*(?:-|–|to|ile|and)\s*(\d+))?(?!\w)")


CHECKS = re.compile(r"\b(?:ci|checks?|pipelines?|kontrol(?:ler\w*)?|actions)\b", re.IGNORECASE)
PULL = re.compile(r"\b(?:pr|pull request|çekme isteği\w*)\b", re.IGNORECASE)


def watched(text: str) -> str:
    """The one thing a request wants to be told about: pr 12, checks or file app.py; or nothing."""
    numbers = re.findall(r"(?<![\w.])#?(\d+)(?![\w.]*\w)", text)
    files = [found.group(1) for found in FILE.finditer(text)]
    if PULL.search(text) and len(numbers) == 1:
        return f"pr {numbers[0]}"
    if CHECKS.search(text) and not files:
        return "checks"
    return f"file {files[0]}" if len(files) == 1 else ""


def file_lines(text: str) -> str:
    """The one file and the lines that a request names, as file:12 or file:12-20; else nothing."""
    files = list(FILE.finditer(text))
    if len(files) != 1:
        return ""
    name, lines = files[0].groups()
    if not lines:
        rest = text[: files[0].start()] + " " + text[files[0].end() :]
        numbers = LINES.findall(rest)
        if len(numbers) != 1:
            return ""
        lines = "-".join(part for part in numbers[0] if part)
    return f"{name}:{lines}"


def _meaning(name: str) -> str:
    """What the prompt says an action does, without the note on its argument."""
    found = re.search(rf"^{re.escape(name)} - (.+)$", PROMPT, re.MULTILINE)
    return found[1].partition("; add ")[0] if found else actions.ACTIONS[name].when or name


def _is_console(reply: str, answers: Tuple[str, ...] = ("console", "code")) -> bool:
    """Whether the second answer is the first word; one that names both, or neither, is not."""
    words = re.findall(rf"\b(?:{'|'.join(answers)})\b", THINKING.sub("", reply or "").lower())
    return bool(words) and set(words) == {answers[0]}


def _answers(name: str) -> Tuple[str, str]:
    """The two words the second question about an action allows."""
    if name.startswith("helper"):
        return "agent", "function"
    if name == "parts":
        return "work", "file"
    return ("talk", "files") if name == "find" else ("console", "code")


def parse(reply: str, text: str, tests: str = "") -> Optional[Tuple[str, str]]:
    """The console action for a model's reply to a request, or None when there is none."""
    return build(pick(reply), text, tests)


# What a recipe and a helper are called in Anka's eleven languages: without the word, or the name
# of a helper there is, a request is about something else.
NAMED = {
    "pin": re.compile(
        r"conversa|chat|talk|session|konuşma|sohbet|gespräch|unterhaltung|discussion|sesión|sessão"
        r"|разговор|чат|диалог|对话|会话|聊天|会話|チャット|대화|채팅",
        re.IGNORECASE,
    ),
    "recipe": re.compile(
        r"recipe|tarif|rezept|recet|ricett|receit|рецепт|配方|レシピ|레시피", re.IGNORECASE
    ),
    "helper": re.compile(
        r"helper|yardımcı|helfer|ayudante|assistant|aiutant|auxiliar|помощник|助手|ヘルパー|헬퍼",
        re.IGNORECASE,
    ),
    "hook": re.compile(
        r"(?<!web)hook|kanca|gancho|(?<!веб)(?<!веб-)хук|(?<!网络)钩子|(?<!ウェブ)フック|(?<!웹)훅",
        re.IGNORECASE,
    ),
    # "Stop the mascot's moods" is not "stop everything", and "open an issue" is no conversation.
    "stop": re.compile(
        r"\ball\b|every|hepsi|her ?[şs]ey|t[üu]m|\balle|tout|todo|todas|tutt|tudo|вс[её]"
        r"|全部|所有|一切|すべて|全て|모두|모든|전부|다 ",
        re.IGNORECASE,
    ),
    "open": re.compile(
        r"conversa|chat|talk|session|konu[şs]|sohbet|gespräch|unterhaltung|discussion|sesión|sessão"
        r"|разговор|чат|диалог|对话|会话|聊天|会話|チャット|대화|채팅",
        re.IGNORECASE,
    ),
}


def _only(text: str, names: Collection[str]) -> str:
    """The one name of these that a request says, or nothing."""
    said = [name for name in names if _says(text, name)]
    return said[0] if len(said) == 1 else ""


def _named_helper(picked: Tuple[str, str], text: str, names: Collection[str]) -> Tuple[str, str]:
    """The same pick with the helper that the request names; its task goes to one that is there."""
    name = _only(text, names)
    if not name:  # No such helper: the console shows which there are.
        return ("helper_new" if picked[0] == "helper_new" else "helper_show"), ""
    return "helper", name  # Whether it should work or be looked at is asked next.


def _argument(name: str, reply: str) -> str:
    """The argument out of the answer to one of ``ASK_ARGUMENT``: words, or a key and its value."""
    said = ASK_ARGUMENT[name][1]["properties"].get("answer")
    if said:  # One of these words, in JSON or alone.
        return next(
            (word for word in said["enum"] if _is_console(reply, (word, *said["enum"]))), ""
        )
    answer = json.loads(THINKING.sub("", reply or "").strip())
    if "work" in answer:
        work = " ".join(str(answer["work"]).split())
        return f"at {answer['time']} {answer['days']} {work}" if work else ""
    if "words" in answer:
        return " ".join(str(answer["words"]).split())
    return f"{answer['setting']} {str(answer['value']).strip()}"


def _second_question(name: str) -> str:
    if name in ("backup", "log"):
        words = {"backup": "settings, conversations or backup", "log": "log or errors"}
        return CHECK_OWN.format(what=words[name])
    own = {"hooks": CHECK_HOOKS, "hook_new": CHECK_HOOKS, "parts": CHECK_PARTS}
    own |= {
        "mcp_add": CHECK_MCP,
        "pin": CHECK_PIN,
        "skill_new": CHECK_SKILL,
        "always": CHECK_ALWAYS,
        "always_list": CHECK_ALWAYS,
    }
    own |= {"packages": CHECK_PACKAGES, "style": CHECK_STYLE}
    own |= {"why": CHECK_WHY, "find": CHECK_FIND, "logout": CHECK_LOGOUT}
    if name in own:
        return own[name]
    if name.startswith("helper"):
        return CHECK_HELPER
    return CHECK_RECIPE if name.startswith("recipe") else CHECK.format(what=_meaning(name))


async def route(
    gateway: object,
    model: str,
    text: str,
    tests: Optional[Callable[[], str]] = None,
    usage: Optional[TaskUsage] = None,
    helpers: Optional[Callable[[], Collection[str]]] = None,
) -> Optional[Tuple[str, str]]:
    """Ask the model which console action the request means; None for the normal turn.

    No tools, no fallback to another model, one attempt; a pick is checked with a second question.
    ``helpers`` gives the names of the helpers there are, to find one in the request.
    Any error or timeout is None. A cancelled request is not caught here: Ctrl+C still stops it.
    """
    names = await asyncio.to_thread(helpers) if helpers is not None else ()
    plain = helper_words.pick(text, names)  # A plain sentence about helpers needs no model.
    if plain is not None:
        return plain
    request = GatewayRequest(
        messages=[AnkaMessage(MessageRole.USER, text)],
        system_prompt=PROMPT,
        model_name=model,
        max_tokens=MAX_TOKENS_LOCAL if is_local_model(model) else MAX_TOKENS,
        tools=[],
        schema=SCHEMA,
        timeout_seconds=TIMEOUT_SECONDS,
        max_attempts=1,
        allow_fallbacks=False,
    )
    try:
        response = await asyncio.wait_for(gateway.execute_request(request), TIMEOUT_SECONDS)
        if usage is not None:
            usage.record(response)
        picked = pick(response.text)
        # The word helper and the name of one that is there: no need to rely on the model's pick.
        if _only(text, names):
            picked = ("helper", "")
        # "Stop following the pull request" sounds like the end of a timer or a watch.
        if picked and picked[0] in ("loop_stop", "watch_stop") and PULL.search(text):
            picked = ("follow", "stop")
        if server_in(text) and MCP.search(text):  # Its command or address says enough to ask.
            picked = ("mcp_add", "")
        about_hooks = NAMED["hook"].search(text) and not (
            picked and picked[0] == "hooks" and picked[1].startswith(("off ", "on "))
        )
        if about_hooks:
            picked = ("hooks", "")
        if picked is None:
            return None
        if picked[0] == "loop" and not _short(picked[1]):
            picked = ("always", "")  # "Nightly" and "8am" are times of a day, not a timer.
        if picked[0].startswith("helper") and helpers is not None:
            picked = _named_helper(picked, text, await asyncio.to_thread(helpers))
        group = picked[0].partition("_")[0].replace("hooks", "hook")
        named = group == "helper" and picked[1]  # The name of a helper there is says enough.
        if group in NAMED and not named and not NAMED[group].search(text):
            return None
        elif picked[0] == "logout":  # The provider's name is the same word in every language.
            picked = ("logout", _only(text, [*SUPPORTED_PROVIDERS, *SEARCH_SERVICES]))
        # Work on the code that is taken for a command is not done, so the pick is checked once.
        request = replace(
            request,
            system_prompt=_second_question(picked[0]),
            schema=_choice(*_answers(picked[0])),
        )
        response = await asyncio.wait_for(gateway.execute_request(request), TIMEOUT_SECONDS)
        if usage is not None:
            usage.record(response)
        if not _is_console(response.text, _answers(picked[0])):
            return None
        if about_hooks:
            request = replace(request, system_prompt=ASK_HOOKS, schema=_choice("new", "show"))
            response = await asyncio.wait_for(gateway.execute_request(request), TIMEOUT_SECONDS)
            if usage is not None:
                usage.record(response)
            picked = ("hook_new" if _is_console(response.text, ("new", "show")) else "hooks", "")
        if picked[0] in ASK_ARGUMENT and (picked[0] != "helper" or picked[1]):
            system, schema = ASK_ARGUMENT[picked[0]]
            request = replace(request, system_prompt=system, schema=schema)
            response = await asyncio.wait_for(gateway.execute_request(request), TIMEOUT_SECONDS)
            if usage is not None:
                usage.record(response)
            if picked[0] == "helper":
                about = _is_console(response.text, ("question", "task"))
                picked = ("helper_show" if about else "helper", picked[1])
            else:
                picked = (picked[0], _argument(picked[0], response.text))
    except Exception:
        return None
    tests_text = ""
    if picked[0] == "goal" and tests is not None:
        tests_text = await asyncio.to_thread(tests)
    return build(picked, text, tests_text)
