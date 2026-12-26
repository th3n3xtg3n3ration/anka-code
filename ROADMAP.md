# Roadmap

The road to Anka Code 1.0, one step at a time. The goal: with the same model, Anka solves more real
tasks than any other coding agent, and is a pleasure to work with. A step is done when its last column
is true and a test or a measurement shows it. Work goes from the top down; the first open step is next.

## Built

| | Step | What it gives you |
| --- | --- | --- |
| ✅ | **Agent and console** | Plan, edit, run, test, repair, undo, in a sandbox. |
| ✅ | **Checks beyond passing tests** | New tests must fail on the old code, untested lines are named, limits are tried the other way. |
| ✅ | **Work without you** | A queue, goals, timers, parallel attempts, sub-agents. |
| ✅ | **GitHub** | Issues, failed CI, pull request comments and reviews. |
| ✅ | **Plain words** | Say what you want in any language; no command to learn, with small models too. |
| ✅ | **Screen** | `anka screen` shows the work in the browser. |
| ✅ | **Side by side** | `anka --worktree`, and MCP prompts and resources. |

## The road to 1.0

| | Step | What it gives you | Done when |
| --- | --- | --- | --- |
| | **1. Anka Desktop** | An app with its own window for macOS, Windows and Linux: projects and conversations, the plan, the changes as diffs, allow and deny, specs and the queue. | A task goes from the request to an approved change without a terminal, on macOS and on Windows. |
| ✅ | **2. Language servers** | Errors in other files are seen right after an edit; definitions and uses by type, not by name. | Tried with a real Python and a real TypeScript server; a hanging server delays no turn. |
| ✅ | **3. Plugins** | `anka plugin add owner/repo` brings commands, skills and agents. | A public plugin made for another agent installs and works; installing runs nothing. |
| | **4. Measured against others** | The same model and tasks in Anka and in other agents, with the numbers in `docs/comparison.md`. | At least two other agents, three rounds each, repeatable with one command. |
| | **5. Ahead with small models** | What the measurement shows Anka loses is repaired, one cause at a time. Ideas and their numbers: [research](docs/research.md). | Anka solves more tasks than each measured agent with the same free model, over three rounds. |
| | **6. A harder measure** | Thirty tasks from real repositories in five languages, in place of small ones. | Runs with `anka bench --level real`, and the numbers of step 5 are taken again. |
| | **7. Sees what it builds** | Anka opens the web page it changed, looks at it and at its errors, and corrects it. | A broken layout and a script error are both found and fixed without a hint. |
| | **8. Long work** | A task of many hours goes on after a restart, a used-up limit or a full conversation. | A task is killed at ten random moments and still ends with the right result. |
| | **9. In the editor** | The VS Code panel does what the console does; other editors through ACP. | Approvals, diffs and plans work in VS Code and in one ACP editor. |
| | **10. Easy to get** | One line to install on macOS, Linux and Windows: PyPI, Homebrew, the VS Code Marketplace. | A new computer goes from nothing to a first answer in two minutes. |
| | **11. Outside eyes** | A security review by someone else, and native speakers read the translations. | The findings are repaired or listed in `docs/limits.md`. |
| 🏁 | **1.0** | Settings and commands stay as they are from here on. | Steps 1 to 11 are done. |

Steps 10 and 11 need the owner of the project: accounts, and people.

New ideas wait under "Later" until a step is done, so that the road does not grow while it is walked.

## How Anka gets ahead

Copying what others have makes Anka equal, not better. These parts belong to steps 5 and 8. Each one
answers a cause for which tasks are lost, found in our own runs, in the open source of other agents, or
in [published measurements](docs/research.md). A part stays only if paired runs show that it helps.

| | Part | Why it should win |
| --- | --- | --- |
| | **Never dies in silence** | An empty, cut-off or stuck reply is answered with the next concrete step instead of ending the task. |
| | **Understands clumsy models** | Calls written as text, wrong names and nearly right edits are read as they were meant, if there is only one meaning. |
| | **Room for small models** | Context, tools and old results are measured by the window the model really has. |
| | **Proof picks the winner** | Several tries, and the one whose new test fails on the old code and passes on the new is taken. |
| | **Knows each model** | Anka counts, on this computer only, which edits, calls and formats go wrong with a model, and offers it those that work. |
| | **Points at the code** | The request starts with the places whose names fit it, and an edit with the tests that belong to it. |
| | **A small team of free models** | One writes, another reads the change without knowing the request, a third steps in when both fail. |
| | **Learns from the project** | What finally worked, such as how to run the tests, is remembered with its proof and dropped when it fails. |
| | **Shows its proof** | Every finished task says what was tested, what was not, and how to see it for yourself. |
| | **Open numbers** | Anyone can repeat the comparison with one command, and the tasks we lose are listed too. |

## The best of the others, one step further

What people like most in other agents, and what Anka adds to it. Each part is done when its last column
is true and a test shows it.

| | Seen in | What it is there | What Anka adds |
| --- | --- | --- | --- |
| ✅ | Cursor | Click an element of your page and say what to change. | Pictures before and after, and a list of what else moved though nobody asked. |
| ✅ | Cursor, Kilo Code | Several models work on one task, you compare. | Every try must also pass the tests of the others; proof picks the winner, and the rest stop to save money. |
| ✅ | Kiro | The requirements of a spec become tests with random inputs. | A test counts only if it fails on a slightly broken copy; the smallest failing input is shown. |
| ✅ | Codex, Kilo Code | Comments on lines of a diff in the app. | One file or one hunk can be taken back, and a proof card says what was tested and what was not. |
| ✅ | Codex, Cursor | Several conversations at once, each in its own copy. | Before they meet, Anka says which changes touch the same code, and tests them together. |
| ✅ | Measured here | Good tests of its own, and still wrong. | The same calls run on the old and the new code; where the answers differ, the model sees it. |

### Next in this list

The best of each product, taken from its own pages and code in December 2026, and what Anka adds.

| | Seen in | What it is there | What Anka adds |
| --- | --- | --- | --- |
| ✅ | Kiro | Specs in a window, comments on passages, tasks in waves, bug-fix specs. | A changed sentence shows which finished work it touches, and only that is done again; each requirement carries its proof. |
| ✅ | Kiro | Go on from any turn in a new conversation. | The new one also gets the files as they were at that turn, in its own copy. |
| ✅ | Cursor, Claude desktop | The agent clicks, types and reads the console in a built-in browser. | It plays through what the request describes and keeps that as a test that can be run again. |
| | Antigravity | Plans, pictures and recordings to look at instead of logs. | One page after hours away: what is finished and proved, what was decided without you, what waits for you. |
| | Claude desktop, Cursor | See and steer the work from the phone. | Off until you switch it on, paired by a code, look and stop first, no foreign server in between. |
| | Codex, Claude desktop, Devin | A notice when a job ends. | A sound if you like, and the result of the tests in the notice. |
| ✅ | OpenCode | An edit that misses is answered with the nearest lines. | A change that is already there is recognized, and several edits go in one call, all or none. |
| ✅ | OpenCode, Hermes | A long conversation is shortened step by step to fit a small window. | It can be taken back, and your own words are never lost. |
| ✅ | Pi, Crush | Long output is kept in a file. | The model is told the exact call that reads the rest. |
| | Hermes, Qwen Code | A model that repeats itself is steered instead of stopped. | Also in sub-agents and in the queue, with a limit you set for how many run at once. |
| | oh-my-pi | Edits name lines by a short mark. | Offered only to the models for which our own measurement shows a gain. |
| ✅ | Cursor, Git AI | Which request wrote a line. | Also what proved it; free, and nothing leaves the computer or enters the repository. |
| | Claude Code, Kiro | The console says what it found and does next; steps open on demand. | Works with small models too, and a claim never counts as a result. |
| | Kiro, Claude Code, Grok | A long command goes on in the background. | The work never ends as done while a check still runs. |
| | Kilo Code, Grok | Go on with a conversation of another agent. | Only on your word, as data, with secrets hidden. |
| | Kiro, Grok | Work for several agents as a recipe that can be run again. | You say it once in plain words; the recipe is a file you can read, and waiting costs no model calls. |
| | Grok, Kiro | All running conversations on one screen. | What waits for you comes first, and is answered there. |
| | Nobody found yet | An earlier request is taken back and the later ones stay. | All or nothing, tried with the tests, and undone in one step. |
| ✅ | Every product's users | Work goes on when a free limit is used up. | The next free source takes over in the middle of the task; never a paid one. |
| ✅ | Nobody found yet | The agent decides in silence what the request left open. | It says what it decided, with the other option, and changes one on your word. |
| | Nobody found yet | A sentence of the request is forgotten, and the tests do not notice. | Someone who has not seen the solution turns each sentence into an example, and it is run. |

## Every feature of the others

In December 2026 the guides of Kiro, Kiro CLI, Kiro Crew, Claude Code, Codex, OpenCode, Kilo Code, Grok Build,
Amp, Qwen Code, Cline, Goose, Aider, Crush, Pi, Hermes and OpenClaw were read, and Kiro Crew's source. What they offer comes
down to 358 features. This list says for each what Anka does. Nothing of theirs was run for it, some of their pages were
not read, and Cursor, Windsurf, Antigravity, Devin and Gemini CLI are still to be read.

| | Meaning | Features |
| --- | --- | --- |
| ✅ | Anka has it. | 138 |
| 🔧 | Anka has it, theirs is better: improve. | 76 |
| 🔨 | Being written. | 11 |
| ⬜ | Open: to be built, and one step further than theirs. | 61 |
| ➖ | Not now, with the reason. | 72 |

What comes first, by its worth for one developer:

1. Notes that are checked again, and earlier conversations the model can look up.
2. Watching a pull request, its checks, a file or a command without a model.
3. News and stop by Telegram, for one paired person.
4. A question before a new project's instructions and skills count.
5. Hidden characters and secrets kept from the model everywhere.
6. Conversations that can be deleted, or are never stored.
7. The output of `!command` for the model, if you say so.
8. All conversations on one screen, those that need you first.
9. Recipes: several agents by a plan you can read, run again, and check with tests between the steps.
10. Named helpers with their own notes, tasks and goals, within your budget.
11. The window catches up with the console: pictures, model choice, search.
12. The edit format that suits each model, measured first.

<details>
<summary><b>Install, update, always on</b> · ✅ 12, 🔧 6, ⬜ 7, ➖ 5</summary>

| | Feature | Seen in | Anka |
| --- | --- | --- | --- |
| ⬜ | Shows which saved settings are outdated defaults | Kiro Crew | Anka will list saved settings that still hold an old default, so you can keep or update each one. |
| ⬜ | Runs the agent inside a container | Goose, Hermes, Kiro Crew | Anka will get a container image for a server. A plain install already works inside a dev container. |
| ⬜ | Answers questions about itself from its own guide | Kiro CLI | Anka will let the model read its own guide, so it can answer how-to questions. |
| ⬜ | Writes a log file with adjustable detail | Hermes, Kiro CLI | Anka will write a log file and let you choose how much it records. |
| ⬜ | Removes a saved sign-in key | Kiro CLI | Anka will let you remove a saved provider key with one command or sentence. |
| ⬜ | Starts on its own when the computer starts | Hermes, Kiro Crew | Anka will start its watching at login, so it does not need a terminal left open. |
| ⬜ | Keeps working when its window is closed | Kiro Crew | Anka will keep working after its window closes, with an icon in the menu bar or tray. |
| 🔧 | Changes one setting from a settings screen | Kiro CLI, Kiro Crew | Anka will add a settings screen or command that writes one value at a time, next to the file. |
| 🔧 | Opens a desktop app that updates itself | Claude Code, Codex, Kiro Crew | Anka has its own window. It will get an installer that updates it, plus pictures, model choice and search. |
| 🔧 | Makes a report to attach to a bug | Kiro CLI | `anka doctor` checks the setup. Anka will also make one redacted report to attach to a bug report. |
| 🔧 | Installs with a package manager or signed installer | Claude Code, Kiro Crew | Anka will be on PyPI, Homebrew and WinGet, so it installs with one package command. |
| 🔧 | Checks for and installs new versions | Kiro CLI, Kiro Crew | Anka checks for new versions each day and updates only when you say so. `anka update --check` only checks. |
| 🔧 | Shows what changed in each release | Kiro CLI | Anka will add a command that prints the release notes for a version. `anka --version` shows the number. |
| ✅ | Keeps the computer awake during long runs | Kilo Code, Kiro Crew | Anka keeps the computer awake while it works, and lets go when the battery runs low. |
| ✅ | Keeps settings for you and each project | Claude Code, Codex, Crush and 1 more | Your own settings file and one per project; the project's can only narrow what is allowed. |
| ✅ | Shows release notes by version | Claude Code | The changelog lists each release's changes, and a news line appears in the console. |
| ✅ | Guides for setup, use and safety | Claude Code, Codex, Kiro | The README and the guides cover setup, daily use, security and sandbox choices. |
| ✅ | Checks that everything is set up correctly | Claude Code, Kiro Crew, OpenClaw | `anka doctor` and `/doctor` check the setup; `anka status` shows the current status. |
| ✅ | Adds optional features on request | Kiro Crew | The API server and the desktop window are installed only when you want them. |
| ✅ | Lists every command and what it does | Claude Code, Kiro Crew | `/help` lists the chat commands in the console. |
| ✅ | Keeps all its data in one folder | Kiro Crew | All data lives in one folder, `~/.anka`, and an environment setting can move it. |
| ✅ | Stores sign-in keys in the system keychain | Kiro Crew | `anka login` stores keys in the system keyring or a private file, and an environment variable comes first. |
| ✅ | Runs on Mac, Linux and Windows | Codex, Kiro CLI, Kiro Crew | Anka runs on macOS, Linux, Windows and WSL; its sandbox on Windows covers Python tests only. |
| ✅ | Works behind a company proxy | Kiro CLI | Anka uses the HTTP and HTTPS proxy settings from the environment for its requests. |
| ✅ | Shows which sign-in sources are in use | Kiro CLI | There is no account to check; `anka status` and `/status` name the sources in use. |
| ➖ | Signs in with a team or work account | Claude Code, Kiro CLI, Kiro Crew | Anka needs no account; provider keys go in with `anka login`. |
| ➖ | Converts settings and tools from an older version | Kiro, Kiro CLI | It only concerns older versions of another product, and Anka has none to convert. |
| ➖ | Keeps the agent running across lost connections | Kiro Crew | A terminal tool of the system does this, and Anka works inside it. |
| ➖ | Turns experimental features on and off | Kiro CLI | These switches belong to another product's own machinery, not to Anka. |
| ➖ | Keeps agents ready so replies start at once | Kiro Crew | The console answers without a second program kept running, so there is nothing to warm up. |

</details>

<details>
<summary><b>Console and window</b> · ✅ 17, 🔧 11, 🔨 3, ⬜ 6, ➖ 6</summary>

| | Feature | Seen in | Anka |
| --- | --- | --- | --- |
| 🔨 | Plain text mode for screen readers | Claude Code | Anka will add a plain mode for screen readers. |
| 🔨 | Draws diagrams in text and opens links | Kiro CLI, Kiro Crew | Anka will draw wide diagrams in characters, and make links in chat open when clicked. |
| 🔨 | Shows a status line you can set | Claude Code | Anka will let you choose the fields in its status line, and show progress in the terminal. |
| ⬜ | Shows changes with a chosen diff tool | Kiro CLI | Anka will let you name your own diff tool; its coloured diff stays the default. |
| ⬜ | Opens the assistant from any app with a key | Kiro Crew | Anka will add a system-wide key that opens a panel over the current app, to type or speak a request. |
| ⬜ | Lets you change keyboard shortcuts | Amp, Claude Code, Codex and 3 more | Anka will let you set your own keys; vim keys are there already. |
| ⬜ | Opens a session from a web link | Claude Code, Kiro Crew | Anka will open a chat or session from an anka:// link with a prompt filled in. |
| ⬜ | Tidies up a prompt before it is sent | Kilo Code, Kiro Crew | Anka will offer to rewrite a rough request before it is sent. `/plan` is the nearest today. |
| ⬜ | Shows occasional tips for unused features | Kiro Crew | Anka will show one tip at a time, at most three times each, and no videos. |
| 🔧 | Attaches files and pictures to a message | Kiro Crew | Anka will add Word, Excel, audio, video and drag-and-drop; today it attaches with @. |
| 🔧 | Runs a shell command and shares its output | Kiro CLI, Kiro Crew, OpenCode and 1 more | `!command` runs a shell command; Anka will also give the model its output, not only the exit code. |
| 🔧 | Holds notices back during set hours | Kiro Crew | Anka will add quiet hours; until then notices can be turned off only in settings. |
| 🔧 | Sends a screenshot the model can read | Codex, Kiro Crew | Anka accepts pictures with @, Ctrl+V and a dropped path, and the window will get a way to attach one. |
| 🔧 | Shrinks big screenshots so they fit | OpenCode | Anka shrinks pictures on macOS only; elsewhere the limit is 3.5 MB, and it will shrink them there too. |
| 🔧 | One screen lists every running session | Claude Code, Grok Build, Kiro and 3 more | Anka Desktop shows several projects; it will add one list of all sessions, those needing you first. |
| 🔧 | Previews tables, notebooks and Office files | Kiro Crew | Anka will add table copy and Office and notebook previews; it shows coloured diffs today. |
| 🔧 | Adds a message while work is running | Amp, Grok Build, Hermes and 5 more | Enter while Anka works adds to the request. Anka will let you choose steer or wait, and reorder. |
| 🔧 | Gives several answers to compare | Kiro Crew | `/retry` asks again, and `/fork` and `/ways` compare; Anka will keep answer variants in place. |
| 🔧 | Asks before sharing command output | Aider | `!command` never shares its output; Anka will ask first whether to share it with the model. |
| 🔧 | Picks a named style for replies | Claude Code, Pi | Anka will add named reply styles; until then, say how to answer, or put it in your instructions file. |
| ✅ | Runs long commands in the background | Grok Build, Hermes, Kiro Crew and 1 more | A long command goes to the background with Ctrl+B, and `/programs` shows or stops it. |
| ✅ | Shows all running background tasks in one pane | Grok Build | Ctrl+T opens one panel with the steps, helpers and programs that run now. |
| ✅ | Chooses how much tool detail is shown | Grok Build, Hermes, Kiro CLI | One quiet line per step; Ctrl+T and Ctrl+O show the details. |
| ✅ | Alerts you when work needs attention | Codex, Crush | A notice when work ends or needs you, with the result of the tests, and a sound if you like. |
| ✅ | Finds a command by what you mean | Amp, Kiro Crew, OpenCode | After `/`, type what you want in your own words; small typing errors are forgiven. |
| ✅ | Attaches only chosen lines of a file | Kiro CLI, OpenCode | `@file#20-45` attaches those lines, and `@folder/` the names in a folder. |
| ✅ | Asks a side question that leaves the chat unchanged | Grok Build, Kiro CLI, Kiro Crew and 1 more | `/side` opens a conversation on the side; nothing of it reaches the main one unless you bring it. |
| ✅ | Edits prompts with vim-style keys | Grok Build | A setting switches the box to vim keys. |
| ✅ | Chats with the agent in the terminal | Claude Code, Codex, Kiro CLI and 1 more | Anka edits files, runs commands and manages a project from the terminal, with slash commands. |
| ✅ | Watches runs and their steps as they go | Kiro, Kiro Crew | Runs and their steps are shown on the anka screen, which is read-only, and in Anka Desktop. |
| ✅ | Writes a long prompt in your editor | OpenCode | `Ctrl+G` opens your editor for a long prompt. |
| ✅ | Keys for search, multi-line and stopping | Amp, Claude Code, Kiro CLI and 1 more | Ctrl+R searches earlier requests, Shift+Enter starts a new line, and Esc stops a turn or closes a panel. |
| ✅ | Works in eleven languages | Kiro Crew | Anka's texts come in eleven languages. |
| ✅ | Fits narrow and plain terminals | Kiro CLI | Narrow and plain terminals are handled, as the usage guide describes. |
| ✅ | Completes file names as you type | several | Anka completes file names after @ as you type. |
| ✅ | Runs commands in a terminal inside the chat | Codex | The console is a terminal; the window has none, but `/programs` shows command output. |
| ✅ | Groups chats by project with their files | Codex, Kiro Crew | Anka Desktop groups conversations into projects and keeps each project's chats together. |
| ➖ | Suggests next steps after each answer | Codex, Kiro Crew | Suggestions after every answer would crowd the screen, so Anka shows the choices it made. |
| ➖ | Full-screen chat with its own scrolling | Claude Code, Kiro CLI | Anka keeps the terminal's own scrolling, with its box at the bottom. |
| ➖ | Pets, themes and other decorative extras | Codex, Pi | Anka has its own mascot, and `/theme` chooses its look. |
| ➖ | Shares a reply as a picture | Kiro Crew | A picture of an answer adds little; `/copy` and `/export` carry the text. |
| ➖ | Splits and arranges panes with keys | Kiro CLI | The terminal already splits panes, and a second layer of panes would crowd the screen. |
| ➖ | Offers ready-made prompt buttons to start | Kiro Crew | The box and plain words are enough to start, so buttons would add little. |

</details>

<details>
<summary><b>Conversations, undo, export</b> · ✅ 11, 🔧 2, ⬜ 7, ➖ 3</summary>

| | Feature | Seen in | Anka |
| --- | --- | --- | --- |
| ⬜ | Keeps every version of a made page | Kiro Crew | Anka will keep earlier versions of the pages it makes and let you revert to one. |
| ⬜ | Pins, colours and marks conversations | Kiro Crew, Pi | Anka will let you pin, colour and mark conversations as unread, and order them by hand. |
| ⬜ | Deletes old conversations automatically | Kilo Code | Anka will add a setting to remove old conversations after a time you choose. |
| ⬜ | Deletes a saved conversation on request | Kiro, Kiro CLI | Anka can resume and list saved conversations; it will add a command to delete one. |
| ⬜ | Summarizes from a chosen point onward | Claude Code | `/compact` shortens the whole conversation; Anka will let you pick the point to summarize from. |
| ⬜ | Keeps a chat private and unrecorded | Kiro Crew | Anka will add a private chat that is not stored and writes nothing to memory. |
| ⬜ | Finds text in the current conversation | Grok Build, Kiro CLI, Kiro Crew | Anka will add `/find` to search the current conversation as you type. |
| 🔧 | Saves a conversation to a file | Grok Build, Kiro CLI, Pi | `/export` saves a conversation as Markdown; Anka will add a file that Anka can open again. |
| 🔧 | Warns before a request is too large | Claude Code, Kiro CLI, Kiro Crew | `/context` shows the usage, and Anka summarizes at 70 percent; it will warn before a too-large request is sent. |
| ✅ | Copies one earlier reply or code block | Grok Build, Kiro CLI | `/copy 2` copies an earlier answer, `/copy code` only its code. |
| ✅ | Continues a session from another agent | Grok Build | `/resume from claude` or `from codex` goes on with a conversation of theirs, as data, with secrets hidden. |
| ✅ | Redoes an undone step | OpenCode | `/redo` brings back what `/undo` took away. |
| ✅ | Undoes one earlier request, keeping later work | Claude Code | `/undo 3` takes back one earlier request; the later ones stay, or nothing changes at all. |
| ✅ | Summarizes long chats so work goes on | Kiro, Kiro CLI, Kiro Crew and 2 more | Anka summarizes long chats at 70 percent, `/compact` takes a hint, and `/unsummarize` brings it back. |
| ✅ | Edits and resends your last request | Kiro Crew | `/rewind` puts the last request back in the input box to edit. |
| ✅ | Branches a chat and compares the results | Grok Build, Kiro, Kiro Crew and 1 more | `/fork` starts a new chat from an earlier point and rebuilds its files; `/ways` compares, and `/keep` brings one in. |
| ✅ | Recovers from an interrupted turn | Hermes, Kiro Crew | Interrupted turns are rolled back or resumed after a restart, and conversations stay saved. |
| ✅ | Names a conversation for easy finding | Kiro CLI, Kiro Crew | `/rename` sets a conversation's title; without one, the first request becomes the title. |
| ✅ | Picks up an earlier conversation again | Claude Code, Codex, Crush and 2 more | `anka --continue` and `/resume` reopen a saved conversation, and sessions can be searched. |
| ✅ | Rolls back files and chat to an earlier point | Aider, Claude Code, Cline and 4 more | `/undo` and `/rewind` roll back changes from earlier checkpoints, including those made by commands. |
| ➖ | Shares a chat as a private online link | Pi | It would put a conversation on someone else's server; `/export` and your own mail do the job. |
| ➖ | Stores chats through a custom script | Kiro CLI | Few people need a script to store conversations, and `/export` covers saving them. |
| ➖ | Shares one chat across chat apps and the desktop | Kiro Crew | Mirroring needs a service that always runs, and Anka does not run one. |

</details>

<details>
<summary><b>Tools and code understanding</b> · ✅ 12, 🔧 3, ⬜ 5, ➖ 1</summary>

| | Feature | Seen in | Anka |
| --- | --- | --- | --- |
| ⬜ | Draws charts from data in an answer | Codex, Goose | Anka will draw a chart from data in an answer when a chart helps. |
| ⬜ | Runs several tool calls from one small program | Claude Code, Goose, OpenCode | Anka will let the model batch several tool calls into one small script, instead of one call at a time. |
| ⬜ | Tests the agent against fixed replies | Kiro Crew | Anka will offer its scripted test model, with fixed replies, for scheduled scripts too. |
| ⬜ | Works on several folders in one conversation | Cline | Anka will let one conversation cover several folders; today each conversation uses one folder. |
| ⬜ | Reads and edits notebooks cell by cell | Cline, Kilo Code | Anka will read and edit notebooks by cell; today a notebook is seen as raw JSON. |
| 🔧 | Picks the edit format that suits each model | Aider | Anka has one edit tool with forgiving matching; it will choose an edit format per model. |
| 🔧 | Changes several files in one step | OpenCode | Anka applies several edits to a file all or none; it will add changes to many files in one call. |
| 🔧 | Finds and rewrites code by its shape | Kiro CLI | Anka searches by text or pattern; it will add search and rewrite by the shape of the code. |
| ✅ | Asks you a question with choices | Hermes, Kiro Crew, OpenCode | The agent can ask a multiple-choice question in the middle of a task and wait for your answer. |
| ✅ | Edits, creates, deletes and renames files | Kiro | The agent can edit several spots in a file, write new files, delete files, and rename a symbol. |
| ✅ | Blocks certain websites and private addresses | Hermes, Kiro CLI | Anka keeps a list of forbidden websites and closes private addresses for fetching pages. |
| ✅ | Keeps large results out of the context | Kiro, Kiro Crew | Long results are kept aside and can be read again in full on request. |
| ✅ | Looks up code symbols and their definitions | Kiro, Qwen Code | The agent has a code lookup tool and a code map of symbols to find definitions. |
| ✅ | Shows the model a map of the project's code | Aider, Goose | Anka gives the model a code map and up to twelve definitions as hints. |
| ✅ | Builds a page and looks at it | Amp | The agent writes HTML and looks at the page, so UI ideas can be tried as working prototypes. |
| ✅ | Reads and searches project files | Cline, Kiro | The agent lists, searches and reads project files, by name pattern and by text. |
| ✅ | Runs commands with chosen access levels | Kiro | The agent runs shell commands, each at a chosen level: read only, write, network or full. |
| ✅ | Keeps a to-do list for multi-step work | Kilo Code, Kiro CLI | The agent keeps a plan of steps for multi-step work, and the conversation keeps it. |
| ✅ | Offers a short tool list to small models | Kiro, Kiro Crew, Pi | Small models get a short tool list, and deny rules block tools you do not want. |
| ✅ | Searches the web and reads pages, asking per site | Codex, Kiro, OpenCode | Anka searches the web and fetches pages, asking you first for each site. |
| ➖ | Generates and edits images | Amp, Codex, OpenCode and 1 more | Anka writes code, and pictures need a paid image service; an MCP server can add it. |

</details>

<details>
<summary><b>Plan, specs, long tasks</b> · ✅ 12, 🔧 7, ⬜ 2, ➖ 1</summary>

| | Feature | Seen in | Anka |
| --- | --- | --- | --- |
| ⬜ | Stops for your approval even in unattended work | Kiro Crew | Anka will pause at marked steps for your approval, even when it runs without you; today it refuses instead. |
| ⬜ | Turns a rough aim into a checkable goal | Qwen Code | Anka will propose a checkable goal and a command that proves it, from a rough aim you give. |
| 🔧 | Keeps working until a stated goal is met | Claude Code, Qwen Code | `/goal` keeps the work going until its condition holds; Anka will also take a plain-sentence goal, checked by a second model. |
| 🔧 | Stops or resumes a long task | Kiro, Kiro Crew | Tasks can be cancelled and survive a kill; Anka will add pause and resume, which keeps passed steps. |
| 🔧 | Shows the steps before any changes run | Kiro | Anka shows the plan before it runs; it will also let you comment on it first. |
| 🔧 | Turns a rough idea into goals and requirements | Kiro Crew | Anka has `/plan` and `/spec new`; it will add one button that rewrites a rough idea into a goal and requirements. |
| 🔧 | Can start from a design instead of requirements | Kiro | Anka always goes requirements, then design, then tasks. It will also let you start from a design or a diagram. |
| 🔧 | Writes the whole spec in one go | Kiro | Anka approves each spec file in turn. It will add a quick mode that writes all three after a few questions. |
| 🔧 | Warns when a run goes silent for long | Kiro Crew | Anka has stuck-run detection and an 80-step limit. It will also warn when a run is silent for a long time. |
| ✅ | Plans with a stronger model, edits with another | Aider | Anka lets the plan name a stronger model for the planning step. |
| ✅ | Root-cause bug fixes with a regression guard | Kiro | Anka has `/spec bug`, a spec flow for fixing a bug from its root cause. |
| ✅ | Comment on exact spec passages, sent together | Kiro | Anka lets you comment on passages and lines in its window with `/spec comment`. |
| ✅ | Resumes interrupted runs after a crash | Kiro Crew | If Anka is killed mid-run, it takes the unfinished work back and does it again. |
| ✅ | Keeps working toward a goal until your check passes | Kilo Code, Kiro, Kiro CLI | Anka has `/goal` and `--until`, where a command of yours decides when to stop, not a model. |
| ✅ | Tests stated properties against many random inputs | Kiro | Anka has `anka spec check`, which tests stated properties, and each test must also fail on broken code. |
| ✅ | Plans first, with no edits until you approve | Aider, Cline, Grok Build and 5 more | Anka has `/plan` and plan mode, enforced by its tools rather than by instructions alone. |
| ✅ | Writes requirements, design and tasks for a new feature | Kiro, Kiro CLI, Kiro Crew | Anka has `/spec new`, which writes requirements, design and tasks for a feature in its window. |
| ✅ | Finds contradictions and gaps in requirements before design | Kiro | Anka has `/spec check-text`, which checks requirement text for problems before design starts. |
| ✅ | Puts a spec's files into the chat context | Kiro | Anka gives a spec's files to the agent with `/spec run`, and they can be mentioned with @ in chat. |
| ✅ | Runs all tasks of a spec in waves | Kiro, Kiro Crew | Anka runs all of a spec's tasks in waves with `anka spec run --all`. |
| ✅ | Runs a multi-step spec file unattended, retrying failed steps | Codex, Kiro Crew | Anka runs queued work unattended with `anka work`, and `anka spec run` runs a spec. |
| ➖ | Grants routine approvals automatically for several hours | Kiro Crew | Approvals that grant themselves for hours; the sandbox and a separate copy make them unneeded. |

</details>

<details>
<summary><b>Tests, review, Git and GitHub</b> · ✅ 11, 🔧 2, ⬜ 3, ➖ 1</summary>

| | Feature | Seen in | Anka |
| --- | --- | --- | --- |
| ⬜ | Reviews pull requests when asked or automatically | Codex | Anka will start a pull request review when a label is added, not from a comment mention. |
| ⬜ | Reviews changes on other code hosting sites | Claude Code, Codex, Kilo Code | Anka works with GitHub only today; it will add other code hosts such as GitLab, Bitbucket and Azure. |
| ⬜ | Checks new packages for known holes and look-alike names | Cline | Anka does not check new packages today; it will check for known holes and look-alike names. |
| 🔧 | Scans the whole project for security problems | Claude Code, Codex | Anka has `/review` and its own checks; it will add a security scan of the whole project. |
| 🔧 | Follows a pull request until it is merged | Claude Code | Anka has `/ci`, `/comments` and `/pr`, each on your word; it will also follow a pull request until it is merged. |
| ✅ | Saves each change as a git commit | Aider | Anka commits each change to git automatically, so every edit stays in history. |
| ✅ | Measures how well agent runs perform | Kilo Code | Anka has `anka bench` to measure agent runs. |
| ✅ | Runs inside automated build pipelines | Claude Code, Codex | Anka has `anka ci` and `/ci`, plus a GitHub Action for running it in pipelines. |
| ✅ | Writes commit messages for your changes | Kilo Code | Anka has `/commit`, which writes the commit message for your changes. |
| ✅ | Formats code automatically after every edit | OpenCode | Anka formats files after each edit with its `format` setting, with no extra step. |
| ✅ | Works on an issue when it gets a label | Claude Code | Anka has `anka issue` and its action; adding a label starts the work on the issue. |
| ✅ | Shows changes you can comment on or take back | Kilo Code, Kiro Crew | Anka shows changes in its window; you can comment on them, take them back, or run `/diff`. |
| ✅ | Lints and type-checks each edit automatically | Aider | Anka runs the project's lint and type checks after each edit, so a broken edit shows up right away. |
| ✅ | Reviews your changes and can apply the fixes | Claude Code, Codex, Kiro CLI and 2 more | Anka has `/review`, and `anka review --fix` reviews changes and applies the fixes. |
| ✅ | Reviews pull requests and comments on changed lines | Claude Code | Anka has `anka review --pr --comment`, but it is not yet tried on a real pull request. |
| ✅ | Runs your tests after each change | Aider | Anka runs the project's tests, and a new test must fail on the old code. |
| ➖ | Merges approved pull requests by itself | several | Anka never merges, and `anka review` never approves a pull request. |

</details>

<details>
<summary><b>Sub-agents, bots, side by side</b> · ✅ 9, 🔧 7, 🔨 1, ⬜ 4, ➖ 6</summary>

| | Feature | Seen in | Anka |
| --- | --- | --- | --- |
| 🔨 | Lists running helpers and stops them all at once | Kiro CLI, Kiro Crew | Esc stops all helpers and `/agents` lists them; a live list is being written. Stopping one alone is not planned. |
| ⬜ | Saves multi-agent runs as files to rerun | Claude Code, Grok Build, Kiro and 3 more | Anka will save a run of several agents as a file that can be run again; specs are the nearest today. |
| ⬜ | Starts saved workflow recipes from a prompt or command | Kiro, Kiro Crew | Anka will add it as part of saved multi-agent runs, which it does not have yet. |
| ⬜ | Prepares a fresh copy with its setup steps run | Codex, Kilo Code | Anka will run a setup command in each new copy, so it has its packages and settings files. |
| ⬜ | Named helpers with their own notes, tasks and goals | Kiro Crew | Your own agents get notes and a task list each. They work only on what you gave them, within a budget you set. |
| 🔧 | Custom agents that answer and advise, not edit | Kiro, Kiro CLI, Kiro Crew and 1 more | Anka has custom agents that answer and advise; it will let them have their own tools and MCP servers. |
| 🔧 | Splits a big goal into parts, one session each | Kilo Code, Kiro Crew, Roo Code | Anka runs spec waves and `anka work --parallel`, judged by tests; it will also start a session per part. |
| 🔧 | Shows agent tasks as cards on a board | Cline | Anka shows jobs as columns in its window; it will add cards that start, chain and commit work. |
| 🔧 | Keeps working while helpers run in the background | Kiro CLI, OpenCode | Anka runs helpers in parallel, but the main work waits for them; it will let work go on meanwhile. |
| 🔧 | Starts a helper only when it has a reason | Kiro Crew | Anka allows six helpers, each with a clear description; it will also refuse a pointless single helper. |
| 🔧 | Picks a model and effort for each step | Cline, Kiro, Kiro Crew | Anka sets a model for each kind of job in `models`; it will let each step choose its own. |
| 🔧 | Restarts one failed step without rerunning the rest | Kiro, Kiro Crew | Specs and the queue go on where they stopped; it will also let you run again just one failed step. |
| ✅ | Limits how many helpers run at once | Kiro Crew | Four helpers at once and six in a request; a setting changes how many at once. |
| ✅ | Named agents per project or for all projects | Kiro, Kiro Crew, OpenCode | Anka reads custom agents from a project folder, your personal folder and Claude's folder. |
| ✅ | Runs rival attempts at one task and compares them | Kilo Code, Qwen Code | Anka has `anka run --race` and `/race`, where attempts are judged by each other's tests. |
| ✅ | Sends failed work back for another attempt | Kiro, Kiro Crew | Anka retries failed attempts, takes a second look, and `anka review --fix` reviews again. |
| ✅ | Hands parts of a task to helper agents | Amp, Claude Code, Cline and 5 more | Anka has `delegate`, `research` and `ask_agent` for handing work to helper agents. |
| ✅ | Shares one spending budget across all helpers | Kiro Crew | Anka gives a run one shared budget that all of its helpers draw from. |
| ✅ | Helpers never get more rights than you gave | Kilo Code, Kiro, Kiro Crew and 1 more | Anka's helpers never get more rights than you gave them; their changes come to you as an approval. |
| ✅ | Keeps queued helper work even if Anka stops | Kiro Crew | Anka keeps queued helper work through a stop; helpers of one request end with that request. |
| ✅ | Runs parallel tasks in separate copies of the project | Claude Code, Codex, Kilo Code and 2 more | Anka runs each job in its own git copy with `anka --worktree`, and has `anka worktree together`. |
| ➖ | Sends one message to many conversations | Kiro Crew | One message to many conversations at once is seldom wanted. |
| ➖ | Moves a named helper to another computer | Kiro Crew | An agent is one Markdown file, so it moves by copying that file. |
| ➖ | A profile page for each named helper | Kiro Crew | It is part of named helpers, which Anka does not have. |
| ➖ | Lets one chat open, stop or rename other chats | Kilo Code, Kiro Crew, OpenCode | One chat that opens or stops others could be steered by text in other chats. |
| ➖ | Lets chats send messages to each other | Claude Code, Kiro, Kiro CLI and 2 more | Chats that write to each other let text in one give orders to another. |
| ➖ | Lets agents talk to each other as a team | Claude Code, Cline, Kilo Code and 1 more | Agents that talk with each other cost a lot, and measurements showed they did not help. |

</details>

<details>
<summary><b>Schedules, watches, triggers, hooks</b> · ✅ 8, 🔧 3, 🔨 2, ⬜ 7, ➖ 4</summary>

| | Feature | Seen in | Anka |
| --- | --- | --- | --- |
| 🔨 | Watches a file or address without any model cost | Grok Build, Kiro, Kiro Crew | Anka will look at a file or a command without a model and wake only on news. |
| 🔨 | Wakes you when a pull request needs attention | Kiro, Kiro Crew | Anka will watch a pull request and its checks without a model, and wake only on news. |
| ⬜ | Starts changes from comments written in your editor | Aider | Anka will read comments marked AI! in your editor to start changes; `anka watch` runs tests on save. |
| ⬜ | Runs a plain command on a schedule | Kiro Crew | Today every repeated task asks a model; Anka will add a plain command that wakes it only on failure. |
| ⬜ | Lets outside services start work by a web call | Amp, Kiro Crew | Today only a GitHub label and the API start work; Anka will accept web calls from other services too. |
| ⬜ | Runs your scripts at more points in a session | Kiro | Today Anka's hooks lack events for helpers, sessions and file changes; it will add them. |
| ⬜ | Lets a script answer routine permission prompts | Kiro | Anka's needs-input hook only tells; its permission rules answer. It will add a hook that answers prompts. |
| ⬜ | Lets a hook change a tool call before running | Kiro | Today a hook can refuse a call or add words, but not change it; Anka will let it rewrite the input. |
| ⬜ | Tells about each step in the chat app you use | Kiro Crew | Will send news of finished work to your chat app, once one is connected. |
| 🔧 | Schedules by cron, interval, one-time run and time zone | Kiro Crew | Anka schedules by intervals, times and days; it will add calendar dates, single times and time zones. |
| 🔧 | Repeats a task under a budget or end condition | Kiro Crew | Anka has a budget and `until` for repeated tasks; it will add pausing a task that keeps failing and skipping dates. |
| 🔧 | Creates hooks from a sentence in chat | Kiro | Anka's hooks are lines in a settings file, with no on-off switch; it will let you describe one in a sentence. |
| ✅ | Shows each run's status on one page | Kiro, Kiro Crew | `/away` tells on one page what finished, what was decided and what waits for you. |
| ✅ | Repeats a task on a schedule | Claude Code, Cline, Codex and 2 more | Anka repeats work with `anka queue --every` and `/queue every`. |
| ✅ | Repeated tasks are checked as strictly as one-off work | Kiro Crew | Anka holds repeated tasks to the same strict rules as `anka work`. |
| ✅ | Runs several scripts and commands at the same time | Kiro Crew | Anka runs scripts and commands in parallel, set by `unattended.parallel`. |
| ✅ | Runs a missed scheduled run once, not many times | Kiro Crew | Anka runs a missed scheduled task once, not once for each time it was missed. |
| ✅ | Blocks risky tool calls with your own checks | Grok Build | If a guard hook breaks, Anka refuses the call rather than letting it pass. |
| ✅ | Runs your own scripts on agent actions and events | Claude Code, Cline, Codex and 4 more | Anka has hooks before and after tools, at session start, on each prompt, when done, on needs-input and compact. |
| ✅ | Repeats a prompt on a timer, capped at 20 | Amp, Claude Code, Grok Build and 2 more | Anka has `/loop 5m`, which repeats a prompt at most 20 times, only when the session is idle. |
| ➖ | Sends daily and weekly status check-ins | Kiro Crew | Scheduled reports need model turns. `/away` tells you on return, without a model. |
| ➖ | Wakes the model on a timer to find work | Kiro Crew | Waking a model every few minutes to look for work spends without a request. |
| ➖ | Lets a project add its own hooks and servers | Kiro Crew | A project's hooks would run a stranger's program. Anka takes hooks only from your own file. |
| ➖ | Lets a hook add a prompt to the conversation | Kiro | A prompt from a hook would start paid model turns by itself. |

</details>

<details>
<summary><b>Memory and knowledge</b> · ✅ 4, 🔧 3, 🔨 3, ⬜ 2, ➖ 6</summary>

| | Feature | Seen in | Anka |
| --- | --- | --- | --- |
| 🔨 | Checks saved notes for duplicates and stale rules | Grok Build, Kiro Crew, Qwen Code | A check without a model will list notes that are old, doubled or no longer true; nothing goes without your yes. |
| 🔨 | Lets the model search earlier conversations | Goose, Kilo Code, Kiro Crew | The model will look up this project's earlier conversations, as old data that gives no orders. |
| 🔨 | Edits and restores memories, with their history | Kiro Crew | Notes will keep a history, so that a removed or changed one can come back. |
| ⬜ | Searches folders and documents outside the project | Kiro, Kiro CLI, Kiro Crew | Anka searches the project's files as text; it will add folders and documents from outside it. |
| ⬜ | Backs up your settings and memory to one archive | Kiro Crew | Anka will add a backup and move of its data, and leave keys out of the copy. |
| 🔧 | Reads office documents, spreadsheets and slides | Codex, Kiro Crew | Anka reads text and PDF files; it will add Word, Excel and PowerPoint files. |
| 🔧 | Keeps your preferences and facts across all projects | Kiro Crew | Anka keeps notes per project and a personal instructions file; it will add notes about you for every project. |
| 🔧 | Shares team standards and skills through the repository | Amp, Kiro, Qwen Code | Anka's `/remember` writes the project instructions file, kept with Git; notes stay private. It will add a shared skill library. |
| ✅ | Remembers facts and notes across sessions | Claude Code, Codex, Goose and 2 more | Anka has `remember` and `forget`, and `/memory`; it keeps up to 20 short notes per project. |
| ✅ | Saves notes only from your words or observations | Kiro Crew | Anka saves a note only from your words or what the model saw; unattended runs write none. |
| ✅ | Keeps your requests word for word through summaries | Kiro Crew | Anka keeps your requests word for word through every summary. |
| ✅ | Lets you switch off memory and its parts | Kiro Crew | One setting switches the notes off. |
| ➖ | Gives each named helper its own memory store | Kiro Crew | Memory belongs to a named helper, and Anka keeps notes per project instead. |
| ➖ | Searches a paid cloud knowledge base at search time | Kiro Crew | It needs a paid cloud service; an MCP server can do it instead. |
| ➖ | Adds a web page as a searchable source | Kiro Crew | Anka's `fetch_url` reads a page when it is needed. |
| ➖ | Shows every memory as a dot on a graph | Kiro Crew | With at most 20 notes per project, a picture of them tells nothing new. |
| ➖ | Finds memories by meaning, using a local model | Kiro Crew | A large model and a vector store are too much for 20 notes; word search is enough. |
| ➖ | Syncs your memory and skills across devices | Kiro, Kiro CLI | It would put your notes on a server, which Anka does not do. |

</details>

<details>
<summary><b>Instructions, skills, plugins, apps</b> · ✅ 6, 🔧 4, ⬜ 5, ➖ 4</summary>

| | Feature | Seen in | Anka |
| --- | --- | --- | --- |
| ⬜ | Pulls the live content of a file into instructions | Kiro | Today Anka does not follow a line that pulls in another file; it will. |
| ⬜ | Turns good past work into reusable skills | Grok Build, Qwen Code | Anka does not turn work that went well into a skill yet; it will suggest skills from past sessions. |
| ⬜ | Loads instructions by name or when a request fits | Kiro | Anka will load skills on demand instead of copying the rule modes of other tools. |
| ⬜ | Shows a list of plugins to pick and install | Claude Code, OpenClaw, Roo Code | Anka has no list to choose from, so you must know the repository; it will add a browsable list. |
| ⬜ | Proposes skills for you to approve or dismiss | Kiro Crew | Anka does not propose skills yet; it will suggest new ones for you to approve or dismiss. |
| 🔧 | Fills numbered placeholders in a custom command | Kiro CLI | Anka's custom commands take `$ARGUMENTS` only; it will also take numbered placeholders, `${1}` to `${10}`. |
| 🔧 | Installs bundles of skills, hooks and servers | Claude Code, Codex, Kiro and 1 more | Anka's plugins bring commands, skills and agents; it will add the hooks and MCP servers that they carry. |
| 🔧 | Adds one skill from a folder or a repository | Kiro, Kiro Crew, OpenCode | Anka's `anka plugin add` takes a whole repository, not one skill; it will also take a single skill. |
| 🔧 | A skill can bring its own server | Amp | Anka's plugin skill scripts cannot run where they are; it will let a skill bring its own server. |
| ✅ | Reads project instructions at every folder level | Claude Code, Codex, Goose and 4 more | Anka reads project instructions at every folder level, plus one personal file for all projects. |
| ✅ | Makes your own slash commands from text files | Codex, Kilo Code, Kiro and 2 more | Anka reads custom commands from text files and fills in `$ARGUMENTS` with what you type. |
| ✅ | Applies instructions to files that match a pattern | Kiro | Anka loads instructions for files that match a pattern, and reads rule folders of other tools too. |
| ✅ | Writes a project instructions file for you | several | Anka has `/init`, which writes the project instructions file for you. |
| ✅ | Installs plugins pinned to a version after you agree | Amp, Kiro, Kiro CLI and 2 more | Anka has `anka plugin add`, which pins a plugin to one version, asks first and runs nothing at install. |
| ✅ | Loads reusable skills when a request matches them | Amp, Claude Code, Codex and 3 more | Anka loads skills from its own folders and from those of other tools, too. |
| ➖ | Adds full programs with pages inside the window | Goose, Kiro Crew | Such programs would run foreign code with your rights, and need a fuller screen. |
| ➖ | Generates standing overview documents of a project | Kiro | Written project overviews were measured and did not help the agent. |
| ➖ | Adds project guidance from web addresses | OpenCode | An instruction from an address can change behind your back. |
| ➖ | Extra panels and commands from third-party code | Claude Code | Foreign code in the console is not needed; themes and commands are enough. |

</details>

<details>
<summary><b>MCP</b> · ✅ 7, 🔧 2, ⬜ 4, ➖ 1</summary>

| | Feature | Seen in | Anka |
| --- | --- | --- | --- |
| ⬜ | Adds a tool server from one sentence | Kiro CLI | Will add a tool server from one sentence, so no one edits the config file by hand. |
| ⬜ | Lets a tool server ask you for input mid-task | Kiro CLI | Will let a server ask you for input in the middle of a call. |
| ⬜ | Lists known tool servers to pick from | Goose, Kiro Crew | Will show known tool servers to add, and one page for connections with health badges. |
| ⬜ | Uses skills that a tool server provides | Kiro, Kiro CLI, OpenCode | Will read skills that a tool server offers, asking first, and a local skill wins. |
| 🔧 | Signs in to tool servers that need a login | Kiro CLI | Signs in by itself or with a client ID; will add issuer, resource and redirect settings. |
| 🔧 | Reloads tool servers after a settings change | Kiro CLI | Restarts all tool servers with `/mcp restart`; will restart only the one that changed. |
| ✅ | Connects to outside tools, data and hosted servers | Claude Code, Codex, Kiro CLI | Connects to tool servers for tools, prompts and resources, including hosted ones over HTTP. |
| ✅ | Keeps secrets out of server settings | Hermes, Kiro CLI | Reads `${NAME}` from the environment, so secrets stay out of files. |
| ✅ | Reports tool servers that fail to start | Kiro CLI | Lists tool server problems in the JSON output, and the run goes on. |
| ✅ | Renews a tool server login on its own | Kiro CLI, Kiro Crew | Signs in with `anka mcp login`, and renews the login by itself when it expires. |
| ✅ | Lets you allow or block each server tool | Amp, Goose, Kiro CLI and 1 more | Picks tools per server, approves read-only ones, and sets rules for each tool. |
| ✅ | Stops a tool call that takes too long | Kiro CLI | Sets a startup time limit and a time limit for each tool call. |
| ✅ | Loads tool server functions only when needed | Kiro, Kiro CLI | Looks tools up on demand once a server's list grows past about 3,000 tokens. |
| ➖ | Tool server settings kept in the project folder | Kiro CLI | A project must not start programs, so its tool server file is not read. |

</details>

<details>
<summary><b>Permissions, sandbox, secrets</b> · ✅ 11, 🔧 12, ⬜ 3, ➖ 2</summary>

| | Feature | Seen in | Anka |
| --- | --- | --- | --- |
| ⬜ | Blocks the model from reading chosen files | Kiro | Will let you name files the model must never read, beyond the built-in secret names. |
| ⬜ | Checks add-ons against known bad packages | Goose | Add-ons show their content and run nothing; will add a check for known bad packages. |
| ⬜ | Warns when the program runs as administrator | Kiro CLI | Will warn when Anka is started as root or administrator. |
| 🔧 | Keeps a record of every tool call and approval | Kiro Crew | Keeps the run history with `/why`; will keep a lasting list of allowed and refused actions. |
| 🔧 | Approves routine actions without asking each time | Cline, Kiro CLI, Kiro Crew | Auto mode or a rule skips routine prompts; will let you allow a folder right at the question. |
| 🔧 | Lets you approve once, or always for a project | Kiro, Kiro CLI, Kiro Crew | Allows once or always for this project; will add trust for an hour, a day or a chat. |
| 🔧 | Warns about steps that cannot be taken back | Kiro Crew | Hides credentials in the sandbox and asks before full access; will mark actions that cannot be taken back. |
| 🔧 | Refuses the most dangerous commands, even when allowed | Hermes, Kiro, Kiro Crew | Asks before anything outside the sandbox; will add a built-in list that refuses some commands even after a yes. |
| 🔧 | Strips hidden characters from comments and notes | Hermes, Kiro Crew | Removes invisible signs from GitHub comments and notes; will cover files and web pages too. |
| 🔧 | Checks each outside site before it opens | Kiro Crew | Asks for each site and refuses redirects; will warn when an address carries your data. |
| 🔧 | Hides secret keys on screen and in saved results | Kiro Crew | Hides keys on screen, on the phone and in stored results; will also hide them in outputs. |
| 🔧 | Blocks writes to folders you name | Kiro Crew | While Anka asks, everything is read only; will add a list of folders it never writes to. |
| 🔧 | Keeps a new project from running code unasked | Grok Build, Kiro, Kiro CLI and 2 more | A project cannot name programs, models or servers; will ask before its instructions and skills are read. |
| 🔧 | Keeps provider keys in the system's secure store | Kiro Crew | Keeps provider keys in the keyring; will add a store for other secrets the agent can use but not see. |
| 🔧 | Edits freely without asking, but stays in the sandbox | Cline, Hermes, Kiro and 2 more | Auto mode edits freely inside the sandbox; full access still asks, by design. |
| ✅ | Lets you say no and tell the agent why | Kiro CLI | Choose “No, and say why”; the work goes on with your reason. |
| ✅ | Asks before each tool call, showing the whole command | Kiro Crew, OpenCode | Asks yes, always or no, showing the whole command or diff. |
| ✅ | Keeps its own files readable only by you | Kiro CLI | Gives its files private file modes, so other users cannot read them. |
| ✅ | Blocks reads of key and secret files | Kiro Crew, OpenCode | Tools and commands cannot read secret files, such as environment files and private keys. |
| ✅ | Lets you switch between ask, auto and plan modes | Claude Code, Codex, Crush and 5 more | Ask, auto and plan modes, switched with Shift+Tab. |
| ✅ | Checks each command in a chain separately | Kiro, OpenCode | Judges each part of a pipe, chain or subshell on its own. |
| ✅ | Protects its own settings and the git folder | Kiro, Kiro Crew | The agent cannot edit the git folder or Anka's own settings files. |
| ✅ | Sets rules that allow, ask or deny by pattern | Amp, Codex, Crush and 7 more | Deny, ask and allow rules with patterns, shown by `/permissions` and checked by `anka permissions check`. |
| ✅ | Runs commands in a sandbox with network limits | Claude Code, Codex, Grok Build and 5 more | Runs commands in a sandbox on macOS and Linux, and always hides cloud, SSH and GitHub keys. |
| ✅ | Lets commands reach only chosen hosts | several | Network access goes through a proxy, on macOS only. |
| ✅ | Unattended jobs never ask; they refuse instead | Kiro, Kiro Crew | Unattended work asks nothing and refuses what needs a yes; project files can only narrow the rules. |
| ➖ | A model decides which tool calls to approve | Claude Code, Codex, Grok Build and 3 more | A model that approves for you can be talked into it by a text; the sandbox does this job. |
| ➖ | Uses your own SSH login in full-access mode | Kiro Crew | Full access uses your own SSH; the sandbox never does. |

</details>

<details>
<summary><b>Browser and computer use</b> · ✅ 4, 🔧 2, ⬜ 2, ➖ 3</summary>

| | Feature | Seen in | Anka |
| --- | --- | --- | --- |
| ⬜ | Learns a browser task from steps you say | Codex, Kiro Crew | Will let you say the steps of a browser task once and reuse them. |
| ⬜ | Runs and shows an iPhone app in a simulator | Claude Code | Will run and show an iPhone app in a simulator; Swift tests stay on macOS. |
| 🔧 | Shows the page live, and lets you take over | Kiro Crew | Shows pictures and steps after the run; will show the page live and let you take over. |
| 🔧 | Replays each browsing turn at chosen speed | Kiro Crew | Keeps browser steps as a test that `anka play` replays; will add a recording to watch. |
| ✅ | Drives a browser for test sites and web tasks | Kilo Code, Kiro Crew, OpenCode | Looks at and uses pages of the project and of this computer only. |
| ✅ | Opens only the sites and ports that are listed | Kiro Crew | Other hosts and ports are blocked; only the listed ones open. |
| ✅ | Lets you choose which browser the agent uses | Kiro Crew | Browser choice is kept in your own settings file. |
| ✅ | Shows the preview of a local dev server | Kiro Crew | Opens a preview tab for a local dev server the agent started, in the window. |
| ➖ | Signs in to other sites on your behalf | Kiro Crew | Signing in to other sites is not offered at all. |
| ➖ | Drives a browser to click and type on websites | Claude Code, Codex, Kiro Crew | A page could steer the browser's clicks, so Anka only reads web pages. |
| ➖ | Controls the whole desktop with mouse and keys | Claude Code, Codex, Goose and 1 more | A wrong click on the whole desktop costs more than it gives for code. |

</details>

<details>
<summary><b>Voice</b> · ⬜ 1, ➖ 3</summary>

| | Feature | Seen in | Anka |
| --- | --- | --- | --- |
| ⬜ | Takes spoken prompts instead of typed ones | Aider, Claude Code, Kilo Code and 3 more | Will take spoken prompts; for now, system dictation on macOS and Windows types into the box. |
| ➖ | Voice for computers without a microphone | Kiro CLI, Kiro Crew | It would send your voice to a service, which Anka does not do. |
| ➖ | Reads each answer aloud for you | Kiro Crew | Reading code aloud helps few, and the system's own reader does it. |
| ➖ | Tuning for voice input: model size and language | Kiro CLI, Kiro Crew | These are details of voice input, which comes first. |

</details>

<details>
<summary><b>Remote, phone, cloud</b> · ✅ 2, 🔧 2, ➖ 6</summary>

| | Feature | Seen in | Anka |
| --- | --- | --- | --- |
| 🔧 | Shows your sessions in a web page | Kiro Crew, OpenCode, Qwen Code | The screen is read only; working from a browser is left out on purpose. |
| 🔧 | Continues your session from a phone | Amp, Claude Code, Codex and 1 more | `anka phone` lets you look at and stop a run from a phone; will add answering and writing. |
| ✅ | Lets a phone reach your computer privately | Kiro Crew, OpenClaw | `anka phone` shows the work in your home network, paired by a code; look and stop only. |
| ✅ | Runs the agent on a remote machine over SSH | Claude Code, Codex, Kiro Crew | Runs `anka` on the other computer over SSH. |
| ➖ | Publishes live web pages you can share | Claude Code, Kiro Crew | Publishing pages means a paid cloud account, which Anka does not set up. |
| ➖ | Runs long jobs on a machine in the cloud | Amp, Claude Code, Cline and 6 more | Your code would run on a foreign computer, which needs a server and money. |
| ➖ | A phone app in the app store | Claude Code, Kiro Crew | Its own phone app needs store accounts; the `anka phone` page does it. |
| ➖ | Runs work on several computers from one page | Amp, Kiro Crew | Several computers from one page is a team need. |
| ➖ | Lets others join your session from a link | Amp, Claude Code, Grok Build | Sharing a session needs a server, and it opens your work to others. |
| ➖ | Opens the dashboard to a phone over the internet | Kiro Crew | `anka phone` refuses a public address, and a private network address works. |

</details>

<details>
<summary><b>Messengers</b> · 🔨 2, ⬜ 1, ➖ 4</summary>

| | Feature | Seen in | Anka |
| --- | --- | --- | --- |
| 🔨 | Sends replies to you through a chat app | Claude Code, Cline, Hermes and 3 more | Being built with Telegram: news and stop only, paired with one person, no server of ours. |
| 🔨 | Refuses unknown people in chat by default | Hermes, Kiro Crew, OpenClaw | Only the paired person ever gets an answer; everybody else gets none. |
| ⬜ | Passes files and images through chat apps | Claude Code, Hermes, Kiro Crew | Will come with the chat app: files, images, and replies resent after a crash. |
| ➖ | Delivers files to people through chat | Kiro Crew | Anka sends no files anywhere. |
| ➖ | Controls smart home devices from chat | Hermes | This is not about code, and an outside tool server can do it. |
| ➖ | Lets the agent answer in group chats | Hermes, OpenClaw | In groups several people act with your rights. |
| ➖ | Starts tasks from a team chat channel | Claude Code, Codex, Hermes and 2 more | It needs a company account or workspace, an unofficial client, a public address, or breaks the terms. |

</details>

<details>
<summary><b>Models, thinking, cost</b> · ✅ 10, 🔧 5, ⬜ 1, ➖ 5</summary>

| | Feature | Seen in | Anka |
| --- | --- | --- | --- |
| ⬜ | Uses models from big cloud providers | Claude Code, Codex | Will add Amazon Bedrock and Google Cloud Vertex; a gateway that speaks the OpenAI protocol works now. |
| 🔧 | Asks a stronger model for hard decisions | Claude Code | Picks a model per job and retries with another; will let the model ask a stronger one mid-task. |
| 🔧 | Picks a model automatically for each request | Kilo Code | `/model auto` picks a model for you, free; will also choose by the kind of request. |
| 🔧 | Retries when the model connection goes quiet | Kiro CLI | Gives up on a silent connection and tries again; will say after a minute that the model is quiet. |
| 🔧 | Lists the models you can choose from | Kiro CLI | `/model` lists the models; will add a command that prints them for scripts. |
| 🔧 | Works with dozens of model providers | Goose | Works with nine providers and any OpenAI-protocol server; will add Bedrock and Vertex. |
| ✅ | Shows usage per day, model and project | Kiro Crew | `anka usage` shows usage per day, model and project. |
| ✅ | Keeps repeated context cheaper to send | Pi | Caches repeated context for Anthropic and OpenRouter models, but not for a long time. |
| ✅ | Shows what a conversation has cost so far | Claude Code, Kiro CLI | `/usage` shows a conversation's cost, and `anka usage` shows totals and budgets. |
| ✅ | Sets how hard the model thinks, per session | Claude Code, Kiro CLI, Pi | `/effort` sets how hard the model thinks for a session. |
| ✅ | Switches to the next free model by itself | several | Free model sources take over from each other automatically. |
| ✅ | Waits out a usage limit and carries on | Kiro Crew | Says when a usage limit comes back, waits, and goes on by itself. |
| ✅ | Runs models on your own computer | Kiro Crew, Pi | Runs local models through Ollama, llama.cpp, and endpoints such as LM Studio. |
| ✅ | Switches models mid-chat, keeping the conversation | Codex, Crush, Kiro CLI and 1 more | `/model` switches models in the middle of a chat and keeps the conversation. |
| ✅ | Retries a dropped network connection | Kiro | Retries dropped connections and limits the wait for each read. |
| ✅ | Shows the model's thinking as it comes | Kiro CLI | Shows the model's thinking as it comes, with the effort level you set. |
| ➖ | Uses a chosen model for each kind of job | Amp | A model per job is set in your settings; other makers' chat sign-ins are not offered. |
| ➖ | A small model picks the next step each turn | Kiro Crew | A second model before each step costs time and money; Anka routes once, for short lines. |
| ➖ | Faster answers at a paid speed | Amp, Claude Code, Codex | A paid speed exists only with some providers; pick a quick model instead. |
| ➖ | Sends use data and feedback to the maker | Kilo Code, Kiro Crew | Anka sends no use data at all. |
| ➖ | Hosted models with no data kept by the provider | Crush | It is one provider's offer, not a feature of the agent. |

</details>

<details>
<summary><b>Teams, company, embedding</b> · ✅ 2, 🔧 5, ⬜ 1, ➖ 11</summary>

| | Feature | Seen in | Anka |
| --- | --- | --- | --- |
| ⬜ | Shows diffs inside JetBrains editors | Claude Code | Will reach JetBrains through the editor protocol ACP; that path is not yet tried. |
| 🔧 | Works inside an editor with approvals and diffs | Crush, Kiro CLI | Handles approvals, plans, diffs, modes and loading in the editor; will add a model choice. |
| 🔧 | Lets other programs start and cancel work | Crush, Kiro Crew | Lets an editor or script submit, look at and cancel work over an API; will add streaming and conversations. |
| 🔧 | Gives a separate exit code for each failure | Kiro CLI | Exits with 0 on success and 1 on failure; will tell apart what failed. |
| 🔧 | Runs the agent from your own code | Claude Code, Cline, Codex and 3 more | `anka run` with events and a REST API; will add a library that returns promises. |
| 🔧 | Works in your editor with diffs and a panel | Claude Code, Codex, Kilo Code | Has a VS Code panel with diffs and a light bulb; will add it to the Marketplace with plans and approvals. |
| ✅ | Runs inside your code editor | Crush, Goose, Kiro CLI and 1 more | `anka acp` connects to editors over the standard protocol; not yet tried in a real editor. |
| ✅ | Runs in scripts and CI without a screen | Amp, Claude Code, Codex and 4 more | `anka run` reads piped input and writes JSON, with an output schema and events. |
| ➖ | Requires people to approve changes per folder | Claude Code | Required approvals per path are the job of the Git host. |
| ➖ | Ships a branded build with its own presets | Goose | A branded build would carry the program's own brand. |
| ➖ | Admin controls and audit logs for companies | Amp, Claude Code, Cline and 1 more | These are administration tools for companies. |
| ➖ | Company rules that set limits for every user | Kiro Crew | Company rules would need an admin side that Anka does not have. |
| ➖ | Lets outside apps get your approval to act | Kiro Crew | The API is for one person on one computer, so outside apps get no rights. |
| ➖ | Runs other coding agents inside the same app | Kiro Crew, OpenCode | Anka runs its own agent; `anka bench` compares other agents. |
| ➖ | Pulls in outside services such as mail and tickets | Cline, Codex, Grok Build and 2 more | Outside services are reached through tool servers. |
| ➖ | Copies chat context into other web chats | Aider, Kilo Code, Pi | Its details were not read, so it is judged only by its name. |
| ➖ | Lets an admin set rules for each developer machine | Claude Code, Kiro CLI, OpenCode | Admin-set settings for developer machines are for companies. |
| ➖ | Builds and shares websites from a description | Codex | It is a product of its own, not part of a coding agent. |
| ➖ | Lets several people work on one shared setup | Kiro Crew | Several people on one Anka is a team setup, which Anka does not have. |

</details>

## Later

- Languages written from right to left.
- Working from the browser: `anka screen` stays a page to look at.
- Network access with approval on Linux.
- Several users and a public address for the API.
