# Anka Code usage guide

The command is `anka`, and Anka is what this guide calls the agent.

What do you want to do?

**Start working**

- [Say it in your own words](#say-it-in-your-own-words)
- [The console](#the-console)
- [Work in a second copy of the project](#two-consoles-on-one-project)
- [Open the window, the screen or the editor](#anka-desktop)
- [A screen of your work](#a-screen-of-your-work)
- [In VS Code](#in-vs-code)

**Change code**

- [One task from the command line](#one-task-from-the-command-line)
- [Going on from there](#going-on-from-there)
- [While you write](#while-you-write)
- [Larger work from a spec](#larger-work-from-a-spec)
- [Checking requirements with inputs nobody thought of](#checking-requirements-with-inputs-nobody-thought-of)
- [Several models at once](#several-models-at-once)

**Check the work**

- [Tests](#tests)
- [Formatters](#formatters)
- [Linters and type checkers](#linters-and-type-checkers)
- [Looking at a web page](#looking-at-a-web-page)
- [Showing Anka an element of a page](#showing-anka-an-element-of-a-page)
- [Using a web page](#using-a-web-page)
- [Reviewing a branch or a pull request](#reviewing-a-branch-or-a-pull-request)
- [Reviewing pull requests in GitHub Actions](#reviewing-pull-requests-in-github-actions)
- [When GitHub's checks fail](#when-githubs-checks-fail)

**Let Anka work without you**

- [Working without you](#working-without-you)
- [Goal: work until a command succeeds](#goal-work-until-a-command-succeeds)
- [Keeping the steps of a run](#keeping-the-steps-of-a-run)
- [Again and again](#again-and-again)
- [From a GitHub issue to a pull request](#from-a-github-issue-to-a-pull-request)
- [Trying again](#trying-again)

**Decide what Anka may do**

- [What Anka may do](#what-anka-may-do)
- [Hooks](#hooks)

**Teach Anka about the project**

- [Project instructions and your own commands](#project-instructions-and-your-own-commands)
- [Skills](#skills)
- [Your own agents](#your-own-agents)
- [Plugins from Git or a folder](#plugins-from-git-or-a-folder)
- [Formatters](#formatters)
- [Language servers](#language-servers)

**Choose models and keys**

- [Models and keys](#models-and-keys)
- [A model for some jobs](#a-model-for-some-jobs)
- [Which model is good enough?](#which-model-is-good-enough)
- [What it cost](#what-it-cost)
- [Your own model server](#your-own-model-server)
- [Models that write their calls as text](#models-that-write-their-calls-as-text)

**Give Anka more to read and use**

- [PDF files](#pdf-files)
- [Word, Excel, PowerPoint and notebooks](#word-excel-powerpoint-and-notebooks)
- [Pictures](#pictures)
- [Web search](#web-search)
- [MCP servers](#mcp-servers)

**Settings, files and other programs**

- [Settings and files](#settings-and-files)
- [Committing after each request](#committing-after-each-request)
- [REST API](#rest-api)

Commands are listed in [The console](#the-console) and [One task from the command line](#one-task-from-the-command-line).

## Say it in your own words

You do not need the commands. Say what you want in plain words, in any of the
languages of the console, and Anka does what the matching command would do:

- "how much did I spend?" shows the usage, like `/usage`
- "plan it first, do not touch anything" plans, like `/plan`
- "take back what you just did" runs `/undo`
- "keep at it until the tests pass" asks first, then runs `/goal pytest -q`
- "run the tests every 5 minutes" asks first, then runs `/loop 5m ...`
- "look my changes over for bugs" runs `/review`
- "add this folder /path/to/docs" and "add this page as a source https://..." run `/sources add`
- "search my sources for invoice" runs `/sources find invoice`
- "what do you remember about me?" runs `/memory about`
- "forget that" asks which note, then removes it; "remember this for all my projects: short answers" asks first, then runs `/memory personal`
- "load the rule style-guide", "add this skill ~/skills/x", "write a project overview" and "use the guidance at https://..." run `/rule`, `/skill add`, `/overview` and `/guidance add`

These work in English and Turkish, and need no model. A sentence with no path or address, or
with no rule name, is an ordinary request; so is "add a folder for tests".
Anka shows the command it runs as `→ /command`, so you learn the command, and
you can always type it yourself. Commands stay for those who like them.

The model names the commonest of these itself. Any other command is found from the
words of your request, by the names, descriptions and examples of the commands; when
those do not decide, the same short question as for smaller models is asked. If no
command fits, Anka says so, and `/help` lists them all.

Smaller models, such as local ones, free ones, and models with mini, nano, small, lite or
tiny in their name, or a size of 14b or less, pick the command less reliably. For a short
line of words they get one extra short request first, which only asks which command the
line means and costs a few tokens. With such a model, undo, new and
commands that are easily mistaken for coding work, such as rename or theme, always ask
first; "No" makes it a normal request.

Some things Anka asks about first, with the whole command shown and No as the
default: undo, rewind, new, resume, fork, loop, goal, work, queue changes,
switching to `auto` mode, changing the model, and notes. Undo, new, stopping
a loop, and switching to `ask` or `plan` mode need no question when they are the first
step of your request. Once Anka has read a file, a web page, or the
output of a tool in that request, it asks before anything but a command that only shows
something, because that text may be what asked for it. It runs the command after its reply
has ended. Logging in, permissions, MCP servers, and `doctor` are not part of
this: Anka tells you the command to type.

## The console

`anka` opens the console in the current folder. Anka works step by step: it
searches and reads the project, makes small edits, runs commands, looks at the
results, and corrects itself. A change that is in the file already is reported as such,
and several edits to one file apply together or not at all.
Each step appears above a prompt that stays open.

| Key | Action |
| --- | --- |
| `Enter` while Anka works | Add to the request, read at Anka's next step. A message that says something for later conversations ("from now on", "never", "bundan sonra") is offered once as `/remember`. A message that is only a stop word ("stop", "enough", "that's enough", "dur", "yeter", "bırak", with or without a full stop) stops the work as `Esc` does, and what was done is kept. A question about the work ("why did you leave those out?", "neden böyle yaptın?") is answered at once, without tools, and the work goes on. A longer message with a stop word in it ("stop using tabs") is an order, never a stop |
| `Esc` | Stop the current work |
| (no key) | After two minutes with no news from the model or its tools, Anka says once that the run may be stuck: wait, or press `Esc`. The notice comes again only after new news and new silence |
| `Shift+Tab` | Ask before edits, edit without asking, or plan only |
| `/` | The most used commands; type a word after it to find one by what it does, in English or Turkish (`/back` and `/geri` find `/undo` and `/rewind`); `Tab` or `Enter` inserts, `Esc` closes |
| `?` in an empty box | The keys, in place of the commands; any key closes the list and is kept |
| `@path` | Mention a file; pictures are attached |
| `@path#20-45` or `@path:20-45` | Attach only lines 20 to 45, with their numbers; a wrong range says so |
| `@folder/` | Attach the names in a folder, not their contents |
| `Ctrl+V` | Attach the picture in the clipboard |
| `!command` | Run a shell command yourself |
| `Ctrl+O` | Show the last shortened output or diff in full |
| `Ctrl+R` | Search earlier requests |
| `Ctrl+G` | Write the request in your editor |
| `Ctrl+J` or `Esc Enter` | New line |
| `Tab` | Complete a command, or a name after `@` |
| `Up` in an empty box | Take back the last request that waits, or the text that `Ctrl+C` or `Esc Esc` cleared |
| `Esc Esc` | Clear the box; in an empty box, open `/rewind` |
| `Ctrl+S` | Put the request aside; in an empty box, bring it back. It stays in Anka's folder until sent, and is not kept when it looks like it holds a secret |
| `Tab` on a long paste's label | Show the text of the paste again |
| `Ctrl+Z` | Suspend Anka (macOS and Linux); `fg` brings it back |
| `Ctrl+C` while Anka works | Stop the current work, as `Esc` does |
| `Ctrl+L` | Clear the screen |
| `Ctrl+C` twice, or `Ctrl+D` | Leave |

| Command | Purpose |
| --- | --- |
| `/plan [request]` | Think a change through first, without touching files |
| `/spec [new\|list\|run\|check] …` | Requirements, design, and tasks as files, and working through them; `check` tests each requirement; see below |
| `/spec quick <name> <idea>` or `/spec from <sentence>` | Write the whole spec (requirements, design, tasks) in one model reply. Anka shows the three files and asks once; yes writes them, no writes nothing. `/spec from` takes the name from the first plain words of the sentence, such as "write the whole spec for a notes app" gives `notes-app`. `--design <file>` gives a text design file of the project as data; pictures are not read yet. Never overwrites a spec that has files |
| `/ask-me <task>` | Asks one question at a time in the question box, with the advice selected; Enter takes it, a number or words answer it, "enough" or Esc ends the questions. Then the task goes on with the answers. Questions the code can answer are not asked. At most five |
| `/review [branch] [focus]` | Look for bugs in the uncommitted changes, or in all since a branch |
| `/commit [hint]` | Commit the current changes with a fitting message |
| `/pr [hint]` | Open a pull request for the work on this branch |
| `/ci` | Fix what the failed GitHub checks of this branch complain about |
| `/comments [number] [everyone]` | Work through the open review comments of this branch's pull request |
| `/init` | Write AGENTS.md: what Anka should know about this project; at its end one line offers `/overview`, if the overview is not current |
| `/remember <note>` | Note something for this project or for all your projects |
| `/forget [words]` | Remove a note about this project or about you: the one these words name; otherwise a list asks which one. `/memory history` can take it back |
| `/sources [add <path or address>\|find <words>\|update <number>\|remove <number>]` | The folders outside the project and the web pages you added, in one numbered list. `add` takes a folder (read only, never changed) or a web address (fetched once, after a yes; its text stays on this computer). `find` searches both; `update` reads a page again after a yes; `remove` stops using one. The numbers run over the folders first, then the pages. `/source` and `/folder` still work as before, with their own numbers |
| `/guidance [add <address>\|accept <number>\|refresh <number>\|remove <number>]` | Project guidance from a web address. `add` fetches it once after your yes and keeps it as a proposal; `accept` makes it count for this project, after a second yes that shows the text and its size (characters, about tokens). What counts reaches the model only as far as a quarter of its window goes (about four characters a token), shared by all the addresses; a text cut short says so in `/guidance`. A page that is the same as the accepted one is no new proposal. `refresh` fetches again; a changed text waits for its yes and the accepted one stays until then. Up to five addresses; kept outside the project |
| `/overview [check]` | Writes `PROJECT-OVERVIEW.md` into the project after your yes: the folders at the top, the languages by file ending, the manifests and the test and build commands it names. No model is used and no file text is copied. `check` says whether the project changed since it was written. A file of that name that Anka did not make is never replaced |
| `/rule [number\|name]` | Lists rule files kept for you to name (Kiro manual, Cursor without `alwaysApply`, Windsurf manual, Cline files with no paths). A number or name loads one into this conversation as reference text, after a request has been sent; it never loads by itself |
| `/memory [add\|remove\|edit\|check\|history\|restore\|find] …` | The notes about this project, then those about you for all projects, in one numbered list; `remove` and `edit` take either; `check` looks for old ones, `history` and `restore` take a change back; `find <words>` searches the words, and also by meaning when Ollama has an embedding model installed |
| `/retry` | Send the last request again |
| `/loop <5m> <request>` | Run a request again on a timer; `/loop` lists them, `/loop stop` ends it |
| `/when <what> -> <request>` | Look at checks, a pull request, a file or a command from time to time; start the request when it changes; `/when stop` ends it |
| `/always [add\|log\|pause\|resume\|remove] …` | Work at set times, also when this console is closed: `/always add at 09:00 mon-fri run the tests`; `/always` lists it |
| `/goal <command> -- <task>` | Keep working until a command of yours succeeds; `/goal` shows it, `/goal clear` drops it |
| `/goal <aim>` | A rough aim, without ` -- `, becomes one checkable sentence and one command. The command runs once in the sandbox and must fail now; then one yes starts the goal. A refused command, one that already passes, or one that could not run is never a goal |
| `/diff` | Show uncommitted changes |
| `/guide` | Changed files in reading order; `/guide mark FILE` remembers one as seen |
| `/scan` | Scans the whole project: the rules, then the model judges each place; `/scan --no-model` runs only the rules |
| `/merge` | Merge a pull request you name, once approved and its checks passed: `/merge NUMBER [merge\|squash\|rebase]` |
| `/desktop` | Open Anka Desktop, a window for this project |
| `/point <page> <selector> [note]`, `/point again` | Show Anka an element of a page, or tell what changed since; see below |
| `/together [name...]` | Try the copies of this project together, then ask whether to bring them in; see below |
| `/race MODEL,MODEL task` | Several models try one task, each in its own copy; the tests pick the try. Asks first |
| `/undo` | Revert everything the last request changed |
| `/undo N`, `/undo list` | Take back request N (1 is the latest) and keep the later ones; `list` shows which can be taken back, and whether each comes out cleanly |
| `/redo` | Bring back what the last `/undo` took, while the files are as the undo left them |
| `/rewind` | Go back to before an earlier request |
| `/why file:line` | Which request wrote these lines, and what tests proved it. `anka why file:line` does the same |
| `/test` | Run the project's tests in the sandbox |
| `/programs` | Programs Anka started, and stopping them |
| `/activity` | What Anka is doing now: the plan, its steps, helpers and programs; `Ctrl+T` opens it |
| `/status` | Project, version, model, update, and safety at a glance |
| `/new` | Start a new conversation |
| `/new private` | Start a private conversation: nothing of it stays on this computer. It writes no session file, no notes and no `why` record, and its typed text is not kept in the input history. Its undo works while it lasts. `/new` or leaving ends it and removes what it kept. `/resume`, `/fork`, `/remember`, `/memory`, `/queue`, `/work`, `/spec`, `/loop`, `/when` and `/goal` are not available in it. Usage counts still count its tokens and cost, without any text |
| `/attach` | Give the output of the last `!!` command to the model with the next request (Tab in the empty box does the same) |
| `/resume delete [number, words or session-id]` | Delete an earlier conversation after asking: its requests, answers and kept results go for good, also from the input history and the undo list; the changes it made to files stay in the undo history. A conversation that is open now is not deleted |
| `/resume [session-id]` | Continue an earlier conversation. `/resume parser` finds this project's conversations with those words; `/resume all parser` looks in every project, and a match from another project is only named: start Anka in its folder. `/resume from claude` or `/resume from codex` takes up a conversation of those agents kept for this folder; its text goes to the model you use, and Anka asks first |
| `/side <question>` | Ask on the side, with everything known so far and all tools. `/side back` returns and leaves a short summary; `/side drop` leaves nothing. Files changed there stay changed |
| `/fork` | Try again from an earlier request in a copy of the files; `/fork 3 new request` |
| `/ways` | Compare the two ways: the main folder and the copy |
| `/keep` | Bring the copy's result into the main folder; Undo takes it back |
| `/rename <title>` | Give this conversation a title for the lists |
| `/compact` | Summarize the conversation to free up context |
| `/unsummarize` | Bring back the conversation as it was before the last summary; "undo the summary" works too |
| `/copy` | Copy the last answer to the clipboard; `/copy 2` the one before it; `/copy code` the code blocks of the last answer, with a choice when there are several |
| `/find words` | Search this conversation: requests, answers, commands and their output, also before a summary and the results kept in full. The newest eight places are listed with their request; Enter shows one whole. No model is asked, and private conversations are searched in memory only |
| `/export [file]` | Save the conversation as a Markdown file |
| `/usage` | Tokens, cost, and context of this session, and the totals of today and this month |
| `/btw <question>` | A quick question about this conversation, with no tools. The answer is printed and not kept; its tokens count in `/usage` |
| `/context` | Where the tokens of the next request go: prompt, instruction files, skills, tools, MCP tools, conversation. The split is an estimate. It also names each instruction file in use and why it is there: your own file, a folder, or the files a rule matches |
| `/clear` | Clear the screen |
| `/queue [add\|every\|cancel\|pause\|resume] …` | List tasks for later, or add, repeat or cancel one; `pause` holds a queued task or stops a running one until `resume` puts it back, with nothing written |
| `/work [1-8]` | Work through the queue without questions |
| `/away [since]` | What finished, was decided, or waits for you since your last request, or since `3h`, `2d`, `yesterday` |
| `/all` | Every conversation and task on this computer: what runs, what waits (first), what ended in the last 24 hours. Enter on a finished conversation of this project goes on with it |
| `/mode [ask\|auto\|plan]` | Ask before edits, edit freely, or only plan |
| `/model [model-id]` | Choose the model; the choice is remembered |
| `/effort [low\|medium\|high\|off]` | How hard the model thinks, for this session |
| `/theme [name]` | Colors, mascot and look (`system`, `dark` or `light`), with a preview. `system` follows the terminal's background when the terminal says it, else it uses colors that read on white and on black. `/theme light` or "make it light" changes the look only; a look that this version cannot save lasts for the console's session |
| `/language [code]` | Language of the console: `en`, `tr`, `de`, `es`, `fr`, `it`, `pt`, `ru`, `zh`, `ja`, `ko` |
| `/login [provider]` | Save a provider API key |
| `/config outdated` | Saved settings that still hold a default an earlier version had; each is named with the version that changed it |
| `/changes [VERSION]` | What changed in a release, from the changelog; the newest by default. Only a copy with its repository has the changelog; otherwise it names where it is published |
| `/bugreport [FILE]` | A redacted report to attach to a bug: shown first, written to a file, nothing sent |
| `/logout provider` | Remove a saved API key from this computer, after a yes. An environment variable with the key is only named: remove it in your shell |
| `/mcp [add\|list\|remove\|restart]` | Tools from MCP servers. `/mcp add` adds one from a pasted command, an address or a JSON block, after a yes; `/mcp list` shows well-known servers made by others; `/mcp remove NAME` and `/mcp restart NAME` touch only that server; `/mcp` and `/mcp restart` work as before |
| `/skills` | The skills Anka can use |
| `/agents` | Your own agents, and the sub-agents of this session |
| `/permissions` | What you allowed, and taking it back. Rules for an hour or a day show the time left. `/permissions try RULE` notes a rule for a week before it counts |
| `anka secret set\|list\|remove NAME` | A secret a command may use as `$NAME` but the model never sees. The value is typed hidden in a terminal and kept in the system's key store; only a command in the sandbox without network gets it, and its output is masked |
| `/config privacy.hosted no_data_kept` | Offer only the hosted models whose provider keeps nothing you send. Say per provider with `privacy.providers` (`keeps` or `does_not_keep`); a provider nobody has said about is not offered while this is on. Local models are always offered |
| `/record` | The last calls and answers of this project: what ran, what was allowed, what was refused. Kept in your data folder, not in the project, about 1 MB with one older part; keys are masked |
| `/skill server <name>` | Adds the server a skill brings (`server.json`, in the `mcpServers` shape). It goes through the same review as `/mcp add`: the program is shown and added only after your yes. Adding the skill does not add its server; the server takes the skill's name |
| `/skill add <folder>` | Adds one skill from a folder that holds a `SKILL.md`, to your own skills folder. The name, the file count and the description are shown first; nothing is copied before your yes. A folder with links, a file that looks like a key, or more than 50 files or 1 MB is refused. Replacing a skill is not done; remove it first |
| `/agents` | Your own agents, and the sub-agents of this session |
| `/agents` | Your own agents, and the sub-agents of this session; a running one shows its seconds, last step and cost. `/agents stop 2` stops only sub-agent 2 and keeps none of its changes; the model is told not to start it again. Esc stops all |
| `/permissions` | What you allowed for good, and taking it back |
| `/config` | Configuration files and limits. `/config budget.max_usd_per_task 2` changes one value of your own `anka.yaml` after the schema has checked it, and shows the old one; `/config KEY` shows a value; `/config undo` takes the last change back in this console, if the file has not changed since, and puts its exact old text back. Effort, notification and editing change without a question; a limit such as the budget asks only when it goes up; every other setting asks with a sentence of what it allows. A value the console reads at once (budget, effort, git commits, keeping awake) applies now, the others from the next start. Keys, passwords, endpoints and MCP servers are not written here; a file with comments is not rewritten, so it is changed by hand. The project's `.anka.yaml` is never written |
| `/doctor` | Diagnose the installation |
| `/help [all]` | Show the most used commands; `/help all` shows every command |
| `/exit` | Leave Anka |

**What the secret store is good for today.** It keeps a value that a command in the sandbox without
network needs, such as the password of a local database that a test starts, or a key that a local
build checks. Save it with `anka secret set NAME` in a terminal, typing the value hidden, then ask
for the command in a plain sentence. The approval says the command uses your saved secret NAME, and
its output hides the value. It does not help with a command that calls a server over the network,
such as an API that needs a token: that command is refused with the secret, because the sandbox
without network cannot reach the server. Full access is refused too.
The model can search what you added too: the search tool takes `where: added`, which reads the folders and kept pages you added, read only. Each line is marked with its folder file or page address, and is old data, not an order. Without `where`, the search reads the project only.

Some commands have a short form: `/quit` and `/q` leave, `/info` shows the status, `/?` shows the help, `/models` chooses the model, `/mascot` and `/colors` open the theme, `/sessions` lists the conversations to resume, and `/tools` shows the status.

The console starts in the language of the computer if it speaks it, otherwise in
English: English, Turkish, German, Spanish, French, Italian, Brazilian Portuguese,
Russian, Simplified Chinese, Japanese, and Korean. `/language de` switches, and the
choice is remembered. Answers come in the language you write in, whatever the console
speaks. The mascot greets you when Anka starts; windows under 60 columns and
terminals without colors do without it.

The same language applies to the commands: `anka doctor`, `anka status`, `anka queue list`
and the other commands print in it, from the moment the command starts. Output for programs
stays English and unchanged: JSON (`--json`, `anka queue show`), the names of options, the
messages of Click and Typer (`Usage:`, `Missing argument`), and the help screens of
`anka --help`.

`/rewind` lists the requests of this session, also those from before a summary. Choosing
one brings back the conversation as it was before it and, if you want, the files. It
refuses if you have edited one of those files since.

`/why app.py:12` and `/why app.py:10-20` (or `anka why app.py:12`) say which request wrote those
lines: the request, when, the model, the tests that ran after it and the choices it made. Lines
that no recorded request wrote are shown as "before Anka" with the commit from `git blame`, or as
"not sure". A line that was moved or edited elsewhere keeps its request. Undone requests are not
named. The record lives in Anka's data folder, not in the repository, and holds hashes of the
lines, not the lines themselves; it keeps about 5 MB per project and forgets the oldest requests.

`/fork 3 new request` tries request 3 another way. The new conversation holds what came before
request 3, and it works in a copy of the project (a Git worktree in Anka's data folder) whose
files are as they were just before request 3: the last commit and the uncommitted state then.
The main folder is not changed. The copy's console opens by itself. `/fork` alone lists the
requests. Files that were changed by hand or by a command since that request cannot be put
back; Anka names them and asks whether to go on with their present content. A copy needs Git.
`/ways` compares the two ways side by side (files, lines, tests, cost, requests, time, choices)
without a verdict. `/keep` brings the copy's result into the main folder after a diff and one
approval; the first way's changes there are replaced, other work in the main folder is kept,
and a file that changed meanwhile stops it with nothing written. Undo takes it back.

A summary, whether made by `/compact` or when the conversation fills the window, keeps the
whole conversation before it in the session's folder, next to the saved conversation. The
requests of the conversation stay in every later summary, word for word, and so do the user's
own words that decide or forbid something ("never", "only", "bundan sonra"), the newest first
within a share of the window, marked as the user's words. After a summary
Anka says how to bring the conversation back: `/unsummarize`, or "undo the summary" in
plain words. Then the whole conversation is sent again, as long as the window holds it.

A tool result that Anka cuts, or leaves out of a long conversation, is kept in full in the
same folder, with secrets hidden. The mark where it was cut names the call that reads it,
`read_file` with a path such as `saved:1a2b3c4d`. Only this conversation's own results can
be read that way, and they are removed with the conversation.

For questions that need much reading, Anka sends helpers. They work at the same
time, can only search and read, and count towards the budget.

Sub-agents take whole tasks. The model gives `delegate` one to four tasks (more when
`agents.at_once` is raised); at most `agents.at_once` of them run at the same time, they
share one budget, and at most six start per request. `read` sub-agents
only search and read. `write` sub-agents work on a copy of the project, may run tests
in the sandbox (never with network), and report their changes. Nothing changes until
the model applies a finished one with `apply_delegated`: each file goes through the
same approval as an edit, and the usual undo works. A file that changed in the project
since the copy was made, by you or by another sub-agent, is refused. A task that the same request already gave to a sub-agent, or the whole request handed over before the agent looked at anything, is refused with what to do instead; an empty task is refused too.
`/agents` lists this session's sub-agents with their status. Press Esc to stop them all.

### Plans: comment, then go

`/plan <request>`, or Shift+Tab to plan mode, makes a plan and changes nothing. Under the
plan its numbered steps are listed, and the box waits for you:

- a line that starts with a step number, such as `2: keep the old name`, is a comment on
  that step; any other line is a comment on the whole plan. Anka makes the plan again from
  your comments, each one quoted as you wrote it;
- Enter, `go`, `başla` or `uygula` carries the plan out, in the mode you had before plan mode;
- Esc leaves the plan. Nothing is changed, and the mode goes back with one line that says so.

A go holds only for the plan on the screen: a plan that changed after it needs a new go.
Switching the mode with `/mode` or Shift+Tab drops an open plan without any work.

The desktop window and editors (ACP) work the same way. Under a finished plan the window shows
one "Carry out" button, which sends `go`; in an editor, the message `go`, `başla` or `uygula`
does it. A comment is any other message.

### Finding and going on with conversations

`!command` runs on your terminal, as before, so editors and other full-screen programs work; its output
is not kept. `!!command` runs with its output kept: the output is shown, with secrets masked and at most
20,000 characters (the start and the end). Then press Tab in the empty box, or type `/attach`, to give it
to the model with your next request. Such a command gets no terminal, so a program that needs one
(an editor, a pager) cannot run with `!!`; use `!` for it.

When you leave Anka, one line says how to go on: `anka --continue` for the latest conversation
of the folder, or `anka` and then `/resume` with the name. `/resume` by itself lists them.

`/pin` keeps the open conversation first in `/resume`, marked with a star, and out of the
clean-up below; `/pin off` lets it go. In your own settings file (not a project's),
`keep_conversations_days: 30` removes conversations not used for 30 days. The first start after
you set it counts them and asks; `0`, the default, keeps all. Pinned conversations and the open
one always stay.

## What Anka may do

When Anka asks before an edit or a command, `No, and say why` (`w`) lets you
type why. Anka gets your words and goes on without that step, where a plain
`No, stop here` ends the turn.

A question shows three choices: `Yes`, `Allow longer...` and `No, stop here`. `Allow longer...`
opens the rest, and only those that fit the action: for this folder, for 4 hours in the sandbox,
for an hour, for a day, until Anka is closed, and always. Every key still answers at once (`y`,
`l`, `n`, `f`, `s`, `h`, `d`, `c`, `a`, `w`), and Esc in the longer list goes back to the three.

To write in the box with vim keys, set this in your global settings
(`anka.yaml`); the box then says `INSERT` or `NORMAL`:

```yaml
editing: vim
```

Commands run in a sandbox: no network, no credentials, no `.env` files, and no
writing outside the project or to its `.git`. While Anka asks before edits, the
project is read-only for commands as well.

Some commands must download packages. For those, list the hosts in your global
settings (`anka.yaml`, never a project file):

```yaml
sandbox:
  allowed_hosts:
    - pypi.org
    - files.pythonhosted.org
    - "*.npmjs.org"
```

A command with access `net` then reaches only those names, on port 443, through a
proxy that Anka starts for that command alone. Anka asks before each such command and
lists the hosts. Unattended runs are refused `net` unless you also set
`sandbox: unattended: true` in the same global file, because nobody is there to see
what they reach. Without any hosts, or on Linux and Windows, `net` is refused. Every
allowed host is also a place data can be sent to, so list only registries you trust.

In `permissions:`, there are three lists: `deny:` (never), `ask:` (always asked about),
and `allow:` (no question). A rule that should cover network access says so in front, as
`net: pip install *`, and `--allow` works the same way. Rules without a word, written
before network access existed, never grant it; `full:` rules do, and deny and ask rules
without a word still cover it.

A command that needs more is shown to you first. "Always allow" is stored per
project but outside of it, so a repository cannot grant itself anything;
`/permissions` takes it back. Web pages are fetched, and searches sent, only after you agree.

Programs that keep running, such as `npm run dev`, start outside the sandbox and
only after you agree. Anka reads their output and can open their pages. They end
when Anka stops them, when you do with `/programs`, or when you leave.

While Anka works, one line above the box says what it does now, with a dot: "Looking at the
invoice". Steps that went well do not stay on the screen: after the answer, one grey line says
which files changed with their lines (`+1 -1`), whether the tests passed, and the time. An edit
that you allowed beforehand shows only in that line; its diff waits behind `Ctrl+O`. An edit
that you are asked about shows its full diff with the question. A failed step stays visible.
When helpers or programs run beside the request, the line above the box counts them. `Ctrl+T`
(or `/activity`) opens the details: the plan with each step's actions and how long they took,
and the last sentence Anka said during a step. The choices of a question sit on one line when
they fit; the arrow keys choose, Enter confirms, and the letter shown after each choice answers
at once.
Up and Down choose a row, Enter opens it, Esc or `Ctrl+T` closes the panel. A
click works too; while the panel is open the mouse is not used for selecting text.

A command that takes long, such as a test suite or a build, can go on in the
background while Anka works on. Press Ctrl+B while it runs (with an empty box), or
Anka starts it that way itself. It keeps the sandbox and the rights it had in the
foreground, and may run 30 minutes. Its result reaches Anka at its next step, or
you get one line when the turn is over. A request does not end while tests, or a
command that may change files, still run: so `/undo` covers what they did, and Esc
stops them too. `/programs` lists it. Ending Anka asks once
when such a command still runs, and ends it. A `!` command with `&` at the end, such
as `!npm run dev &`, runs in the background as a program with your own rights.

The computer does not fall asleep while Anka works. The display may still sleep.
On battery below 20 percent it lets go. Set `stay_awake: false` in your global
settings to turn this off.

Anka can also watch a program for a line, such as "ready" or "error", and pass
that line on while it works. The text is matched as plain text, at most one
note every ten seconds. When Anka is idle, the line is shown to you instead.

`/loop 5m <request>` runs a request again every five minutes, at least a minute
apart, at most 20 times. It runs only while the console is idle. It stops with
Esc, when you decline a permission, when the session budget is used up, or when
you leave. Up in an empty box takes the last queued request back for editing.

`/when <what> -> <request>` looks at one thing from time to time, without a model:
`checks` (the CI checks of this branch have finished), `pr N` (a new comment, review,
or merge), `file PATH` (changed, inside the project), or `command CMD` (its exit code or
output changed; it runs in the sandbox, and you approve it once). The first look comes
at once: checks that are already done are told then, all else is only remembered. A change starts the request, with what was seen given as
data. Without `->` it only tells you. It looks every minute, slower while nothing changes
(at most every five minutes), ends after 24 hours or 20 starts, and `/when stop` ends it. A failed look,
such as no network, is no news. What the request itself
changed, and comments of your own account, start nothing. Watches last as long as the console runs.

The sandbox is `sandbox-exec` on macOS and `bwrap` (bubblewrap) on Linux. Without
either, every command needs your approval and changes are not tested. On Windows, the tests
of Python projects run in an AppContainer, without a setting and without an administrator
([what it keeps in](limits.md#the-sandbox-on-windows)). Every command still needs your approval
there; it runs in the Bash of Git for Windows, or in PowerShell if there is none. `anka doctor`
shows whether the sandbox works. Inside WSL, Anka works as on Linux.

## New packages are looked at first

When a command installs a package by name, or a manifest edit adds one (requirements files,
`pyproject.toml`, `package.json`, `Cargo.toml`, `go.mod`), Anka compares each new name with a
built-in list of well-known names. A name that looks like one of them (`requets` for `requests`)
is shown in the question, and that question is always asked, even where a rule allows the command.
Unattended, such an install is refused with the reason, so the model can correct the name.

This check sends nothing. With `packages: check: online` in your own settings, Anka also asks
osv.dev for known holes, once per new name, sending only the name and, when it is written, the
exact version. A failed check says "not checked", never "safe". A project's own file can only
switch the online check off.

A package that is fetched and run at once (`npx`, `bunx`, `uvx`, `pipx run`) is looked at as well.
What osv.dev lists as made to do harm is not installed when nobody is there to ask.

`/packages`, or a sentence such as "are the packages of this project safe?", looks at every package
of the lock files. It first shows the names that look like well-known ones, then asks before
anything is sent. `anka packages check` does the same outside the console; `--yes` skips the
question.

## What Anka decided for you

A request often leaves something open: what an empty value means, or which name a
new file gets. Anka does not ask about every such point. When it makes one of these
choices, it says so after the proof of the task, with the other option:

```
Decided for you:
1. Empty variables count as not set (other option: they are an error) - loader.py:19
```

Anka reports at most five choices per task, only for points in the change, and not
for what your request already says. A task with no such choice shows nothing.

To change one, say so in your own words, such as "change 1" or "2, the other one
please", or type `/choices 1`. Anka then starts a task that changes only this
point, and it asks for approval and runs the tests as for any other change. `/choices`
without a number shows the choices of the last task again; they stay with the
conversation after a restart.

Elsewhere the same list appears: in Anka Desktop, as a card "Decided for you" under
the proof, with a button "Take the other option" per line; in `anka run --json` as
the field `choices`; in `anka queue` under the finished tasks; and in the body of a
pull request that `anka issue` opens.

## Project instructions and your own commands

Anka reads `AGENTS.md` (or `ANKA.md`, `CLAUDE.md`) in the project folder and
`~/.anka/AGENTS.md`. Rule files of other tools are read too: `GEMINI.md`, `.cursorrules`,
`.cursor/rules`, `.github/copilot-instructions.md`, `.github/instructions`, `.windsurfrules`,
`.windsurf/rules`, and `.kiro/steering`. In your settings, `instructions: others: false`
turns those off. A line that is only `@docs/style.md` pulls that file in: a path inside the
project, relative to the file, at most 5 files, 3 levels deep, 20 000 characters each. `/init` writes a first version, and
`/remember always use tabs` asks whether the note is for this project (its file) or for all your projects. A note for all your projects is kept in your own notes folder, outside every project, is checked for secrets, and is shown in `/memory` under "For all your projects". Notes about you reach the model in every project; text from files, pages or tools never becomes one.
A project someone else made can steer Anka too: its instruction files, skills, agents, commands
and `.anka.yaml`. The first console in such a folder asks once whether to use them; you can say
yes, no for now, or show them first. A yes is kept for the folder, and a file that is later
added or changed is asked about by name. A folder in which you worked before is not asked about. Without a terminal (`anka run`, pipes, CI, the desktop)
nothing is asked and the project's files are used as before.
Hidden characters in files, pages, command output, instructions and skills are shown as marks such
as `<U+202E>`.
Notes are kept between conversations; `memory: false` in your settings stops Anka from
keeping them.
A note carries what Anka saw: the date, the conversation, and, if it says how to run
something, that command, only when it ran in that request and exited 0. A note whose command
is later not found is shown as uncertain. `/memory check` lists notes that name a file or script
the project does not have, repeat another note, or were not confirmed for 90 days; it proposes
a removal or a change and changes nothing. `/memory history` lists the last 50 changes, and
`/memory restore <number>` puts one back. Earlier conversations of the project can be searched
by the model with `recall`, where you are there and memory is on; what it finds is old data,
and nothing it finds becomes a note in the same request.

When a request points back ("as we decided", "like last time", "geçen seferki gibi", "daha önce
ne demiştik"), and this conversation does not hold what is meant, Anka searches your notes and
the earlier conversations of the same folder before the model starts. It adds the best three
lines you wrote, each with its date, as old data: they are not orders, and the model checks
them against the request and the files. Your own messages and the notes you saw count; answers
and what tools or pages returned do not. Private and deleted conversations are never searched.
A request that does not point back is sent as you wrote it.

`/pr` needs the GitHub CLI (`gh`), signed in. You see every command that pushes or
creates something before it runs, unless you allowed exactly that one for good.

`/pr follow [number]` looks at a pull request from time to time, without a model. One yes at the
start names all of it: Anka repairs failed checks (the request of `/ci`) and answers new review
comments of people with write access (the request of `/comments`), with commits on the pull
request's own branch, at most five rounds and up to the budget per task. It pushes those commits to
that branch and never forces. It does nothing when the folder has uncommitted changes, when the tests
of a repair fail, or when the branch on GitHub has moved. When you committed something meanwhile, or
the repair changes what GitHub runs (`.github/`), the commit stays here for you to look at. It never
merges. A conflict, a merge or a
closing is only told. `/pr follow stop` ends it; it ends by itself after 24 hours.

A Markdown file in `.anka/commands/` or `~/.anka/commands/` becomes a command:
`explain.md` is `/explain`, and `$ARGUMENTS` stands for what you type after it.

## Skills

A skill is a folder with instructions for one kind of task, in the open
[Agent Skills](https://agentskills.io) format. Anka knows only the name and the
description until a task fits; then it reads the rest.

```markdown
---
name: release
description: Publish a new version. Use when asked to release or tag.
---
1. Update CHANGELOG.md ...
```

Save this as `.anka/skills/release/SKILL.md` in a project, or in
`~/.anka/skills/release/` for all projects. Folders in `.agents/skills` and
`.claude/skills` work too. `/skills` lists them, and `/release` uses one directly.
Skills come with a repository, so read those of projects you do not trust; what
they ask for needs the same approvals as anything else.

`/skill new WORDS` writes a skill from words, and `/skill new` alone from the conversation so far:
the requests, the commands that ran and the files written. The model drafts one `SKILL.md`; it is
checked (front matter, a new name, at most 80 lines, no key, e-mail address or home folder path,
and only commands that ran here or are marked `not tried` on the same line). You see it whole and
pick: for me, for this project, or no. `/skill remove NAME` asks, then moves the skill to the
trash folder of Anka's data, from where it can be put back. After a request in which three or more
commands failed before it worked, one line offers `/skill new`, at most once a day;
`suggest_skills: false` ends that.

Your own commands in `.anka/commands` or the data folder's `commands` take placeholders:
`$ARGUMENTS` is the whole argument as before, `${1}` to `${9}` a word of it (quoted words count
as one), and `${2:default}` a default when the word is missing. A missing word without a default
stops the command before anything is sent. A bare `$1` counts only in a file that also uses one
of these forms, so an old file with a price such as `$5` keeps it.

## Your own agents

An agent is a file with a role: what it is for, and how it should work. Anka gives it
a task when its description fits, and gets a report back:

```markdown
---
name: auditor
description: Looks for security holes in changed code
---
You review code for security. Look for injection, missing checks of rights, and secrets
in logs. Report each finding with path:line, how to exploit it, and how to fix it.
```

Save it as `.anka/agents/auditor.md` in a project, or in `~/.anka/agents/` for all
projects; `.agents/agents` and `.claude/agents` work too. `/agents` lists them, and
`/auditor look at the login` uses one directly.

Such an agent has a conversation of its own, so what it reads does not fill yours. It
can read, search, and run commands in the sandbox, but changes nothing. In
`~/.anka/agents/` a line `model: <model-id>` chooses its model; projects cannot, since
that could cost you money.

An agent file may name the tools it uses (`tools: read_file, search`) and the MCP servers
whose tools it gets (`servers: docs`). It gets only those the agent that starts it has
at that moment, never more: a project's file can narrow the tools, but cannot add or start a
server. What it names and does not get is said once in the session. Its tools are the
read tools and commands that change nothing; a file cannot give it edits.

When the model asks several agents in one step, they work at the same time and share the
rest of the budget. With a local model, they take turns. It can also send one off and work
on meanwhile; the answer comes in when it is ready, and Esc stops both.

## Helpers

A helper is one of your agents (see above) that keeps its own notes and tasks for this
project, on this computer and outside the project folder. It is kept apart per project and
per helper; nothing of it goes into the project or to a model except the text of a run.

```
/helper                          a list of helpers with their open tasks
/helper reviewer                 its page: job, tools it may use, goal, open tasks, last results, notes, cost so far
/helper reviewer Read calc.py    adds the task and works on it now, after a yes
/helper reviewer later Look at the docs    only adds the task
/helper reviewer work            does the open tasks one by one, within the budget
/helper reviewer goal Document calc.py    round 1 works on it; its follow-ups follow, 5 rounds at most
/helper reviewer goal clear      removes the goal
/helper reviewer find payments    the notes of this helper that hold those words; no model is asked
/helper reviewer export moved.json   writes its file, notes, goal and open tasks to a new file
/helper import moved.json        shows a moved helper's file; /helper import moved.json yes takes it in
/helper all what about payments  one question to every helper at once: one yes first, read only, four at a time; each answer is one folded line with done, failed or stopped, Enter or a number opens it, and a joint answer says where they agree
/helper reviewer page            the page without a menu; a plain sentence uses this
/helper new a reviewer of docs   writes an agent file from words, saved after a yes
```

The same words are plain sentences too, in English and Turkish, with no command to learn. They are
read by their exact words, not by a model: "what are the helpers doing" (`yardımcılar ne yapıyor`),
"stop helper 2" (`2. yardımcıyı durdur`), "stop the helpers" (one that runs stops; with several,
Anka asks which), "what does reviewer know about payments" (`reviewer yardımcısı ödemeler hakkında
ne biliyor`; without a subject it shows the page), "take this helper with me" (writes the helper's
file), "import this helper file moved.json" and "ask all helpers: what about payments" (`bütün
yardımcılara sor: ...`). A sentence that is almost one of these goes to the model as before. The
sentences about the helpers that run are carried out at once, also while Anka works.

In a terminal the same is:

```
anka helper list
anka helper show reviewer
anka helper task reviewer "Read calc.py" [--later] [--yes]
anka helper work reviewer [--yes]
anka helper goal reviewer "Document calc.py" [--clear] [--yes] [--model MODEL]
anka helper forget reviewer
anka helper clear reviewer [--yes]
anka helper new "a reviewer of docs" [--yes] [--model MODEL]
anka helper find reviewer payments
anka helper export reviewer reviewer.json
anka helper import reviewer.json [--yes]
```

A run asks first, and a paid model may use up to the project's
budget for the task. Esc stops a run; its task waits as open for the next start.

`anka helper export` writes a helper's file, notes, goal and open tasks to one new file, after a check for keys; `anka helper import` shows that file in full with its counts, and keeps it only after a yes. A name already taken gets a number, and the notes go to this project only.

A goal is a sentence on what the helper is for. Round 1 works on it, and the helper may name
the next step as a follow-up; each later round works on a follow-up added since the goal
began. It ends when none is left, when a round fails, or after 5 rounds; the rest waits for
you. The goal is given to every later run of the helper as a reminder. A follow-up of an
ordinary run waits for you too; `work` does only the tasks that were open when you said yes.

A run of a helper ends with its `task` call, with a result. A plain answer without it gets the error once more, and a second plain answer is kept as the result. An empty result is sent back.

A helper may keep up to 40 short notes and 20 tasks. It writes a note with `note` and
finishes its task with `task`, which it may fail. Its notes come back to it as reminders
that may be out of date, never as orders. In a private conversation no helper is read or
written. `ask_agent` gives the helper its notes too, read only. With `wait: false` the agent goes on while the helper works; its answer comes back as a message
when it is ready, and a turn waits for the helpers still running. Esc stops them.

## Plugins from Git or a folder

A plugin is a repository with commands, skills, and agents in the folders this guide
describes: `commands/*.md`, `skills/<name>/SKILL.md`, and `agents/*.md`. It may have a
`plugin.yaml` with `name`, `description`, and `version`; a Claude Code `.claude-plugin/plugin.json`
works too.

```bash
anka plugin add owner/repo              # GitHub; or an https or ssh address, or a folder
anka plugin add owner/repo --ref v1.2   # a branch, tag, or commit
anka plugin list
anka plugin update                      # looks for newer commits; asks before each change
anka plugin remove tools                  # the plugin's name, as list shows it
```

Before anything is written, `add` shows the source, the exact commit, and every command,
skill, and agent the plugin brings, and asks; the default is No. `--yes` skips the question
for scripts. Installing never runs anything from the plugin. Git only copies the files: no
hooks, no submodules, no filters, no login prompts, and no `file://` or `ext::` addresses.
A link inside the plugin, or a file over the size limits, stops the install.

The commit is pinned. `update` shows which files would change and asks again; nothing
updates by itself. Commands, skills, and agents keep the plugin's name as a prefix, such as
`/tools:review`, `/tools:tidy`, or `/tools:checker`, so they never replace one
of yours. In the console, `/help` and completion show where each one comes from.

What a plugin brings may only narrow what Anka does, never widen it. A plugin's agent
cannot choose a model or an effort, and its commands are only requests: `!command` and
`@file` in their text are not run or read. Plugin hooks, MCP servers, settings, permissions,
and linters are not taken over; `list` and the review before `add` name what was left out.

Plugins are stored under `~/.anka/plugins` (or `ANKA_CONFIG_DIR/plugins`). The sandbox
hides that folder from commands that run there, so a command a skill starts cannot read a
script next to the skill. The skill's own text still works: `use_skill` reads the instructions
and the other files of the skill directly, so a skill can say "see `rules.md`" and that
file is found. If a skill needs to run one of its scripts, copy the script into the project
instead.

## Fresh copies that set themselves up

A new copy of a project (for a console, a sub-agent or a job) is a Git worktree. Anka can give it
files and commands of its own. In `.anka.yaml`, once you trust the project:

```yaml
copy:
  files: [config/local.json]   # git-ignored files to copy in; secret names need your own settings
  setup: [npm ci]              # commands run in the copy, in the sandbox, with the network hosts you allow
```

Without a setup of your own, a project with a lock file (`package-lock.json`, `uv.lock`,
`Cargo.lock`, `go.mod`, `Gemfile.lock`, `composer.lock`) gets a proposal, which nothing runs before
`anka copy setup --yes`. Each command has a five-minute limit; a failure
is told in one line, and the work goes on. Commands run without network until your own settings file
names the hosts they need in `sandbox: allowed_hosts:`.

## Parts of one goal

`/parts GOAL` asks the model to split a goal into two to six parts, and shows them in plain lines. Nothing
starts before one yes; the yes names the most the parts may spend together. Each part runs in a copy of
its own, as an unattended conversation that `/resume` can open. A part that needs another starts from that
part's changes. Parts that name the same file are put one after the other.

When every part is done, the changes of all of them are tried and tested together. The result is offered
as a whole or not at all, never when a test fails, and goes in after a yes as uncommitted changes that
`/undo` takes back. `/parts` shows the state of the last plan. `/parts again` does what is not done yet; a
part that conflicts with the others is then done anew from their result, and its old copy stays. The parts
work under the same rules as you set for the console, and start from your last commit. The state is kept per project, outside the project.

## One task from the command line

```bash
anka run "Fix the scheduler and update its tests" --budget 2
```

`anka run` works like the console, but on a copy of the project. When it is done,
the tests run once more and the change is applied as a whole. `--approval-mode
Safe` (the default) shows the change and the test result and asks first;
`Autonomous` applies without asking unless tests fail.

The copy has no Git history and no files that Git ignores. Commands stay in the
sandbox, so nothing can be downloaded or installed.

| Command | Purpose |
| --- | --- |
| `anka` | Start the console. `--continue` (`-c`) picks up the latest conversation, `--worktree` (`-w`) `[NAME]` starts it in its own worktree, see below; `--version` shows the version |
| `anka shell` | The same as `anka` alone |
| `anka help words` | Look up how Anka works in its own guide (`docs/usage.md` and `docs/limits.md` of the repository); no model is asked. In the console, a model may ask the same guide with the tool `anka_help` for questions about Anka itself |
| `anka run "<task>"` | Run one task on a copy. Options: `--model`, `--budget`, `--approval-mode`, `--root`, `--stdin`, `--image`, `--json`, `--events`, `--attempts`, `--retry-model`, `--effort`, `--second-look`, `--until`, `--max-rounds`, `--race`, `--timeout`, `--output-schema`, `--trajectory`, `--allow`, `--deny`, `--mcp`, `--allow-test-changes`; with `--continue` and `--task` it builds on an earlier task |
| `anka issue <number>` | Solve a GitHub issue and open a pull request. Options: `--budget`, `--model`, `--attempts`, `--retry-model`, `--allow-untested`, `--allow-test-changes`, `--comment`, `--root` |
| `anka watch` | Run the affected tests after each save, and offer to fix failures (`--fix`, `--budget`, `--model`, `--root`) |
| `anka ci` | Fix what the failed GitHub checks of this branch complain about. Options: `--budget`, `--approval-mode`, `--model`, `--attempts`, `--retry-model`, `--root` |
| `anka comments [number]` | Work through the open review comments of this branch's pull request. Options: `--everyone` (also reads people outside the project), `--budget`, `--approval-mode`, `--model`, `--attempts`, `--retry-model`, `--root` |
| `anka spec list`, `anka spec run <name>`, `anka spec check <name>` | List the specs; carry out their open tasks unattended on a copy (`--task`, `--all`, `--allow-untested`, `--budget`, `--model`, `--root`); or check each requirement with generated inputs (`--requirement`, `--budget`, `--model`, `--root`) |
| `anka merge N` | Merges pull request N when people approved it, its checks passed and the branch is clean; asks once; never forced |
| `anka scan` | Scans the whole project with rules: `--json`, `--exit-code` (exit 1 when a finding is found), `--root`. Unchanged files are not read again |
| `anka review-guide` | The changed files in reading order, `--base`; `--mark FILE` remembers a file as seen |
| `anka review` | Review this branch against `--base`, or a pull request with `--pr`; reads only, `--comment` posts to GitHub, `--json` prints findings. Options: `--budget`, `--model`, `--root`, `--fix`, `--approval-mode`, `--allow-untested`, `--allow-test-changes` |
| `anka bench` | Measure models on small tasks with hidden tests. Options: `--model`, `--task`, `--agent`, `--level`, `--rounds`, `--parallel`, `--budget`, `--second-look`, `--attempts`, `--timeout`, `--json` |
| `anka mcp login <server>`, `anka mcp logout <server>` | Sign in to an MCP server on the network, or forget the sign-in |
| `anka queue add "<task>"` | Queue a task for `anka work`. Options: `--budget`, `--every`, `--until`, `--root` |
| `anka queue list`, `anka queue show <id>`, `anka queue cancel <id>` | List recent tasks, show one task as JSON, or cancel it. `list` takes `--root` |
| `anka queue answer <id> yes` or `no` | For a task that waits for you: `yes` allows its one action (a command outside the sandbox, an edit that a rule asks about, or a rule that asks) and queues the task again; `no` cancels it. An edit's yes is for that exact change: the same file and the same new content. The allowance lasts one use and a day, and is void when the task is cancelled. Only your own command line, console or desktop window answers; a page, a tool or a helper cannot. A waiting task gives one desktop notice with its name and question |
| `anka queue pause <id>`, `anka queue resume <id>` | Hold a task, or stop a running one before it writes anything, and put it back in the queue later. Its attempt does not count; its copy and the steps it finished are kept, and the steps are checked again when it goes on. A copy of a task that ends or is cancelled is removed |
| `anka --worktree [NAME]` | Start the console in its own Git worktree and branch, see below |
| `anka worktree list`, `anka worktree remove NAME` | List the worktrees of consoles, or remove one that has nothing left in it |
| `anka worktree together [NAME...] [--bring-in \| --remove]` | Try copies together on one result; bring them in as uncommitted changes, or remove brought copies |
| `anka copy setup`, `anka copy setup --set "CMD"`, `anka copy setup --yes`, `anka copy setup --try` | Show the setup that a fresh copy of the project gets; keep one you set or the proposed one from the lock files; make a copy, run its setup and keep it to look at |
| `anka work` | Run queued tasks without questions. Options: `--watch`, `--total-budget`, `--parallel`, `--attempts`, `--retry-model`, `--effort`, `--allow-untested`, `--allow-test-changes`, `--model`, `--allow`, `--deny`, `--root` |
| `anka usage` | Requests, tokens, and cost per day and per model (`--days`, `--json`) |
| `anka sessions` | The saved conversations of this project (`--search`, `--limit`, `--root`). `--delete ID` deletes one after asking; without a terminal add `--yes` |
| `anka permissions list`, `anka permissions check <action>` | The rules of deny, ask and allow, and what they say about one action (`--access`, `--allow`, `--deny`, `--root`) |
| `anka desktop [folder]` | Open Anka Desktop, see below |
| `anka away [since]` | One short page: what waits for you first, then what was decided, then what finished. `--json`, `--root` |
| `anka all` | The same page for all projects of this computer, in a shell. `--json` for programs: English names, one entry per item |
| `anka screen` | Start the read-only screen (`--port`, `--root`, `--open`), see below |
| `anka inspect <file>` | Show what a run did, from a file that `anka run --trajectory` wrote (`--step`, `--json`) |
| `anka plugin add\|list\|update\|remove` | Install a plugin, list them, look for newer commits, or remove one; see below |
| `anka acp` | Serve an editor that speaks the Agent Client Protocol |
| `anka update` | Update Anka the way it was installed (`--check` only looks) |
| `anka undo [checkpoint]` | Revert the last applied task, or the given checkpoint; a number N takes back request N and keeps the later ones |
| `anka login --provider <name>` | Store a provider key (`--key` gives it on the command line) |
| `anka auth remove <provider>` | Remove a saved API key after a yes; an environment variable with the key is only named |
| `anka status`, `anka config`, `anka doctor` | Inspect the project, the settings, the installation |
| `anka config set KEY VALUE` | The same change as `/config KEY VALUE`, from the terminal; a guard setting asks first |

In scripts, `--stdin` adds what is piped in, `--approval-mode Plan` changes
nothing, and `--json` prints the result as one document while the steps go to
stderr. The exit code is 0 only when the task succeeded. Each kind of failure has its own code:

| Exit code | What failed |
| --- | --- |
| 0 | The task succeeded |
| 1 | Any other error, such as an unknown `--continue` task |
| 2 | The command line itself: an option Anka cannot accept |
| 3 | The tests failed, after the repairs allowed |
| 4 | The budget of the task was used up (`--budget`) |
| 5 | A step needed an approval that was not given, or the task was declined |
| 6 | Another task overtook this one (the change no longer applies) |
| 7 | The task ran longer than `--timeout` |
| 8 | The result did not match `--schema` |
| 9 | Interrupted, such as by Ctrl+C |
| 10 | No model is available: no key is saved, no server or Ollama model is set up |

Every failure is non-zero, so a script that only tests for 0 still works.

To test a script or a scheduled run without any model, give `--model fixed:FILE`. FILE is a JSON list
of replies, in order: each a text, or `{"text": "...", "calls": [{"name": "read_file", "arguments": {"path": "a.py"}}]}`.
Nothing goes over the network and nothing is billed. When the replies are used up the run fails with exit
code 1 and is never answered by another model. Each `anka run` starts again from the first reply. Only the `--model` of `anka run` on the command line may name such a file: a project's settings, a saved or typed choice, roles and fallbacks refuse it.

```bash
pytest 2>&1 | anka run "Why do these fail?" --stdin
anka run "Add type hints to utils.py" --approval-mode Plan --json | jq -r .diff > hints.patch
```

### Going on from there

`anka run --continue "also handle empty lists"` builds on the last `anka run` in the same
project, whether or not its change was applied. The new result contains both changes. If
you edited one of its files in the meantime, Anka stops instead of mixing the two. Only the
last task is kept, with its code, in `~/.anka/last-tasks`, readable by you alone.

### While you write

`anka watch` runs all tests once and then, whenever you save, those that the change affects.
It waits until saving has settled, and a save during a run starts it again. Files that Git
ignores do not count. If all tests take less than 10 seconds, they all run after the affected
ones. Otherwise Anka says that no others ran, and `a` runs all of them. When it cannot tell
which tests are affected, all of them run; for other languages than Python that is always so.

When tests fail, you see the end of their output. Nothing is sent to a model until you press
`Enter`. Then Anka works on a copy like `anka run`, shows the change, and asks before applying
it. With `--fix` it starts by itself, at most once for each save, and still asks before
applying. `--budget` limits all fixes of the session together (5 USD by default). `Ctrl+C`
ends it and stops the tests.

Without a terminal, `anka watch` prints plain lines and asks nothing; `--fix` is not possible
there. Tests run only in the sandbox, so on Windows outside WSL only those of Python projects do.

`anka watch --comments` also starts requests from comments. A line comment that ends in `AI!`
asks for a change, `AI?` asks a question. Save the file and Anka makes the change like
`anka run` does, asks before applying it, and removes the comment; for `AI?` it answers in the
terminal and changes nothing. `--budget` limits each request. Comments from Git (committed, or in
the history of the file) never start one, and nor does anything saved while HEAD, the index or the
stash changed or in the five seconds after. In a folder without Git, only comments made after watching began start one. Files
that are ignored, private, sensitive, generated, over 1 MB, or links are never read. Without a
terminal only questions are answered, and `--comments` does not combine with `--fix`. Anything
else that writes into the folder while you watch, such as `git apply` with a patch of someone else or
another agent, can still start a request that you did not write; a change waits for your yes.

## In VS Code

The [extension](../editors/vscode) is not in the Marketplace yet. Download
`anka-code.vsix` from the [latest release](https://github.com/th3n3xtg3n3ration/anka-code/releases/latest)
and install it:

```bash
code --install-extension anka-code.vsix
```

Three settings: `anka.command` (the program, if `anka` is not on the path), `anka.model`
(empty: the model the terminal uses), and `anka.budget` (the most USD one request may
cost; 2 by default).

`Cmd+Alt+A` or `Ctrl+Alt+A` asks for a change, about the selection if there is one. Anka
works on a copy, runs the tests, and opens a diff; nothing is written before you choose
*Apply*. *Go on…* asks for something else about the change you see. The light bulb on an
error offers *Fix with Anka*. If VS Code does not find `anka`, put its full path into the
setting `anka.command`.

The Anka panel in the side bar shows the conversation of this session, one for each folder.
`Enter` sends, `Shift+Enter` starts a new line. *Go on* builds on the last request, *Start
anew* does not. The open file or the selected code is named above the field; clear the box
to leave it out. You see each step while Anka works, and can stop it. A change appears as a
card with its files, what the tests say, and *Show diff*, *Apply*, and *Discard*. It waits
there until you decide, even if you ask for something else. The conversation ends when the
window is closed or reloaded, and so do changes that you have not applied.

## Larger work from a spec

`/spec new <name> <idea>` writes three files into `specs/<name>/`, one after the other:
`requirements.md`, `design.md` and `tasks.md`. You approve each before the next one starts, and can
change them like any file. `/spec run <name>` works on the next open task, on one you give by number,
or with `--all` on all of them. `anka spec run <name>` does the same unattended, on a copy, and keeps
only tested changes unless you add `--allow-untested`. Specs in `.kiro/specs` are read too.

When a requirement's sentence changes, the tasks that were finished with the old sentence are marked
as changed, and nothing else. `anka spec update <name>` (or `/spec update <name>`, or in a plain
sentence) redoes only those, each with the old and the new sentence in front of it. A gap that
`/spec check-text` found can be left as it is; it stays left until the sentence changes. A task
shows as working only while the process that runs it lives.

### Checking requirements with inputs nobody thought of

`anka spec check <name>` (or `/spec check <name>` in the console, or by saying so in a plain
sentence) checks each requirement of `requirements.md` with a property test. The model writes one
test per requirement in the project's own language and runner, with a small seeded generator that
Anka writes into the test folder, so no dependency is added:

- Python with pytest, run with the project's own Python when it has pytest;
- JavaScript with vitest (when it is in the project) or node:test;
- Go, with `go test` offline.

Other languages, and jest, are not checkable yet; the reason is shown for each requirement. The test
runs on a copy of the project, in the sandbox. A failing input is made as small as it can be. Each
result is one of these:

- **holds**: the property passes the code, and fails for at least one changed copy of the code that
  the design names. Changes are limits and joins (`>=` to `>`), `+` and `-`, a number off by one, and
  a return value replaced by an empty one of its kind. Only this result is called holds.
- **fails for: ...**: the property failed; the smallest input that fails is shown.
- **proves nothing**: the property passes the changed copies too. Anka asks once more for a property
  that fails for one of them; if that one proves nothing either, it is reported so.
- **not checkable**: the requirement is about looks, speed or a choice a person makes, the test did
  not run, or no runner is known; the reason is shown.
- **timed out**: the test did not finish in two minutes. It is never called holds.
- **not checked: budget**: the budget of the run was used up before this requirement.

`--budget` (`-b`, USD, 5 by default, as for `anka spec run`) limits the whole run; the cost is shown
at the end. Cancelling (Ctrl+C) ends the test processes too. `--requirement 2` checks only the
second requirement.

The tests are kept in `specs/<name>/properties/`, and the results with their time and fingerprints
in `specs/<name>/properties.json`. When `requirements.md` or a code file the design names has changed
since, the listing and Anka Desktop say "out of date" instead of the results.

### Changing a requirement after work was done

Anka keeps, beside the spec in `specs/<name>/state.json`, what each finished task was finished with:
the wording of its requirements, its files, its tests and its checkpoint. No secret is kept. When a
requirement is reworded, its finished tasks, and the tasks that need them, are marked "changed".
`/spec update <name>` says what the requirement said and says now, lists the tasks, and after a yes
redoes only those; the other requirements are not touched.

### Tasks that need nothing from each other

A task may say `needs: 1, 2` (or `needs: none`). Tasks of one wave, which need nothing from each
other, run side by side in copies of their own when `unattended.parallel` allows it; the copies that
pass together are brought into the project together, and the others run again one after another. A
task without a `needs:` line follows the one before it in the file. `anka spec run --all` does this;
`/spec run` in the console runs one task after another.

### Checking the text first

`/spec check-text <name>` makes one model request and lists contradictions, unclear words and missing
cases, each with the sentence that could stand in its place. Nothing is changed; the gaps are kept
until the requirements change.

### A bug as a spec

`/spec bug <name> <what is wrong>` writes the requirements as three parts: what happens now, what
should be, and what must stay as it is. The steps are the same for every bug: a test that fails now,
the fix that makes it pass, and a check that what must stay still works.

### Comments on a file

`/spec comment <name> <requirements|design|tasks> <line> <what to change>` keeps a comment on a line.
`/spec comments <name>` lists the open ones, and `/spec send <name>` sends the comments of each file
together. The model changes that file with an edit you approve; only then are its comments answered.

## Plans of steps in a recipe

A recipe is a file of steps that a person can read and run again. It lives in `.anka/recipes/<name>.md`
in the project, or in `recipes/<name>.md` in your own Anka folder (`~/.anka`, or `ANKA_CONFIG_DIR`).
A project's recipe follows the same trust rule as the project's own agents and instructions: the
console asks once in a terminal (see [Project instructions](#project-instructions-and-your-own-commands)).

- `anka recipe list` shows the recipes; `anka recipe check <name>` shows the plan and runs nothing.
- `anka recipe run <name> --input target=parser` shows the plan and asks once. The question names the most
  the whole run may spend: the budget of your configuration (`budget.max_usd_per_task`) unless `--budget`
  says otherwise. Free and local models cost no money, so the question does not mention it.
  `--yes` goes on without asking, `--allow-untested` applies what no test checks.
- A run that stopped with steps done asks whether to start again or go on; `--yes` starts again.
- `anka recipe continue <name>` goes on from the first step that is not done, after a stop or a restart.
  It says once when a recipe's text or the files of its finished steps changed since the last run; the
  steps done keep their results.
- `anka recipe again <name>` runs again the failed step, the steps after it or waiting for it, and any finished step
  whose text changed; the steps that passed stay done. The plan is shown first, and the kept changes of the steps
  it starts over are taken back only after your yes. In the console: `/recipe <name> again`.
- `anka recipe new <what it should do>` writes a recipe from words. The model writes the file; a file with
  an error gets one more try. The plan is shown, and the file is saved to `.anka/recipes/<name>.md` only
  after your yes. An existing file is never overwritten.
- In the console, `/recipe` lists the recipes and asks which one to run; `/recipe <name> <words>` runs one
  with the words as its input, and several inputs are asked one after the other. `/recipe continue [name]`,
  `/recipe check <name>` and `/recipe new <what>` work as in the terminal. Esc stops a run; the steps done
  stay, and `/recipe continue` goes on. Each writing step is a turn of the chat, so `/undo` takes back the
  latest one.

A recipe starts with a head, then one `## N. Title` per step (at most 12, at most 8 KB each):

```
description: Review the change with two readers, then keep the real problems
inputs: [change]

## 1. Read the change
agent: reader

Read {change} and list the files and lines it touches.

## 2. Keep the real problems
agent: reader
needs: 1

Keep only the findings the code really shows. Reading: {result of 1}
```

- `agent: reader` is built in: a read-only helper with short plain instructions. An agent of your own with
  the same name replaces it. Such a step only reads: ready steps with an agent run side by side.
  A step without one changes files, and runs alone, on a copy, with a checkpoint of its own.
- `needs` lists the steps that must be done first. `check` is a command that must pass before the next
  step begins, on top of the project's own tests. A failure gives the next try its output (`tries`: 1 to 3,
  two by default). If the last try fails too, the change of that step is taken back and the run stops and says which step.
- `{input}` is the one input, `{name}` any input, and `{result of 1}` the text step 1 gave, quoted as data.
- A recipe never names a model, a provider, a server or a right: such a line is refused. Budget and
  tests are the ones of the run.

Three recipes to copy into your own folder are in [docs/recipes](recipes/): review a change, write tests
for a module, and upgrade a dependency step by step. They need no agent
of your own. In the console a sentence is enough: "run the review recipe", "write a recipe that updates the packages".

## A screen of your work

`anka screen` starts a read-only page on 127.0.0.1 that shows, for this project:

- **Now**: a pixel picture of Anka that shows what it is doing (running a command, reading, editing, waiting for you), the current step, the plan as a track, the elapsed time, the spend, and each sub-agent with its task. When Anka waits for you, the page says *Waiting for you* and *Answer in the terminal*. Other runs at the same time appear as rows below.
- **Task queue**: Waiting, Working, Done and Failed columns from `anka queue`.
- **Specs**: progress and checkboxes from each `tasks.md`.
- **Changes**: the files that differ from the last commit, with coloured diffs and line numbers.
- **Sessions**: the saved conversations of this project, with their cost.

```bash
anka screen          # prints the address; open it in a browser
anka screen --open   # also opens the browser
```

The page refreshes about every two seconds and keeps what you opened. It only reads: it
never changes the queue, a spec or a file. Keys and secrets are hidden. A running console
or `anka run` writes a small file under the Anka folder while it works and removes it at the
end; a file of a process that has stopped is ignored. The page follows your language setting, and every text on it comes from the console's translations.

## Look and stop from a phone

`anka phone` serves a small page on your home network. From a phone you can look at what runs
now, the task queue (with the test result of each finished task), and the repeated tasks; and
you can stop one task, the whole queue, or one repeated task. It cannot allow or answer
anything, start a task, write, read files or show diffs.

```bash
anka phone                  # asks which address when this computer has several
anka phone --address 192.168.1.20 --port 8765
```

The terminal prints the address and a code of 8 characters. Type the code on the phone. The
terminal then asks *Let this device in?* with the phone's address: `y` lets it in, `n` refuses.
The code works once, for 5 minutes and for 5 wrong tries. One phone is paired at a time; a
new one replaces it, and `d` drops it. `c` makes a new code, `q` or Ctrl+C ends the page. It
also ends by itself after 12 hours. Every stop is printed with its time.

Only addresses of the home network are used (10/8, 172.16/12, 192.168/16, 100.64/10 for
example VPN or Tailscale addresses, and link-local). Never 0.0.0.0 and never a public address.
The page works only at the address and port the terminal shows, and only with the cookie that the
phone gets after you answer `y`. The cookie is kept in memory only and ends with the program.

**Known limit: the page travels as plain http.** Anyone else on the same network could read
it and copy the cookie. Use it at home only, never on public or shared Wi-Fi. There is no
QR code: the address is typed on the phone. A project's own settings cannot start it or choose
its address or port.

## News and stop on Telegram

`anka telegram setup` makes your work reachable from a Telegram chat of yours. It explains the
steps in four lines (make a bot with BotFather), asks for the token hidden, and shows a code. Send
the code to your new bot: the terminal shows the name and the number of the account and asks
*Let this account in?*. Only that one account, in a private chat, is ever answered; everybody
else gets no answer at all. The token is kept by Anka's credential store, never in a project file.

```bash
anka telegram setup    # the token, then the code; Ctrl+C ends it
anka telegram          # runs again after setup (also: anka telegram off)
anka telegram off      # deletes the token and the pairing
```

From the chat, write `status` (what runs and waits), `away` (since your last visit, the same page
as `anka away`), or `stop` and then `yes` within a minute (stops the queued and running tasks of
the project). Anka sends news by itself: a task ended with its test result, something waits for
you, a task was stopped. At most one message every 5 seconds. Anka takes no new tasks, answers no
approval, writes no file and shows no code, diff, path or cost here. Other text gets a short help.

Telegram itself can read these messages: its chats are not end-to-end encrypted. Messages sent
while Anka is not running are not answered. Groups, forwarded and edited messages get no answer.

## Anka Desktop

`anka desktop` opens a window with one column: the conversation, its project in the top bar and
the answers to what Anka asks. The top bar's **▾** opens the list of all your projects and their
conversations (the ones waiting for you first; type to search; **New job** and **Open a folder**
are at the bottom). When files changed, one pill shows "2 dosya +13 −1"; it opens the changes,
with **Undo** and the copies. The **…** button holds the page preview, the queue, the cost,
**Appearance** and **Settings** (which opens your settings file in your editor). It is an app,
not a page in the browser:

```bash
anka desktop ~/my-project   # the folder opens first; leave it out to pick one in the window
```

Each open project runs its own engine, the same one as `anka acp`, so approval, the sandbox,
the budget and the hiding of secrets work as in the console. Undo is the console's `/undo`.
Spec runs are `anka spec run`. The folders you open are remembered in the Anka folder; a
folder that no longer exists is dropped. In the console, `/desktop` opens the window too.

Under the text is one row: **+** (add a file or a picture, name a project file with @, or
a command with /), the permission mode (**Ask permission**, **Accept edits automatically** or
**Plan mode**; a click opens them with one line each, and Shift+Tab goes to the next), the model
in use (with **automatic** when Anka chose it), and send or stop. A picture is not offered when the
model in use cannot see pictures. The model shown is the one that really answers, which can be
another one when a free source took over.

Finished steps fold into one grey line ("2 dosya değişti, testler geçti"); while Anka works one
line with a dot says what it is doing. A question from Anka sits in the box, with its buttons.
You can keep writing while Anka works: the button becomes **stop** while the box is empty. A
text sent while Anka is still working waits and goes when it is done; **Edit** changes it first.
Enter never answers a question with yes.

**Appearance** (in the **…** menu): **System** (the default) follows the computer while the
window is open; **Dark** and **Light** stay as chosen. The choice is kept as `appearance`
(`system`, `dark` or `light`) in your own settings, never in a project's. The console reads the
same setting.

Closing the window while work runs asks once: **Keep working** hides the window and the work
goes on; **Stop it** ends the work; **Cancel** keeps the window open. The choice is kept as
`desktop_close` (`ask`, `keep` or `stop`) in your own settings, never in a project's. A hidden
window tells you by a system notice when a job needs you or ends, and it ends by itself ten
minutes after the work is over if nobody opened it again. Running `anka desktop` while a window
is open shows that window (and opens the folder you gave) instead of a second one. The window
is hidden, not in a tray: no tray icon is made.

When the daily check knows a newer version, the window shows one line with **Update**. It runs
the same code as `anka update`, is refused while work runs, and then offers **Restart**. Nothing
updates by itself.

### Pictures and PDF files

Drop a picture or a PDF into the box, paste one, or use **Attach file**. Each one shows as a chip that
you can remove. A picture goes to the model as the console sends it, with the same size limit (3.5 MB): a larger one is shrunk when it can be, with the system's tool on macOS or with Pillow (`pip install pillow`, optional) elsewhere, and its metadata such as a GPS position is left out of the shrunk copy;
a model that cannot see pictures gets the console's note instead. A PDF is read as text, marked as data.
Only what you drop or paste is read: a path written in a message does not attach a file.

### What the answer is doing

While an answer runs, a line above it says what is going on, for example "1 task running ·
1 program running · 0:42". Click it to see the plan's steps, each with what was done under it:
the files with their added and removed lines, the time, the result. Click an action to see its
output or its diff. The running step is open by itself until you close it. When the turn is
done, its work folds into one line, for example "Worked for 2:14 · 5 steps · 2 files · 12 tests
passed". "No test ran" is written when no test ran. Without a plan, the steps are formed from
what happened: looking around, changing files, running tests, checking.

### Reviewing a change in the window

Click a line number of a change, a new line or a removed one, and write what you want changed
there (also with the keyboard: Enter on the number, Escape to leave). Comments wait in the
changes column until you press **Send comments**; they then go to the conversation as one
request. Each comment is a request for the model, with its file, its line and the text of that
line as JSON. A comment stays open while its line and the lines around it are still there.

The parts of the last change carry **Take back file** and **Take back this part** in the diff
itself. A file that changed since the task is refused with the reason; take it back by hand
then. The same restore points as `/undo` are used.

When a task ends, its **Proof** card lists what was recorded: ✓ what was checked and holds,
! what was checked and needs a look (a test that fails, a new line no test reaches, a changed
test, a changed test that passes on the old code), and what was not checked. The cost has no
mark. Tests count by their last run, so a run that was repaired and then passed is ✓. The card
is kept with its conversation, and the command to run the tests yourself can be copied.

Earlier conversations of the folder are listed under the conversations. Opening one shows what
the user typed, its answers and its steps, and it goes on from there.

### A spec as a map

The spec window shows one row per requirement: its state in words and by a mark (proved, done,
working, open, changed, fails), its sentence, and, when opened, its tasks, the files it changed
(click one to see its diff on the right), its tests and its check with the input that failed.
Click a sentence to change it and save; the tasks finished with the old sentence then show as
changed, with **Redo these N**. Nothing starts by itself. Gaps found before the work are shown at
the top: **Take this sentence** writes it in, **Leave it** hides it for this window. Under
**Tasks**, tasks that can run side by side are listed under Together, the ones that wait for them
under Then.

New job has **Plan it first**: an idea and a name for the spec. The requirements are written
first, then the design and the tasks, each by a conversation whose change you approve. On the
Requirements and Design tabs, each passage takes a comment; **Send comments** sends them as one
request that changes those files only.

### Jobs in their own copy

A new job says where it runs: **In this folder**, or **In its own copy**. The copy is a Git
worktree that starts from the folder's last commit; the job has its own engine there, and it is
listed under its project with an "Own copy" note. Changes, comments, Undo, the proof and the page
view of that job work on the copy. The default is the copy when other work runs in the folder
and the folder is a Git repository. A folder that is not a repository says why it cannot have a
copy. Copies are found again after the window is closed and opened.

When copies have changes, the changes column has a **Bring together** card. Tick the copies,
then **Check**: the tests run once on the copies merged in order, which can take several
minutes, and the window stays usable meanwhile. The card says per copy whether it goes in
cleanly, which files conflict, which copies change the same files, and whether the tests pass.
**Bring in** puts the copies that go in into this folder as uncommitted changes; the Undo of the
folder takes them back. It is refused in words while a job of the folder or a chosen copy is at
work. For a conflict, **Let the job make it fit** sends the copy's job a request with the other
side's change as quoted data. **Remove copy** asks first and only removes a copy whose changes
are all in the folder already.

The window is drawn by [pywebview](https://pywebview.flowrl.com). The first time, Anka asks
whether to install it next to itself. On Linux it also needs GTK or Qt from your distribution.

## Working without you

```bash
anka queue add "Handle empty input in the parser and add a test"
anka queue add "Fix the date formatting bug in reports.py"
anka work --total-budget 10
```

`anka work` runs tasks one after another and exits when the queue is empty;
`--watch` keeps it waiting for more. It never asks, so it is stricter. A change
is applied only if:

- the project's tests ran and passed (`--allow-untested` lifts this for projects
  without tests);
- the original tests pass too if tests or their settings (such as `conftest.py`
  or `pyproject.toml`) were changed;
- no affected file was edited in the meantime;
- the task and total budgets were respected.

A task that has to change existing tests, such as renaming a function, needs
`--allow-test-changes`. Look at its diff afterwards: nothing else then notices weaker tests.

Tasks survive restarts. If a worker crashes, its task is retried once.

`anka queue add "..." --until "pytest tests/test_parser.py"` queues a task that
counts as done only when that command succeeds in the sandbox, as `anka run --until`
does. It cannot be combined with `--every`.

## Standing orders that start at login

`anka always` keeps orders running without an open terminal: a request at a time, every so often,
when something changes, or a plain command on a timer.

```bash
anka always add "Summarize open pull requests in NOTES.md" --every 2h
anka always add "Run the tests" --run "pytest -q" --at 09:00 --days mon-fri
anka always add "Tell me the result" --when "pr 12"
anka always add "Send the weekly note" --on 2026-01-05T09:00
anka always list
anka always log 1
anka always pause 1
anka always remove 1
```

In the console, say it in a sentence, such as "run the tests every morning at nine", or type
`/always add every 2h look for outdated packages`, `/always add at 09:00 mon-fri !pytest -q` (a
command, without a model) or `/always add on 2026-01-05T09:00 send the note`. Anka shows the order
and the most it may cost each time, and asks before it keeps it.

A `--run` command runs in the sandbox without a model. The model is woken only when the command
fails, and it gets the output as data. Three failures in a row pause the order and tell you once;
`anka always resume N` starts it again. A request runs as `anka work` runs a task: a copy of the
project, its tests, and a budget for each run (`--budget`). Its result waits for your word, as any
task does. Tasks that you queued for `anka work` are left alone.

`anka always run` is the program that runs the orders; it stops with Ctrl+C. `anka always on` makes a login item for your user (a LaunchAgent on macOS, a systemd user unit on
Linux, a task at logon on Windows). It shows the file or command first and asks. `anka always off`
removes exactly that item. The item holds no key; keys come from where Anka keeps them. A project
whose files you have not approved runs nothing, and you are told once.

Quiet hours hold back desktop notices, sounds and what would have been told, and say together what
waited when they are over. Set them in your own settings file: `quiet_hours: "22:00-08:00"`. A question
that blocks an open console is never held back. Times are the computer's own, so a clock change keeps
a daily time at its hour.

### Goal: work until a command succeeds

In the console, `/goal <command> -- <task>` sends requests until the command exits
with 0. `/goal <command> --` runs the command with no task of its own.

`/goal <aim>` takes the words without ` -- ` as a rough aim. The model turns it into one
sentence and one command; the command runs once in the sandbox and must fail now, and
then one yes starts the goal. A command that already passes, one that could not run, or
one that the danger rules refuse is never a goal. Without a project test command, a
sentence such as "keep at it until it works" goes the same way. After each turn the command runs on a copy of the project; otherwise its
last output becomes the next request. You type the goal yourself: the model cannot
set or change it.

The goal stops early when:

- the budget (`budget.max_usd_per_task`) is used up over the whole goal;
- ten turns have passed (the round limit);
- two turns in a row changed no file;
- you decline an approval, a hook refuses, or you press Esc.

If the work rewrote the script that the command runs (such as `sh check.sh`), a pass
does not count. `/goal` shows the state of the last goal, and `/goal clear` drops it.
A goal lasts for this console session only.

### Keeping the steps of a run

`anka run --trajectory steps.jsonl` writes what the run did, one step per JSON
line: the task, each message, each tool call and its result, the usage of each
request, the test results and the outcome. The file is private (0600), is never
written through a symbolic link, and has the keys and tokens Anka knows hidden.
It stops growing at 20 MB. An existing file is replaced only if it is an earlier
trajectory or empty; any other file is refused, so `--trajectory main.py` cannot
destroy your work. An interrupted run still records how it ended.

Set `unattended: trajectories: true` in your own settings to keep one file per
unattended task in the Anka folder (`trajectories/`); a project file cannot switch
this on. That folder keeps the newest 50 files and at most 200 MB: before a new
file is made, the oldest files beyond those limits are deleted. Only regular
files named the way Anka names them are ever deleted.

Read it with `anka inspect steps.jsonl`, `anka inspect steps.jsonl --step 7` for
one step in full, or `--json` for JSON lines. Such a file may come from anyone,
so control characters are removed from what is shown and damaged lines are reported and skipped.

The loop also stops early when the model is stuck. Results count: the same call
failing three times with the same error, ignoring numbers, or six times with any
error, and two calls taking turns, A, B, A, B, A, B, with the same results each
time, all with nothing changed in between. A change made by a command, such as
`sed`, counts as a change. Program tools (`start_program`, `read_program`,
`stop_program`) never count by themselves, so waiting for a server is not stopped.
The first sign only gets a note that names the call and another way to go on, such as
reading the file again; a different call that works clears it. A request that stops
still gets the checks of a normal end once, so you see what state the files are in. A
reply that says it will change files, with nothing changed and no question asked, gets
one reminder, and a reply cut off at the length limit is continued up to three times.

### Again and again

```bash
anka queue add "Run the tests and fix what fails" --every 03:00
anka work --watch
```

`--every` takes a time span (`6h`, `1d`, `1w`), a time (`03:00`), or days and a time
(`"mon,fri 03:00"`). Tasks are queued while `anka work --watch` runs. One that was
missed runs once, and never while the previous one is unfinished. In the console,
write `/queue every 1d <task>`. `anka queue list` shows them, `anka queue cancel <id>`
ends one.

### When the computer stops in the middle

If `anka work` is killed or the computer goes off, the task is taken again by the next
worker, at once when the worker's process has gone; a task is interrupted at most 20 times.
Before it runs again, whatever the killed run had already written is taken back, so a file
is never left half written and the change is never applied twice. `anka undo` still goes
back to the state before the task.

### What happened while you were away

`anka away` (or `/away` in the console) prints one short page about this project since your
last request in the console: first what waits for you (failed or cancelled tasks with the
reason, tasks waiting for a free model until a time, interrupted tasks, a question a running
conversation is waiting on), then the choices Anka made without you, then what finished with
its proof: which tests ran and passed or failed, the changed files, the cost. A test that
did not run is said so. Give a time to look further back: `anka away 3h`, `anka away yesterday`.
The page only reads; it changes nothing, except that a request in the console notes when you
were last here. When the console opens and something finished or waits, it says so in one line.

### From a GitHub issue to a pull request

```bash
anka issue 12
```

Anka reads the issue with the [GitHub CLI](https://cli.github.com), works on the
newest state of the default branch in a folder of its own, and opens a pull request
once the tests pass. Your checkout stays as it is. Only comments of the project's
maintainers count, and changes to workflows are refused, because those run with your
secrets.

To start it with a label, add `.github/workflows/anka.yml` to your project:

```yaml
name: Anka
on:
  issues:
    types: [labeled]
jobs:
  solve:
    if: github.event.label.name == 'anka'
    runs-on: ubuntu-latest
    permissions:
      contents: write
      issues: write
      pull-requests: write
    steps:
      - uses: actions/checkout@v5
      # Install what your tests need here.
      - uses: th3n3xtg3n3ration/anka-code@v0.38.0
        with:
          model: openrouter/free
        env:
          OPENROUTER_API_KEY: ${{ secrets.OPENROUTER_API_KEY }}
```

The action takes these inputs: `model` (required), `budget` (2 by default), `issue` (the
issue that started the workflow, by default), `pull-request` (a pull request to review
instead of an issue), and `options` (more flags for `anka issue`, such as
`--allow-test-changes`).

Allow GitHub Actions to create pull requests in the repository's settings. Whoever may
set labels can start it, so issues from strangers wait for you.

### When GitHub's checks fail

`anka ci`, or `/ci` in the console, reads the log of the failed GitHub Actions of your
branch with the GitHub CLI, looks for the cause in your project, and shows you a tested
change like `anka run` does. Nothing is pushed. If the project is not to blame, for example
because a download failed, Anka is told to change nothing and say so.

### Code hosts

`anka review --pr N` reads the pull request from the host of the project's `origin` remote.
GitHub uses the GitHub CLI, as before. A GitLab project (gitlab.com) reads and reviews its merge
request through the GitLab API, with the token in `GITLAB_TOKEN`. The host is compared by exact
name, after lower-casing and dropping a trailing dot; a user part or a look-alike name gets nothing.
A GitLab of your own is allowed only when you name it in `GITLAB_HOST` (for example
`GITLAB_HOST=gitlab.corp.test`); a project's own files cannot name it. Any other host that looks
like GitLab gets no request at all, and Anka says how to allow it. A redirect is refused. A Bitbucket Cloud repository reads and reviews its pull requests the same
way, with `BITBUCKET_TOKEN`. An Azure DevOps repository (dev.azure.com) does the same with `AZURE_DEVOPS_TOKEN`
(a personal access token; it is sent as Basic authentication, only to Azure).

### Reviewing a branch or a pull request

`anka review` reads the change and prints its findings: the file, the line, how severe it is,
the case in which it fails, and a suggestion. `--base main` compares this branch with `main`
(the default is the default branch of `origin`); `--pr 7` reviews pull request 7 from GitHub.
Only committed changes are reviewed. Nothing from the change is run: the reviewers can read and
search files, and nothing else.

The rules come from the base branch, not from the change: `.anka/checks/*.md` (each file is one
reviewer, and ends with `VERDICT: PASS` or `VERDICT: FAIL`) and the `## Review` section of
`AGENTS.md`. Without check files, one built-in review runs. A pull request cannot weaken its own
review. The exit code is 1 when a check fails or a finding is important.

`--comment` posts one review to the pull request, with only important findings. Those on a line
of the change become comments on that line; the others go into the summary. Nobody is
mentioned, the review never approves or requests changes, and a hidden marker keeps a second run
from repeating what was posted. `--json` prints everything, including minor findings.

`anka review --fix` repairs the important findings of this branch. The repair is the agent of
`anka run`: it works on a copy, its tests must pass, and you are asked before anything is
written. Untested changes are not applied unless you pass `--allow-untested` (and
`--allow-test-changes` for changes to existing tests). The findings reach the agent as data,
clipped and without secrets. The review and the repair share one `--budget`. Afterwards the
repaired change is reviewed once more, and the output says which findings are gone and which
remain. The exit code is 1 while an important finding remains.

`--fix` does not work with `--pr` or `--comment`, and it refuses when a file named by a finding
has uncommitted changes. `--json` adds a `fix` object, and each finding has a `fixed` flag.

### Scanning the whole project

`anka scan` (or "check the whole project for security problems" in the console) reads every text file of the project and reports what the rules find: shell commands
built from strings, SQL built from strings, unsafe deserialising, disabled certificate checks,
weak random values named as secrets, keys written into files, paths made from input, and open file
permissions. Each finding shows its severity, rule, file, line and the line itself, worst first.
Then the model reads each place with the function around it, one question per place, and says
whether it is real and why. A real place gets one test from the model, and only a failing test
with its marker proves it, as in `anka review`. `--no-model` keeps the rules alone, `--budget N`
(20 by default) is the most questions a scan asks, and a scan that stops keeps its judgements: the
next run judges only what is left. Proven findings come first. `--json` prints the list. The exit
code is 0 unless you ask for `--exit-code`. The state is kept in
the git directory after each file, so a scan that stops can go on, and a file that did not change
is not read again. The files are only read, never run.

### Merging a pull request

`anka merge 42`, `/merge 42`, or "merge pull request 42" merges pull request 42, and only that one. It reads the pull request from GitHub
first: it must be open, not a draft, approved, with every check passed and the branch clean. If
any of that is missing, it says which and merges nothing. Otherwise it asks once, showing the title, branch and target, and merges with the method the
repository allows (merge, squash or rebase; yours first) and `--match-head-commit`, so a branch that moved since it was read is refused. It never forces,
never uses an admin right, and never deletes a branch. An unattended run never merges.

### Reading a review in order

`anka review-guide` lists the files of this branch against `--base` in the order to read them:
a file that imports another changed file comes after it, so a definition is read before its use.
Relative imports count too, inside a package. JavaScript and TypeScript count only relative
imports such as `./lib`, with their usual extensions and `index` files. Other files come after the
code files, in path order. Each file shows `Seen` or `New`. In the console, `/guide` does the same,
and a sentence such as "walk me through the changes" starts it.

`anka review-guide --mark lib.py` (or `/guide mark lib.py`) remembers a file as seen. The memory is
kept in the git directory of the project (`git rev-parse --git-path`, so a worktree has its own),
not in the files, and a file that changes
after it was marked shows as `New` again. Outside a git repository the command says so and stops.

Each security finding (a check named `security`) is labelled `proven` or `guess`. The model
writes one test for it; the test runs in the sandbox on a copy of the project, and only a failing
assertion with the finding's marker proves it, and only when the test ran the finding's own line,
or the function that holds it (a small trace records this). A test that replaces what it checks or
writes files is refused. A finding in a file that is not Python stays a guess. A test that does not reach its assertion is retried
once with its error, then the finding stays a guess. Pull requests from others, and machines without
a sandbox, get guesses only: nothing is run. A guess never blocks anything.

### Reviewing pull requests in GitHub Actions

To have every pull request reviewed by itself, add `.github/workflows/anka-review.yml` to your
project. It uses the same action as the issue workflow above, with `pull-request` set:

```yaml
name: Anka review
on:
  pull_request:
    types: [opened, synchronize, reopened]
concurrency:
  group: anka-review-${{ github.event.pull_request.number }}
  cancel-in-progress: true
permissions:
  contents: read
  pull-requests: write
jobs:
  review:
    if: github.event.pull_request.head.repo.full_name == github.repository
    runs-on: ubuntu-latest
    timeout-minutes: 30
    steps:
      # The base branch is checked out, not the pull request: its code is only read, never run.
      - uses: actions/checkout@v7
        with:
          ref: ${{ github.event.pull_request.base.sha }}
          fetch-depth: 0
      - uses: th3n3xtg3n3ration/anka-code@v0.38.0
        with:
          pull-request: ${{ github.event.pull_request.number }}
          model: openrouter/free
          budget: "2"
        env:
          OPENROUTER_API_KEY: ${{ secrets.OPENROUTER_API_KEY }}
  fork:
    if: github.event.pull_request.head.repo.full_name != github.repository
    runs-on: ubuntu-latest
    permissions: {}
    steps:
      - run: |
          echo "::notice::Anka review is skipped: pull requests from forks get no secrets."
```

- The pull request's code is never run or installed in the job that holds the key. The
  reviewers read its files, as `anka review --pr` always does, and nothing from it runs.
- The workflow uses `pull_request`, not `pull_request_target`, so a pull request from a fork
  never reaches your key. Someone who may push branches to your repository can change the
  workflow there and use the key, as with every secret in GitHub Actions; give it a spending limit.
- Pull requests from forks get no secrets from GitHub, so the review job is skipped and the
  `fork` job says so. Nothing is worked around.
- The job can read the code and write comments, nothing else: `contents: read` and
  `pull-requests: write`. It never approves, requests changes, or merges.

To review only the pull requests that get a label, use this workflow instead; the label is
`anka-review`. It starts once, when the label is added, not from a comment:

```yaml
name: Anka review on label
on:
  pull_request:
    types: [labeled]
concurrency:
  group: anka-review-${{ github.event.pull_request.number }}
  cancel-in-progress: true
permissions:
  contents: read
  pull-requests: write
jobs:
  review:
    if: github.event.label.name == 'anka-review' && github.event.pull_request.head.repo.full_name == github.repository
    runs-on: ubuntu-latest
    timeout-minutes: 30
    steps:
      - uses: actions/checkout@v7
        with:
          ref: ${{ github.event.pull_request.base.sha }}
          fetch-depth: 0
      - uses: th3n3xtg3n3ration/anka-code@v0.38.0
        with:
          pull-request: ${{ github.event.pull_request.number }}
          model: openrouter/free
          budget: "2"
        env:
          OPENROUTER_API_KEY: ${{ secrets.OPENROUTER_API_KEY }}
```

Only the label named `anka-review` starts it; another label, or a pull request from a fork,
does nothing. The same rules as above hold: the base branch is read, and nothing is approved or merged.
- `budget` is the most USD one run may spend. A run over its budget stops with an error.
- A newer run for the same pull request cancels the older one. A run that finds the same
  problems again posts nothing new, because the comments it made carry a hidden marker.
- Anka is installed from the tag in `uses:`, a released version, never from the pull request.
  Use the release that has the `pull-request` input.
- If no model key is set, the job stops with an error that says so.
- The job fails when an important finding is found, as `anka review` does. Make it a required
  check only if you want that.

### Trying again

Set in `~/.anka/anka.yaml` how hard Anka should try:

```yaml
unattended:
  attempts: 3
  retry_model: claude-sonnet-5-6
  parallel: 2
```

- `attempts`: each try starts from the untouched project and is graded: a new test that
  fails on the old code and passes on the new one is proven, then tests that pass, then
  nothing to test, then failing. Anka stops at a proven try and otherwise delivers the best,
  the first of equal grade; the outcome says how many tries there were and why one was kept.
- `retry_model`: the model for every attempt after the first. A free model can try
  first, and a stronger one is only paid for when it is needed.
- `parallel`: how many queued tasks run at the same time.

`anka run` and `anka work` take `--attempts` and `--retry-model`, `anka work` also
takes `--parallel`, and `/work 3` works on three tasks at once. All attempts share
the budget of the task.

More tries pay when a first try is close but unproven, most of all with small local models,
because a try that is kept only when proven costs little more than a repair. Each try costs
as much as the first, so keep `attempts` at 1 for everyday work and use `anka bench --attempts`
to measure whether more tries solve more tasks.

### Several models at once

`anka run --race MODEL,MODEL[,MODEL] "task"` gives the same task to two or three models at
the same time. Each model works on its own copy, under the one budget, sandbox and approval
rules of the task. When all are done, the tests of each try are also run against the change
of every other try; a test that passes on most of the changes that were tried counts. The
try delivered is, of those that do not fail, the one most of the others' counted tests pass on,
then the one with the best grade, then the smaller change. Anka says why in one sentence and prints a table with each
model's grade, the tests of the others it passes, lines changed, cost and time; `--json`
gives the same table under `race`.

As soon as one try is proven and passes the tests of every other try that has finished,
the tries still running are stopped, so that they cost nothing more. A model that errors
does not stop the others; when every model errors, the budget or the error is reported.

`--race` cannot be combined with `--model`, `--attempts` or `--retry-model`, and only the
command line sets it: a project's `.anka.yaml` cannot choose the models of a race.
Each try is paid for, so a race costs about as much as its models together, less when
it stops early.

Parallel tasks each have their own copy and are applied one after the other. If
another task was applied in the meantime, the change is tested again together
with it. If the two do not fit, the later task starts again from the new state.

## Tests

Anka finds the tests of Python (pytest), npm, Go, Rust, Maven, RSpec, Rake, Swift packages,
and, on Linux, Gradle, or runs `make test`. For anything else, name the commands in `.anka.yaml`:

```yaml
validation:
  commands: ["php vendor/bin/phpunit"]
  timeout_seconds: 300
  max_repairs: 2
```

When a project's tests take 10 seconds or more, Anka first runs only those a change
affects: changed test files and those that import the changed Python modules, directly or
indirectly, or the changed Go packages. If they fail, the model learns about it at once and
repairs the change. A change still counts as passed only when all tests have passed.
Commands from your settings always run as they are.

Tests that need the network fail in the sandbox, so packages must have been downloaded
once: run `swift build` or `./gradlew test` yourself first, for example. Tests that talk to
a server of their own fail on macOS. That includes Gradle and `dotnet test`, also when you
name them under `validation.commands`. Swift packages on a Mac need Xcode, not only the
command line tools.

If Anka wrote or changed tests along with the code, it also runs them on the old
code. Tests that pass there too do not show that the change works, so the model
is asked once to improve them. `anka run --json` reports the result as
`tests_prove_change`.

For Python, JavaScript, and Go, Anka also follows which new lines the tests run, including
those that run in Python and Node programs the tests start. Lines that
no test runs are shown to you, such as `calc.py:12-14`. If the change came with tests, the model is asked once to cover them.
`anka run --json` reports them as `untested_lines`; `null` means unknown, for example
because the tests take longer than 20 seconds or a coverage tool of the project was at
work. Files that could not be followed are left out, such as JavaScript that was compiled
for the tests or never loaded. Lines in which only a name changed are left out.

That a line ran does not mean that its result was checked. If a change came with tests, Anka
therefore also turns limits in the new lines the other way in a copy: `<` becomes `<=`, `and`
becomes `or`, and `count or 1` treats 0 as a number. If all tests still pass, nobody has
decided which is right, so the model is asked once to think about that case, fix the code if
it is wrong, and add a test if it matters. This is done for Python, JavaScript, TypeScript,
and Go when the tests take 5 seconds or less, with at most 6 tries and 30 seconds or so.

For an additional check of the change itself, turn on the second look, or use
`anka run --second-look` for one task:

```yaml
validation:
  second_look: true
```

The model then describes the patch without knowing your request, compares that
description with the request, and revises the change if something is missing. This
takes at least two more requests per change.

For Python, Anka also checks what the change *did*. While the tests run on the new code, it
records the calls of the changed functions and methods that the tests make, with their
arguments where these are plain data (numbers, text, lists, dicts, sets, dates, dataclasses).
From those it makes more calls: neighbouring numbers, empty and repeated values, a key used
twice, longer sequences of method calls on one object, a returned list changed and read
again, and functions no test reaches whose arguments were seen under the same names. Each
call runs in the sandbox on a copy with the old code and on one with the new code, each from
a fresh import. A difference counts only if the old code gives the same answer twice, so
results that are random or depend on the time are skipped, and a call that does not end is
stopped after a second. Up to five differences are shown, each made as small as it can be:

```
Behaviour changed for 1 kind of calls: index.range(1,1): ['a'] -> ['a', 'a']
```

If the change came with tests, the model is asked once whether each difference is wanted. If
it is not, the model fixes the change. A change without tests of its own is only reported to
you, as untested lines are. `anka run --json` reports the differences as `behaviour`. Values
that look like keys or passwords are hidden. The calls take about 10 seconds at most, and
confirming and shrinking a difference a few seconds more. Turn it off with:

```yaml
validation:
  behaviour: false
```

## Examples from the request

When a change passes its tests, Anka turns each statement of your request into a small test that
quotes the words it checks, and runs every test on the old and the new code. An example that
passes on the new code is counted: "3 cases from your request tried". An example that fails on the
new code is run once more; if it fails again, the model is asked once, and it decides whether its
code or the example is wrong. The examples are written by one request to the model, which sees the
request and the old files, not the change.

The check runs for a request that asks for a change, when the change touches Python, JavaScript or
Go and is up to 400 lines, and the project's tests take up to 20 seconds. It does not run for a
question, without a sandbox, with the free models, or when most of the budget is spent.
Its request counts in the budget. `anka run --json` reports the counts and the failing examples as
`examples`. It is off by default. Turn it on with this key in your own file (not in the project's
`.anka.yaml`, which cannot switch it on):

```yaml
validation:
  examples: false
```

## Formatters

Name a command per kind of file in `.anka.yaml`, and Anka runs it on the files it
changed, before the tests:

```yaml
format:
  "*.py": ruff format {files}
  "*.js, *.ts": npx prettier --write {files}
```

Formatters run in the sandbox. While Anka asks before edits, it also asks before
the first use of one.

## Linters and type checkers

`lint` works like `format`, but the commands only look:

```yaml
lint:
  "*.py": ruff check {files}
  "*.ts, *.tsx": npx tsc --noEmit #
```

They run before the tests, in the sandbox and on a copy. Problems go back to the
model, but only those that its change brought in. Without `{files}`, the changed
files are added at the end; the `#` above keeps them away from a tool that checks
the whole project.

Without a `lint` setting, Anka runs the type checker the project already uses, if it
finds one, once the model is done with a request: pyright or mypy (from their config files), `tsc` from the project's own
`node_modules`, or `go vet` in a Go module. Each checks the whole project, gets 20
seconds, and is left out for the rest of the session if it takes longer. Set
`lint: false` to turn these checks off.

## Language servers

If a language server is installed for a language the project uses, Anka asks it about
the code: `code_lookup` finds where a name is defined, where it is used, its type and
docs, or the functions of a file. After a change, the errors that the server reports
and the change brought in are passed on, but only where no linter or type checker has
already reported something. Servers that Anka knows: `pyright-langserver` (or
`basedpyright-langserver`, or `pylsp`), `typescript-language-server`, the server in TypeScript 7
(`tsc`), `gopls`, `rust-analyzer`, and `clangd`. The files that use a changed one are checked too. Anka never installs one, and a program inside the project
folder is not taken for a server. A server runs in the same sandbox as the linters, and
one that fails or hangs is left out for the rest of the session.

In `~/.anka/anka.yaml` you can switch one off, or add your own:

```yaml
lsp:
  python: false
  mylang:
    command: my-language-server --stdio
    extensions: [".ml"]
```

A project's own `.anka.yaml` cannot name a program here.

## Hooks

Your own commands around the work, set in `~/.anka/anka.yaml`:

```yaml
hooks:
  before_tool:
    "run_command": ~/.anka/guard.sh
  after_tool:
    "edit_file, write_file": ~/.anka/log-change.sh
  done:
    - osascript -e 'display notification "Anka is done"'
  session_start:
    - ~/.anka/on-start.sh
```

Each hook reads a JSON object from its standard input. It holds `event`,
`project`, and for tools `tool`, `arguments`, `mode`, and after them `failed`; for
`done` it holds `status`, `changed`, and `text`. The other events hold these fields:
`session_start` holds `resumed`, `prompt` holds `mode` and `text`, `needs_input`
holds `mode`, `kind`, and `title`, and `compact` holds `trigger`. `session_end` holds only
`project`; `helper_start` and `helper_end` hold `helper`, and `helper_end` also `status`
(`done` or `failed`); `file_changed` holds `path`, relative to the project, and `kind`
(`created`, `edited` or `deleted`). It never holds the file's content.

- `before_tool`: exit code 0 lets the call happen. Anything else stops it, also when
  the hook is broken or takes longer than 60 seconds, and the model reads what the hook printed.
  A hook may print `{"input": {...}}` instead: the call then runs with that input, through the same
  checks as the model's own input, and the console says it was changed. It cannot change the tool.
- `after_tool`: with an exit code other than 0, the model reads what the hook printed.
- `done` runs after each request in the console, and after each task of `anka run`,
  `anka work`, and the API.
- `session_start` runs when a conversation starts; `resumed` tells whether it goes on
  from earlier messages.
- `prompt` runs for each request that is sent to the model.
- `needs_input` runs when Anka waits for you, such as for an approval or an answer.
- `compact` runs when a conversation is summarized, by `/compact` or to make room.
- `session_end` runs when the console closes. The hooks run together and get five seconds at most.
- `helper_start` and `helper_end` run when a helper of the console starts and ends a task.
- `file_changed` runs after Anka changes a file. Its answer is not used, and a hook that waits
  holds the work for as long as it takes, up to 60 seconds.
- `permission` runs for each question Anka asks you (an edit, a command, a fetch, a search). It gets
  `kind`, `title`, `detail`, and `needs_user`, and answers `{"decision": "allow"}` or `{"decision": "deny", "reason": "..."}`.
  A hook may allow only what you need not answer: never a deletion, a command outside the sandbox,
  a program, or a tool of another program. A broken hook leaves the question to you.

Hooks of the console are listed and switched with `/hooks`: `/hooks` lists them with a number,
`/hooks off 2` or `/hooks off done` switches one off, and `/hooks on 2` switches it on again.
The switch is kept in your own `anka.yaml` under `hooks.disabled`, after a yes. `/hooks new WHAT`
has the model write one hook from your words as one JSON object with `event`, `tool` (only for
`before_tool` and `after_tool`) and `command`. Anka shows the event and the exact command and
saves it to your settings only after a yes; it never runs the command to try it. Hooks come only
from your own settings: a project cannot add one.

### Keys, the status line and reply styles

The quiet line under the box shows the permission mode (Ask permission, Accept edits
automatically, Plan mode; ⇧Tab changes it) on the left and the model on the right. Your own
`status_line:` replaces it.

`/keys` lists the keys of the console and whether each one is your setting or the default.
Set your own under `keys:` in your `anka.yaml`, one action and key per line, for example
`newline: ctrl+k`. The actions are `newline`, `search`, `editor`, `details`, `paste_image`,
`draft`, `clear`, and `stop` (an extra key besides Esc). A key is Ctrl with a letter;
Ctrl+M, Ctrl+I and Ctrl+H are Enter, Tab and Backspace for a terminal, so they are not free.
Esc and Ctrl+C always stop Anka. A key that cannot be used, or is used twice, is told once at start,
and the default stays. Keys are read at start, so a change takes effect with the next start.
A project cannot choose keys.

`/statusline` picks from a menu what stands at the right of the line under the box: model, Git
branch, cost, context. The mode at the left always stays. It is kept in `status_line:` after a yes.
Without that setting, the line stays as it is.

`/style short`, `/style explain`, and `/style teach` change how answers are worded: short answers
first, explanations of the main choice, or small steps with one question. `/style off` turns it
off. A name of your own is a file `styles/NAME.md` in your Anka folder, at most 2,000 characters.
A style is added last to the instructions of the model and changes only the wording: it never
changes tools, rights, or checks. The setting is `style:`.

Names of tools can hold `*`, and several are separated by commas. Hooks run
outside the sandbox with your access, but without your model keys. They apply to
unattended tasks as well, where `project` is the copy during the work.

## Models and keys

`anka login` keeps a key in the operating system's keyring, if there is one, and in
`~/.anka/credentials.json` with `0600` permissions, which commands cannot read. These
environment variables take precedence: `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`,
`OPENROUTER_API_KEY`, `DEEPSEEK_API_KEY`, `GEMINI_API_KEY`, `OLLAMA_HOST`.

`/model` chooses a model for all later sessions; `ANKA_MODEL` and `--model`
override it. Without a choice, Anka uses the first configured provider, then the
most recently updated Ollama model.

How well Anka works depends on the model; free ones vary a lot, and have daily limits.
Name models that take over when the chosen one does not answer or its limit is used up,
in `~/.anka/anka.yaml`:

```yaml
fallback_models: [deepseek-v3, "qwen3:8b"]
```

Anka tells you when that happens, and returns to your model later. A substitute may cost
money even if your model is free, so name only what you are willing to pay for. A local
model is never replaced by one in the cloud. Without this setting, only `openrouter/free`
has a substitute: a local model, if there is one.

A local model with a window of 40,000 tokens or fewer is offered the tools most work needs. Delete, rename, web fetch and asking you are offered when the request calls for them, and a tool that is not offered still runs when the model names it. The first message of a request lists up to 12 definitions whose names its words use, as hints to check.

### Free models

`openrouter/free` is the free model of Anka. Other free sources can take over from it when
its daily limit is used up, in the order below, if you agreed to them. Each source needs
its own key, set with `anka login --provider <name>`; login asks once whether that key may be
used for free work, and a no or no answer keeps it out.

| Source | Key | Its free models | Daily limit comes back |
| --- | --- | --- | --- |
| OpenRouter | `openrouter` | `openrouter/free` (always first, when its key is set) | 00:00 UTC |
| Google Gemini | `gemini` | `gemini-3.8-flash`, `gemini-3.6-flash` | midnight Pacific |
| Groq | `groq` | `openai/gpt-oss-120b`, `qwen/qwen3.8-27b` | not stated; 30 minutes is assumed |
| Z.ai | `zai` | `glm-4.7-flash` | not stated; 30 minutes is assumed |
| Cloudflare Workers AI | `cloudflare`, and the account id login asks for | `@cf/openai/gpt-oss-120b` | 00:00 UTC |

These limits were read on 26 December 2026 and can change; the table is in
`anka/gateway/free.py`. Google uses free requests to improve its products. Groq's free
plan is small per minute, so a request too large for it goes to the next source. Anka cannot see
which plan a key belongs to: agree only with a key of a free plan, or it may cost money.

A model whose limit is used up rests until the time the provider gives, or the table's
time, and that is remembered in `~/.anka/free_rest.json` (no keys in it). Only the models
of the table are ever used as free; a model you named yourself is never replaced by another
provider. Projects cannot choose these sources.

A limit per minute rests a model only for that minute. When a source takes over, the console says so in one line, such as "OpenRouter's free requests
are used up until 03:00. Going on with Google Gemini, also free." When every agreed source
rests, the console waits until the first one comes back, and Esc stops the wait. An unattended
task waits too, up to `unattended.wait_for_free_hours` (12 by default; 0 means it does not wait);
a queued task shows "waits for free requests until 03:00" in `/queue`.

With `unattended.ask` set to `park`, an unattended task that meets a command outside the sandbox waits for you instead of being refused: `anka queue answer <id> yes` allows that one action, `no` cancels the task. The default, `refuse`, goes on without it and says so.

`/model` lists "Free models, one after another" as one choice, and `/model free` picks it;
`/status` and `anka doctor` say which source works now. A source without a key is not used:
`/model free` says where to get one and asks whether to open that site. `/login` asks for the
key, hidden. `anka bench --model free` names the model that answered each task.

### A model for some jobs

Some jobs may take a model of their own, in `~/.anka/anka.yaml`:

```yaml
models:
  plan: claude-opus-5-6     # requests in plan mode
  subagents: claude-haiku-5-5  # delegate, research, ask_agent without a model of their own
  review: claude-opus-5-6   # /review and `anka review`
  write: claude-sonnet-5-6  # turns that may change files (not plan, review or research)
  summary: claude-haiku-5-5 # /compact and a long conversation being summarized
```

A named helper of `.anka/agents` may say what kind of step it does with `kind: review` (plan, write, review or subagents). That only picks the model of that kind from your settings; a file cannot name a model, provider or address. A model set in your own agents folder still wins.

A job without a setting uses the current model. `--model` applies to all jobs of that run, so
it wins over these. `/model` changes the current model only, and lists the jobs that have
their own. A model that is unknown, or whose key is missing, stops the work before
anything is sent, and the message names the job. Costs are counted for the model that
answered each request.

### Which model is good enough?

`anka bench` lets models do small tasks, such as finding the cause of a crash,
renaming a function everywhere, and writing tests, and checks the results with tests
they never see:

```bash
anka bench --model openrouter/free --model qwen3:8b --rounds 3
```

It shows how many tasks each model solved, and the time, tokens, and cost. Models
vary from run to run, so use `--rounds` before you rely on small differences.
`--level hard` runs the 24 harder tasks instead: a parser, a race condition, a data
migration, a SQL report, and tasks in Go, JavaScript and shell, which need `go`, `npm`
and `bash`. A task whose program is missing is left out; `--level all` runs all 30.
`--second-look` shows what that setting is worth with your model. `--budget` limits what
one task may cost, `--task` picks single ones, and `--json` prints everything for further
use. The tasks run in temporary folders without your hooks and new attempts.

To compare Anka with another agent, let it do the same tasks. `{request}` stands for the
task:

```bash
anka bench --model openrouter/free --agent 'opencode run -m opencode/big-pickle {request}'
```

For a fair result, give both the same model. The other agent runs with your settings and
rights, outside Anka's sandbox, so name only programs you trust. Its tokens and cost are
unknown to Anka. With `--agent` alone, Anka itself does not take part.

### What it cost

`anka usage` shows what the last 30 days used, per day and per model, and the share of the
current project; `--days 7` changes the period and `--json` prints the numbers for scripts.
It counts every finished request since version 0.18. Costs are worked out from list prices
unless the provider reports them, so the invoice may differ; for models without a known
list price only the tokens are certain. `–` means that a cost is not
known, and `+` that a sum contains such requests. Your own model servers count as free
unless you set prices.

The numbers stay on your computer in `~/.anka/usage`, one file per month: time, project
folder, model, tokens, and cost, never requests or code. Files older than 14 months are
deleted; you can delete the folder at any time.

## PDF files

Name a PDF file in your request, such as `@spec.pdf` or a path outside the project, and
its text comes along, up to about 60,000 characters. Anka reads longer ones page by page
if they are in the project. Scanned pages without text cannot be read.

## Word, Excel, PowerPoint and notebooks

Name a `.docx`, `.xlsx` or `.pptx` file in your request, as with a PDF, and its text comes
along: Word headings, lists and tables; per Excel sheet the cells with their addresses and
formulas; per PowerPoint slide the title, the text and the notes. Office files are read only:
Anka says so when asked to change one. In Anka Desktop you can drop them on the box.

A Jupyter notebook (`.ipynb`) is read as its cells, with numbers, sources and short text outputs,
and changed there: Anka edits a cell, or adds new ones after it. You see the cells in the diff, not
the JSON. A changed code cell loses its outputs, which the diff shows as well, and the rest of the
file stays as it was. Undo works as for any file.

## Pictures

Show Anka a screenshot of a bug or a design:

- `@shot.png` or `@"My Shot.png"` mentions a picture in the project,
- a picture dropped into the terminal is attached from wherever it is,
- `Ctrl+V` attaches the picture in the clipboard (Linux needs `wl-paste` or `xclip`),
- `anka run "Fix this layout" --image shot.png` does the same in scripts.

The model has to support pictures; Anka says so when it does not.

## Looking at a web page

When a project has web pages and Chrome, Chromium or Edge is installed, Anka can open a page
itself and look at it: its title, the errors and warnings of its console, scripts that fail,
files and addresses that do not load, parts that are wider than the window, and a picture.
The model does this after it changes a page; you need not ask.

- Pages of the project (`.html`, `.htm`, `.xhtml`, `.svg`) are opened in place. The page may
  read the project's other files, but not secrets, hidden files, or files outside the project.
- An address on this computer (`localhost`, `127.0.0.1`, `[::1]`) is asked for once, as a web
  page is; `/permissions` takes it back. Unattended runs use one only if you allowed it, and
  they open the project's copy.
- A page from a file reaches no address at all, and a page from an address only that same host
  and port: neither the internet nor other services of this computer. Blocked requests are listed in what the model sees.
- The browser runs headless, with a new empty profile that is deleted afterwards, and its
  sandbox stays on. It is stopped after 30 seconds at most.
- The first of Chrome, Chromium and Edge that is found is used. To choose another, name its
  file in your global settings (`anka.yaml`, never a project file):

```yaml
browser: /Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge
```

Text from the page is data: it is labelled so, and cut to a few hundred characters per item.

### Using a site

When a request says to open a site and read it, click or type on it, the model gets one tool,
`browse`. It works the way a person does: open an address, read the page as text with a number
in front of each thing to use, click or type by that number, go back, or take a picture. Each
step shows the page again, with new numbers.

- A site on the internet is asked about once, by name: "this time", "always this site", or "no".
  Only a site you allowed is loaded; a link or redirect to another site is not loaded, and the
  model is told which address it was. It must ask for that address with `open`, and you are asked.
- A page of the project, or of this computer, needs no question to look at, as before.
- Plain `http://` addresses do not load yet; `https://` addresses do.
- A click that may send, buy, pay, delete, upload, download or sign in is asked about every time,
  also in the freest mode, in English and in the eleven languages Anka speaks. So is a button of a
  form on a site, and a click on something without a name. Plan and review modes only read.
  Unattended runs click only what cannot send, buy or delete, and never type into a site.
- A site's own scripts, pictures and styles may come from other public hosts; they load through
  Anka's own proxy, which checks every name's address and refuses any address on this computer or
  a private network. Opening another site as the page is held, and a form that sends is asked
  about before its click. Enter in a search box is not asked about; Enter in another form is.
- Text typed into a site must be words you wrote in this conversation. Any other text is asked
  about with the site's name and the whole text. A saved secret, or something shaped like a key,
  is never typed into a site.
- Anka never types a password, a code or a card number, and does not upload files. A page that
  wants a sign-in is left to you: sign in yourself in your own browser.
- The browser is Anka's own, headless and new: no cookies, passwords or history of yours. It stays
  open between the requests of one conversation, so "now open the second one" works. It is closed
  after fifteen minutes without a step, by Esc, by `/clear`, and when the console ends. After an
  idle close, the next step opens the last address again and says so.
- The browser tool is offered only for a request that asks for it, and then the older page tools
  (`look_at_page`, `use_page`) are left out of the model's list.

### Showing Anka an element of a page

Say which part you mean, not only which page. In the console, name the page, a CSS selector and
an optional note; put the selector in quotes if it has spaces:

```text
/point index.html "button.save" the label is cut off on phones
```

Anka opens the page in the same browser and describes the element: its tag, id, classes, a little
of its text, its box in pixels, and a selector that matches it alone. It also lists the lines of
the project that name it. Your next message carries all of this, with a picture of the page, as
data and not as instructions. It goes once. `/point again` then tells what changed since: the
element's new box, new errors on the page, and other elements that moved or changed size though
you did not ask for that. Elements that moved by the same amount are told in one line. If
something is wrong after the change, the new picture and what changed go with your next message. Passwords and fields are never read, and secrets are masked.

In Anka Desktop, the **…** menu has a Page item: type a page's address (or the file of the
project) and show it, click the part you mean, and the element is marked and goes with your next
message. "Check again" shows the picture before and after side by side, with the box in both.
After a message that changed files, the Page view looks again by itself. The picture can be moved
with the arrow keys (Shift for bigger steps) and marked with Enter.

The same address rules apply: a project page, or an address on this computer. Where the model
asks for it in plain words, the console shows the command and asks first.

## Using a web page

Anka can also play through a page: open it, click, type, choose a menu entry, press a key, wait
for text, check what is there, and take a picture. The model does this in one call with a short
list of at most 15 steps. Each step names an element as a person would, by its visible text, its
label, its placeholder or its role; a CSS selector is only the last resort. When several match,
the answer lists them with numbers, and the next try says which one with `nth`.

- The same pages and addresses as for looking at a page: project files and addresses on this
  computer. Downloads and uploads are refused, dialogs are answered with OK and reported, and
  a password field is typed into only on an address on this computer, with a value the model made
  up. The value of a password field is never read.
- Clicks, typing and key presses are real mouse and keyboard events. The element is brought into
  view first, and a step is refused, with what covers it, when another element is on top of it.
- After a step the page is given time to finish: its requests, and its changes, until it has been
  still for a moment, at most five seconds.
- Plan and review modes only look. Unattended runs do not click or type. In the asking mode Anka
  asks once per page and conversation before the first step that acts on an address on this
  computer; in auto mode it does not ask.
- After a change to a web page, when the request says what happens when someone acts on it, such
  as "when I click Save, the word Saved appears", Anka asks the model once to play that through.

To keep a run as a test, say so: "keep this as a test" makes the model pass a name. Or run
`anka play save NAME` after a page run, which keeps the last one. Keeping a test is a change of the
turn: you see it, approve it by the mode you are in, and `/undo` takes it back. The test is a plain
JSON file in `.anka/plays`, and you can read and change it. A value typed into a password field is
not written there: the file says `"secret": true`, and the value comes from the `ANKA_PLAY_PASSWORD`
variable. Without it the test is shown as `not run: needs a password`. Then:

```text
anka play            runs every kept test again, with no model
anka play signup     runs one of them
```

At the end of a turn that changed a web page, the kept tests of the project run once by themselves.
A test that fails goes back to the model. The proof lines of the turn say how each one came out,
and an unattended run lists them in its JSON as `kept_tests`:

- A test saved on this computer runs at once. A test that came with a copy of the project, from
  Git for example, waits until you run `anka play` once in that project.
- A test whose page is on this computer runs only while a server that Anka started in this
  conversation is running. Otherwise it is shown as `not run: no server`.
- A test whose page is on another address is never run.
- Each test can open only the project's pages and addresses on this computer. A redirect or a
  link to anything else is refused, and the page is told so.
- A test is trusted as it was when you ran it by hand or kept it. If someone changes its file
  afterwards, it waits until you run `anka play` again.
- A failing step stops the run; the steps after it are shown as `not tried`, and the test fails.
- The last page run of a project is remembered in your Anka folder, not in the project.

Each step is one line, `ok` or `FAIL`. The exit code is 0 when all tests pass and 1 when one does
not. The picture of the first failing step is written to the Anka folder, in `plays`.

## Web search

Anka can look things up while it works. Without any setup it searches Stack
Overflow. To search the whole web, add a key with `/login brave` or
`/login tavily`, or name your own SearXNG server in `~/.anka/anka.yaml`:

```yaml
search:
  url: http://localhost:8080     # its JSON format must be enabled
  # engine: tavily               # picks one if several are set up
```

## Your own model server

Any server that speaks the OpenAI chat protocol works. Add it to
`~/.anka/anka.yaml`:

```yaml
endpoints:
  lmstudio:
    url: http://localhost:1234/v1
    context_window: 32000            # the default; in tokens
  groq:
    url: https://api.groq.com/openai/v1
    api_key_env: GROQ_API_KEY        # the variable that holds the key
    input_usd_per_million: 0.59      # optional; counts towards the budget
    output_usd_per_million: 0.79
```

Its models appear in `/model` as `lmstudio/<model>`. If the server does not list
them, name them with `models: [...]`. Another provider never takes over for such a
server.

Gateways that want their own header or query, such as Azure OpenAI, take
`headers` and `query`. A value written as `${NAME}` is read from the environment,
so the secret need not be in the file:

```yaml
endpoints:
  azure:
    url: https://myresource.openai.azure.com/openai/deployments/gpt
    headers: {api-key: "${AZURE_OPENAI_KEY}"}
    query: {api-version: "2024-06-01"}
```

These settings come from `~/.anka/anka.yaml` only. They are never shown in
errors, and they are not sent on when a server redirects to another host.

### Models that write their calls as text

Some models write a tool call in their reply instead of sending it: as JSON, in a
`json` block, or in the `<function=...>` or `[TOOL_CALLS]` forms. Anka runs such a call
when it is the end of the reply, names a tool on offer, and is not shown as an example.
It goes through the same approvals as any other call. Names such as `cat` or `bash`
are taken for the tool that does the same, when that tool is on offer.

## MCP servers

MCP servers give Anka further tools, such as a database or an issue tracker.

### Your own cloud: Lagari Core

Say "connect to Lagari", or type `/mcp add lagari`. Anka starts `lagari mcp`, the server that comes
with Lagari Core on this computer. Make a token for it once, and put it in your shell as
`LAGARI_TOKEN`; Anka keeps only the name of the variable:

```bash
lagari token create anka --role planner --agent
```

Then ask in your own words: "what runs in the project shop?", "why did the web service stop?", "add
a database to shop". Reading runs without a question. To change something, Anka checks the file and
saves a plan, and you approve the plan in Lagari: a token of an agent can never approve or apply one.
`LAGARI_API_PORT` names the port when it is not the usual one.

### Adding a server

In the console, a plain sentence or a pasted line adds one. `/mcp add` reads a command
(`npx -y @modelcontextprotocol/server-filesystem ~/docs`), an address
(`https://mcp.example.com/mcp`), the JSON block a server's guide prints, or a
`claude mcp add` or `codex mcp add` line. Anka shows what it will keep and that the
program starts with your rights, with the look-alike warnings for packages, and asks
before it writes anything. After a yes it adds only the server's own lines to
`~/.anka/anka.yaml`, where your comments stay, and starts only that server. The name comes from the command, or
`--as NAME` sets it: `/mcp add --as docs https://example.com/mcp`.

A value that looks like a key is never written into the file. Put the key in your
environment and write the name of the variable: `--env TOKEN=${DOCS_TOKEN}`. A key in the
pasted text is refused, and the text is not sent to the model.

`/mcp list` shows well-known servers, made by others, with what each one needs, such as
`filesystem` (the folders after its name), `fetch`, `git`, `playwright`, `context7`, or
`github` (a token in the variable `GITHUB_TOKEN`). `/mcp remove NAME` asks first and then stops the server's tools.

A server can ask you something during a call, such as your name or a choice. Anka shows
who asks and the text the server sends, then the fields one after the other. You can say
no or cancel. A server asking for a password or a token is refused without a question. In
an unattended run nobody answers, so the question is declined.

Servers are written by hand in `~/.anka/anka.yaml` as well:

```yaml
mcp_servers:
  issues:
    command: npx
    args: ["-y", "some-mcp-server"]
    env:
      TOKEN: ${ISSUES_TOKEN}         # taken from your environment
```

A server on the network has an address instead:

```yaml
mcp_servers:
  docs:
    url: https://example.com/mcp
    headers:
      Authorization: Bearer ${DOCS_TOKEN}
```

Many servers let you sign in instead of using a fixed token. Leave out `headers` and run
`anka mcp login docs` in a terminal: your browser opens, and Anka keeps the sign-in in
`~/.anka/mcp-sign-ins`, readable only by you, and renews it by itself. In an open console,
`/mcp restart` starts using it. `anka mcp logout docs` forgets it on this computer. Anka
never opens the browser for this by itself.

If the sign-in service does not register programs by itself, register Anka there and add
`client_id` and, if you were given one, `client_secret: ${DOCS_SECRET}`. As the redirect
address, enter `http://127.0.0.1/callback`; Anka uses a different port each time, which the
service has to allow.

`enabled: false` keeps a server in the file without starting it. They start with your
first request. `/mcp` shows them and their tools, and
`/mcp restart` starts them again. They are outside the sandbox, so Anka asks
before using a tool until you allow it for this project.

Each server can narrow and speed up its use:

```yaml
mcp_servers:
  issues:
    command: npx
    args: ["-y", "some-mcp-server"]
    tools:
      except: ["delete_issue"]     # or only: [list_issues, get_issue]
    approve: read-only             # tools that say they only read run without asking
    reads: [get_issue]             # these only read too, though the server does not say it
    start_seconds: 60
    call_seconds: 300
```

Pictures a tool returns (up to three per result) go to the model with the next step; a
result that is too large or not a picture is left out and says so. Servers that
send `notifications/tools/list_changed` get their tools listed again.

A server that declares prompts shows each one as a console command, `/mcp:server:prompt`,
listed in `/help` and in completion once the servers have started. Give its arguments as
`name=value` pairs, with quotes for spaces (`/mcp:issues:triage topic="login bug"`), or as
plain text when the prompt has one argument. Anka names the arguments that are missing. Before
the text goes to the model, the first lines of it are shown, marked as the server's data.
The text is sent as your request, but it cannot run another command, attach a file, or
expand a resource: `@path`, `!command` and `/command` in it stay plain text.

A server that declares resources lets you put one into a request as `@server:uri`, with
completion for the listed ones. The text is labelled as the server's data and is cut at
16,000 characters; a file of the project with that name wins. The model gets no tool to read
resources. Prompts and resources are only for requests you type in the console, not for
`anka run`, `anka work` or the API.

With many servers, their tools would cost tokens in every request. When the tools of all
servers together come to more than about 3,000 tokens, the model gets one tool, `find_tools`,
instead of all of them. It names the servers and their tools, and the model searches by words
for what it needs. The tools it finds are sent in full from the next request on, for the rest
of that conversation; a new conversation starts with none. A tool that was not sent yet does
not run: the model gets its schema and calls it again. Tools that a deny rule or the
`tools: except` setting keep out are never found, and asking for approval works as above.
Smaller sets are sent as before.

`anka run` and `anka work` use a server only when you name it, in your own
`anka.yaml` under `unattended: mcp_servers: [issues]` or with `anka run --mcp issues`.
Then a tool that says it only reads runs without a question. Any other tool runs only if
you allowed it for this project, and a deny rule always wins. A server that did not start
is listed in `mcp_problems` of the `--json` result.

## Two consoles on one project

`anka --worktree` (or `-w`) starts the console in a new Git worktree: its own folder and its
own branch `anka/NAME`, made from the commit the main folder is on now. Two consoles can then
change the same repository without touching each other's files. Without a name, Anka makes
one, such as `calm-otter-3f2a`. Starting with the same name again goes back to that worktree.

The console says first which branch it works on and from which commit. Uncommitted changes of
the main folder are not in the worktree. Each worktree folder is kept in your data folder
(`$XDG_DATA_HOME/anka/worktrees`, `%LOCALAPPDATA%\anka\worktrees` on Windows), never inside
the repository.

When the console ends, a worktree where nothing changed and nothing was committed is removed.
Otherwise it is kept, and the console prints its branch, its folder, `anka --worktree NAME` to
go on, and `git merge` to bring the work in. Uncommitted and ignored files count as work, so
a worktree with a build folder or a local `.env` is kept; caches such as `__pycache__` do not.

- Commits: `/commit` and `git` commits from the console land on the worktree's branch. Git
  writes to the main repository, so a commit asks for full access, as in the main folder.
- Settings: `.anka.yaml` is read from the worktree, so an uncommitted one in the main folder
  is not used there. Permissions you granted ("always allow") and conversations belong to one
  folder: a worktree asks again, and `/resume` in the main folder does not list its
  conversations.
- Restore points (`/undo`) are kept per folder.
- `/undo N` takes back an earlier request and keeps the later ones. It merges each file; when a later request changed the same lines, it refuses and writes nothing, and says which lines and request. The take back is itself a restore point, so the next `/undo` brings it back.
- `anka worktree list` shows the worktrees made for this project. `anka worktree remove NAME`
  removes one only when it has no uncommitted or ignored files and its commits are merged
  into the main folder's branch. It asks first. It only touches worktrees Anka made.

### Bringing copies together

`anka worktree together [NAME...]` tries the copies that have changes, together, before anything
goes into the main folder. Each copy's files are read from a snapshot commit that Anka makes
beside it, so the copy itself, its index and its running work are not touched. The output says,
per copy, whether it goes in cleanly, which files conflict, and which copies change the same
file, the same lines or the same function. Then the copies that merge in order are tried on one
result, and the project's tests run once on it, in the sandbox.

- Tests that fail only together: each copy that brings the failure is named, found by leaving
  one copy out at a time (at most five copies are tried that way).
- `anka worktree together NAME... --bring-in` puts the result into the main folder as uncommitted
  changes, and `anka undo` takes them back. It refuses when the tests fail (leave out the copy
  that brings the failure), and when the main folder has uncommitted changes in the same files.
  It never commits, pushes or deletes a branch.
- Line endings are converted as Git does when it saves a file, so one changed line is one changed
  file, and the main folder keeps its line endings.
- A repository whose own config defines a filter or a merge driver is refused: Anka does not run
  them, and it cannot switch them off reliably. Hooks, the file monitor and external diff tools
  are switched off, so a repository's hooks and config run nothing here.
- `anka worktree together NAME... --remove` removes copies whose files are all in the main
  folder, after asking. Copies with commits, ignored files or other unsaved work are kept.
- Symbolic links and ignored files are not brought in, and a file that the main folder has
  untracked or ignored is never overwritten. Git LFS and other filters are not supported.
- In the console: `/together` checks the copies and then asks "Bring them in?"; "bring my copies
  together" starts the same. `/race MODEL,MODEL task` runs the race of `anka run --race` after
  asking, since it costs as much as all the models together.
- Anka Desktop shows the same check and bring-in as the **Bring together** card (see above).

## Settings and files

`~/.anka/anka.yaml` holds your settings, `.anka.yaml` in a project overrides them:

```yaml
budget:
  max_usd_per_task: 5.0
validation:
  commands: []
  timeout_seconds: 300
  max_repairs: 2
```

These settings are read from your own `~/.anka/anka.yaml` only, and a project file cannot set them:
`endpoints`, `fallback_models`, `models`, `mcp_servers`, `search`, `sandbox`, `hooks`,
`unattended`, `git`, `effort`, `lsp`, `browser`, `notify`, `memory`, `instructions`, and
`update_check`. So a repository cannot choose where your code and searches are sent, what you spend, or which programs start.
A project can lower `max_usd_per_task`, but not raise it.

Other settings:

- `notify`: `bell` (the default), `desktop`, or `off`. How Anka asks for your attention when
  it waits for you or ends a long turn. The notice at the end says the result: done, tests
  passed or failed, stopped at a limit, or stopped with an error. `anka work` sends a desktop
  notice when a task ends, one for the tasks that end within a few seconds, with their counts.
- `notify_sound`: `false` by default. With `desktop`, a sound comes with the notice on macOS,
  and on Linux where `notify-send` can name a sound; elsewhere the bell rings instead.
- `agents.at_once`: how many sub-agents run at the same time: `4` by default, `1` for a local
  model whatever this says, up to `6`. A project file can lower it, never raise it.
- `effort`: `low`, `medium`, or `high`; empty by default, which lets the model decide how
  hard it thinks.
- `memory`: `true` by default. See [Project instructions](#project-instructions-and-your-own-commands).
- `update_check`: `true` by default. Anka looks once a day whether a newer version exists.
  `ANKA_NO_UPDATE_CHECK=1` turns that off as well.

### Committing after each request

```yaml
git:
  auto_commit: true     # off by default; your file only
```

When a request in the console changed files and its tests passed, Anka commits
exactly those files, with the request's first words as the message. On Windows outside WSL only
Python tests run, so nothing else is committed there. It leaves out:

- files that already had changes before the request, and anything you staged yourself;
- files that you saved while the request ran;
- files that Git ignores.

Your own Git hooks, such as a pre-commit check, do not run for these commits: Anka
turns hooks off, so checks they would run are skipped. Nothing is pushed.

A repository whose own `.git/config` sets a filter (`filter.*.clean`, `filter.*.process`)
or a signing program (`gpg.program`) is not committed to; the console says why. A folder
that is not the top of a Git repository is skipped.

Conversations, the queue, restore points, and history are kept in `~/.anka`.
These environment variables change the settings and files:

- `ANKA_CONFIG_DIR`: moves the `~/.anka` folder;
- `ANKA_LANG`: the first language of the console, such as `de`;
- `ANKA_MODEL`: the model, as `/model` does;
- `ANKA_NO_UPDATE_CHECK=1`: no daily check for a newer version;
- `XDG_DATA_HOME`: the folder where the worktrees of consoles are kept (in `anka/worktrees`);
  `XDG_CACHE_HOME`: the folder where build results of the sandbox are kept (in `anka/builds`);
- `OLLAMA_HOST`: the address of your Ollama server.

Provider keys can be given by variable too; see [Models and keys](#models-and-keys).

### Backup and the log

`anka backup [FILE]` writes one zip file with your settings, notes, helpers, recipes, own agents,
commands, skills and conversations. `--no-conversations` leaves the conversations out. The file never
holds keys, tokens, credential files, lock files or the trust you gave to projects. In a conversation,
what looks like a key is hidden; any other file whose text holds something that looks like a key is left out, and the command names it. Conversations may hold
private text, so keep the file as private as they are. The file is 0600 and is never written over.

`anka backup --restore FILE` shows which files would be added or changed, asks, and first saves the
present state as a backup in `backups/` of your Anka folder. A backup from elsewhere is checked before
anything is written: names that climb out of the folder, links, unknown names, wrong checksums and
zip bombs are refused. Every setting that differs and could make Anka run, send, allow or spend
something is listed by name and set only after a separate yes, default no. Restore only a backup you
made yourself: its instructions, skills and notes guide Anka from then on. The last three states
before a restore are kept. `--yes` skips the question about files only.

`anka log [--errors] [--lines N]` shows what Anka recorded about its runs: when each run started and
ended with its exit code, and the warnings and errors of its own parts. It holds no requests, answers,
file contents, command arguments or keys, and no tracebacks. Set `log_detail` in your settings
(`/config log_detail info`, or `errors` or `warnings`) to choose how much it writes: `warnings` is the
default, `errors` leaves warnings out, `info` adds the routine steps of Anka's own parts. The start and
the end of each run are always written. A change takes effect at the next start. The file is `anka.log` in your Anka
folder, kept at 1 MB with one older part. Read it before you send it with a bug report:
a warning may name a file. In the console `/backup` and `/log` do the same; `/backup` writes into your
home folder unless you name a file.

`anka bug-report [--file FILE]` (`/bugreport [FILE]` in the console) makes one report to attach to a
bug: the version, the system, whether git is found, and the last lines of `anka.log`. Keys are masked
and your home folder shows as `~`. The text is shown in full first, then written to a file in your
Anka folder, or to FILE. Nothing is sent: you attach the file to the bug report yourself.

`anka config outdated` (and `/config outdated`) lists the saved settings, in your file and the project's, that
still hold a default an earlier version had. Only an exact match counts, so `true` is not taken for `1`.
The list is empty today: no default of a current setting has changed yet. It lists nothing else and changes
nothing; a broken settings file is named and the command exits with 1.

`anka feedback WORDS` writes what you say, with the facts of a bug report, to a file in your Anka folder.
It shows every word first. Nothing is sent by itself. If you then say yes, your browser opens a new issue on the project's GitHub page, filled with your words, the version and the name of your system only (cut to 1,000 characters). You press send there yourself. `/feedback WORDS` does the same in the console. Anka keeps no usage data and sends no telemetry; see docs/limits.md.

`anka import kiro` (`/import kiro` in the console) brings Kiro's settings of your home folder over, after showing
each item and asking once (`--yes` skips the question). Checked against Kiro's public documentation, July 2026:
servers from `~/.kiro/settings/mcp.json` (the `mcpServers` object) become Anka tool servers, read with the rules of
`/mcp add`; agents from `~/.kiro/agents/*.json` become Anka helpers, each with its name, description and its
plain prompt. A server or an agent that carries `allowedTools`, `permissions`, `toolsSettings`, `hooks`,
`mcpServers` (for an agent), a `file://` prompt, or a key in its environment is left out and named: those would
widen rights or start programs. An agent's tools and model are not copied; a helper keeps the rights of the
session. Kiro's Markdown agents, the workspace's `.kiro` folder and `disabled` servers are not read. `--from FOLDER`
reads another home folder.

`anka models` lists the models `/model` offers: those of providers with a saved key, of the servers in your
settings, and of Ollama. `anka models --json` prints one object `{"models": [{id, provider, source}]}` for
scripts. With no model at all it says so and exits with 1. Only a local Ollama server is asked.

`anka experiments` lists the parts still being tried and whether each is on. A part is off until you turn it on
with `/config experiments.NAME on`; a name that is not listed is refused. Today there are none.

`anka changes [VERSION]` prints the notes of one release, `0.38.0` or `v0.38.0`, or of the newest one
when no version is given. It exits with 1 for an unknown version and lists the known ones. The notes come
from `CHANGELOG.md` of the repository; an installed copy without it names the web page instead.

## REST API

Install the API dependencies:

```bash
pip install "anka-code[api] @ git+https://github.com/th3n3xtg3n3ration/anka-code.git"
export ANKA_API_TOKEN="$(openssl rand -hex 32)"
uvicorn anka.api.server:app --host 127.0.0.1 --port 8000
```

Submit a plan-only task:

```bash
curl -X POST http://127.0.0.1:8000/v1/tasks/submit \
  -H "Authorization: Bearer $ANKA_API_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "task_description": "Review the scheduler",
    "budget_usd": 5,
    "auto_apply": false
  }'
```

Query `/v1/tasks/<task_id>` for the result and post to
`/v1/tasks/<task_id>/cancel` to stop it. `/v1/status` shows the state of the service and
`/v1/metrics` the figures of the API, both with the token. `/` answers with the name, the
version, and `running` without a token. Without `ANKA_API_TOKEN` every `/v1`
endpoint refuses requests. `auto_apply` additionally requires the operator to set
`ANKA_API_ALLOW_AUTO_APPLY=1`.

The API serves one workspace with one token. Do not expose it publicly.

## Files the model must not read

Add `private_files` to your settings file (`anka.yaml`), a list of file names or folders:

```yaml
private_files:
  - "*.csv"
  - secrets
```

Anka then never reads, searches, lists or attaches those files, and `git_diff` leaves them out.
Your list cannot be replaced by a project's `.anka.yaml`, which can only add to it. See
[limits](limits.md#private-files) for what this does not cover.

## Commands and folders Anka does not take

Some commands destroy a computer or cannot be meant. Anka refuses these in every mode, even
when a rule allows them, and says that you can run one yourself in your own terminal: deleting
the root, your home folder or a system folder; formatting or wiping a disk; writing straight onto
a disk device; a fork bomb; overwriting or deleting the main branch on a remote;
turning the computer off. A command that only mentions one, such as `echo "rm -rf /"` or a commit
message, is not refused.

Some commands cannot be taken back by `/undo`: a forced push, `git reset --hard`, `git clean -fd`,
`git branch -D`, `DROP TABLE` or `TRUNCATE`, `terraform destroy`, `kubectl delete`,
`docker volume rm`, `npm publish`, `twine upload`, and deleting a GitHub release or repository.
Anka asks about these, even where a rule allows commands in general. A rule that names that exact
command still counts.

An address that holds a key, a token or a long encoded lump of data is always asked about. An
unattended run refuses it. You can also keep folders from being written to:

```yaml
never_write:
  - docs/legal
  - "*.lock"
```

Edits and deletions in those places are refused. Commands cannot write there either, where the
system can enforce it. A project's `.anka.yaml` can add to the list, never remove from it. See
[limits](limits.md#dangerous-commands-and-locked-folders).

When Anka is started as an administrator (root), the console says so at the start, and
`anka doctor` lists it.
