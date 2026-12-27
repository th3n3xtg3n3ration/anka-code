# Known limits

What Anka Code cannot do yet, or where you should be careful. Version 0.39.

| Area | Limit |
| --- | --- |
| Tests | A change is as good as the project's tests. Behavior no test covers is not checked, and Anka only names new lines of Python, JavaScript, and Go that no test runs. JavaScript that is compiled for the tests, as Jest and most TypeScript setups do, is left out, and what ran in a Node process that was killed counts as not run. New tests are only checked for failing on the old code, not for covering every case. |
| Examples | The examples are written by the model from the request, so one can be wrong; the model is asked once to decide. Only Python, JavaScript (node:test and vitest) and Go are run, not TypeScript, and on Windows only Python. A statement the model leaves out is not tried. |
| Models | Results depend on the model. Free models can be slow, busy, or wrong; the test run catches only some of it. |
| Free models | One source taking over from another was tried with a stand-in server only; Gemini, Groq, Z.ai and Cloudflare were not yet asked with a real key. Limits and reset times are as read on 26 December 2026, and providers change them. |
| Limits in new code | Only comparisons, `and`/`or`, and defaults are tried the other way, a few per change. Some tries mean the same as the code, which costs a needless question to the model. |
| Standing orders | `anka always run` is one process per user and must be started by the login item. It looks every 30 seconds, so an order is up to 30 seconds late. A `when` watch takes its first look as the baseline, and that baseline is lost when `always run` restarts. Telegram news is not held back by quiet hours yet, and what `anka work` holds back is lost when it ends before they are over. Orders run only while the computer is awake; a sleeping computer runs a missed order once, when it wakes. The login item starts at the next login: nothing starts it now. Only macOS, Linux with systemd, and Windows with schtasks are written; their item was checked as text, not installed. |
| Page steps | `use_page` clicks and types in headless Chrome, one page at a time. It has no drag and no hover, and it does not play inside frames. A dialog is answered with OK. The cover check looks only at the one element a step acts on, so other overlaps are not checked. A page that never rests is left after five seconds. A kept test of a page on this computer runs in a turn only while a server that Anka started in the conversation runs. |
| A silent run | The notice after two minutes of silence counts events, not time spent on the model's side: a model that thinks for ten minutes without a single event is told once and not stopped. Anka does not stop it by itself. |
| Questions one at a time | `/ask-me` asks at most five questions, one at a time, and drops a repeat; "enough" ends it. The model decides what to ask, so it can ask what the code already says. Not tried with a real model. |
| A checkable goal | `/goal <aim>` (`anka/agent/goal_check.py`): the model proposes one sentence and one command, refused by the danger rules, run once to show it fails now. The command may still check the wrong thing, and a passing command is only a proof that the goal's command works, not that the goal is right. Read both before you say yes. |
| A quick spec | `/spec quick` gets the three files from one model reply, so a small model may write thin requirements: read them before you say yes. Not tried with a real model. |
| A design to start from | Only a text design file, or a picture when the model can see pictures, is accepted by the check. The design does not yet start a spec. |
| Long plans | A task with many steps runs in one conversation, which the model shortens by a summary when the window is 70% full (`Agent.compact`); each stage in a fresh conversation was not built, since that summary already keeps the user's requests word for word. Not measured on a long real run. |
| Comments on a plan | The plan of plan mode is commented by its numbered steps; a plan without numbers takes comments on the whole. The go holds only for the plan shown. The button in the window was not tried in a real window yet. |
| Waiting for you | With `unattended.ask` set to `park`, an unattended task that needs an action of yours waits, and keeps its copy of the work with a record of its steps. The answer goes on in that copy, and each kept step is checked again before it counts. A copy that is gone or damaged starts the task again, and says so in one line. Only a command outside the sandbox, an edit that a rule asks about, and a rule that asks are parked; a yes covers that one edit or command, and a package that is refused is not parked. Marked steps in a plan do not park yet. A parked task gives one desktop notice with its name and its question; the desktop window lists the question and takes the answer; there is no message to your phone. |
| Pausing a task | A paused task keeps its copy and its steps; when resumed it goes on in that copy, and each kept step is checked again before it counts. What you changed meanwhile is taken up, or joined when you and the task changed different lines of a file. For the same lines the task asks you, and nothing is overwritten. In a project without Git every file that both changed is such a question. Nothing it had written is applied, since changes are applied only as a whole after their tests pass. |
| Taking back an earlier request | `/undo N` works only when no later request built on the same lines; otherwise it changes nothing. After it, go back to an Anka older than 0.32 only with care: that version does not know such a take back. |
| Background commands | A request ends only when its background tests and commands that may change files have ended; Esc stops them. Keeping the computer awake was tried on macOS only. |
| Second look | The same model judges its own patch, so it can miss mistakes or raise false alarms. Off by default. |
| Benchmark | Thirty tasks, six small and twenty-four harder, mostly in Python, with some in JavaScript, Go, SQL and shell. They tell weak models from capable ones, not good ones from the best, and are not comparable with public benchmarks. Other agents (`--agent`) are not sandboxed. |
| Languages | Tests of Python, npm, Go, Rust, Maven, RSpec, Rake, Swift packages, and `make test` are found without settings, and Gradle on Linux; others need `validation.commands`. Packages must have been downloaded once. Gradle and .NET tests cannot run in the macOS sandbox, because they need local connections. Tests of Android projects and of Swift packages for iPhone are not run. |
| Code map | Definitions in languages other than Python are recognized by patterns, so unusual formatting is missed. Uses are matched by name, not by type; after an edit, at most four changed names are followed. Renaming goes by the name alone, so the model has to put back what means something else. |
| Own agents | They advise and cannot change files. `tools` in files made for other programs is ignored. |
| GitHub | `anka issue` needs the GitHub CLI and works with the remote `origin`. `anka ci` reads GitHub Actions only, not checks of other services. |
| `anka screen` | Read-only: approvals and changes stay in the terminal. A rename shows as one deleted and one new file. |
| Anka Desktop | Tried on macOS only. It shows what happened since the window was opened; earlier conversations are in the console. Linux needs GTK or Qt. The window is one column and is 420 px wide at least; the layout was checked at 420 and 1120 px in both looks, not in a real window on Windows or Linux. Settings are not in the window yet: change them in the console. A text sent while Anka works is taken by the work at its next step; a text the window refuses waits and goes when the work ends. **+** names a project file with @ and a command with / but does not list the names yet. The microphone is not there: voice input does not exist. The model that answers is shown when the engine reports it (a turn that has not started yet shows the chosen or default model). |
| Another way | `/fork` rebuilds the files of a request from the checkpoints. A file that changed by hand or by a command after a recorded change is named and asked about; a file no checkpoint ever touched is taken as it is now. Only the 50 latest requests keep their checkpoints; an older request refuses. Ignored files, symbolic links and submodules are not copied, and `/fork` works from the top folder of the project only. A copy of a copy is not made. |
| Plugins | Hooks and MCP servers of a plugin are left out and named. The download from Git has no size limit of its own; the plugin itself has. |
| Language servers | They must be installed already. Not on Windows, whose sandbox runs only Python tests. One that Anka found by itself and that stops answering is left out quietly; one from your settings is named. |
| Sub-agents | At most six per request. A local model works on their tasks one after the other. |
| `/goal` | The command runs in the sandbox, so it cannot need the network. Anka notices when the work changed the script that the command starts, but not what that script reads in turn. |
| `anka review` | Only committed changes, up to 150,000 characters of diff. Tried with stand-ins for GitHub, not yet on real pull requests. |
| `anka review-guide` | Orders Python files by their imports, and JavaScript or TypeScript by relative imports found with a pattern (a comment can match); other languages keep path order. Not tried on a real pull request. |
| Proof of a security finding (`anka/review_proof.py`) | Wired into `anka review` and `/review`: a finding is `proven` or `guess`. Only for a branch review; a pull request from others is never run. Only Python lines are traced; other files stay guesses. Not tried with a real model yet. |
| Label review | The label workflow is written and tested as a file; it has not run on GitHub yet. |
| `anka merge` | Only GitHub, through the GitHub CLI; not yet tried on a real pull request. A branch GitHub does not call clean is never merged, UNSTABLE included. |
| `anka scan` | The model judges each place once, and a real one may get a proof test. Patterns look at one line, so a finding can be a false alarm; a model can be wrong either way. Not tried against a large real project or a real model. |
| Code hosts (`anka/code_host.py`) | GitHub through its CLI, as before. GitLab: read a merge request and post a review, against a stand-in server only; not tried against gitlab.com. The token is read from `GITLAB_TOKEN` only, not from the key store. A GitLab of one's own is named only in `GITLAB_HOST`; the settings file is not read for it yet. Bitbucket and Azure: see their rows. |
| Bitbucket (`anka/host_bitbucket.py`) | Not tried against the real service. Reads and reviews a pull request; each comment is a separate comment, not one review; no merge. The token comes from `BITBUCKET_TOKEN` only. |
| Azure DevOps (`anka/host_azure.py`) | Not tried against the real service. Reads and reviews a pull request as threads; no merge; the organization address is dev.azure.com only (no older visualstudio.com addresses are tested). The token comes from `AZURE_DEVOPS_TOKEN` only. |
| GitLab (`anka/host_gitlab.py`) | Not tried against the real service. Only reviews and reads a merge request; no merge, no issues, no CI. |
| `anka acp` | Not tried in a real editor yet. |
| Notes | Kept by the path of the project, so a moved project starts without them. Anka 0.32 and older drop the notes that carry a proof when they write the file. |
| `/when` | Works only while the console is open, and ends after 24 hours or 20 starts. It cannot watch web addresses. A command to watch needs the sandbox. |
| A project's own files | Anka asks only in the console, not in `anka run`, pipes, the desktop or an editor. A yes counts for the files as they were then; one that changes while the console is open is asked about at the next start, except instructions in folders below, which wait for that. |
| `/new private` | What you ask still goes to the provider of the model, and stays there by its rules. The changes to files stay, and cannot be undone after it ends. If Anka is killed, its temporary folder goes at the next start, on Windows two days later. |
| `/resume delete` | Commits, exports, notes and anything a provider kept are not touched. |
| `/all` | A queued task cannot be cancelled there; `anka queue cancel` does. |
| Commands in other languages | The help screens (`anka --help` and each command's `--help`), option names and option descriptions stay English, as do the messages that Click and Typer write themselves, such as `Usage:` and `Missing argument`. Commit messages, GitHub comments and the requests sent to models stay English. Task status words in `anka run` and `anka work` output are translated, but a value that a plugin or a model wrote is shown as it is. |
| `anka telegram` | Telegram itself can read the messages, and they are not end-to-end encrypted. Messages sent while Anka is not running are not answered. Tried with a fake Telegram server only, not yet with a real bot. Stop reaches the queue only, not repeated tasks. A news message can be up to about 10 seconds late. `off` deletes the token here; only BotFather can revoke it. |
| Console actions by plain words | The tool names 30 actions; the others are found by `other`, from the words of their names, descriptions and examples, and by one short question to the model when those do not decide. Measured once with the local model hezarfen-llama3-2-16k on 32 sentences: 14 right, 15 before the change; near misses (requests for code work) were 0 of 8 right, and such a request can still start a step that changes files, as it could before. A step the user did not name in words is not checked again by the route. |
| Languages of the console | Translations other than Turkish and English were written by a model and not yet read by native speakers. Corrections are welcome in `anka/cli/languages`. Languages written from right to left are missing. |
| MCP servers | `/mcp add` reads commands, addresses and JSON by rules only; plain words are refused, not given to the model. Only a program on this computer, or a launcher such as `npx`, `uvx` or `python`, or a path, is accepted. A key is only kept out of the file when it is written as a variable; the console does not keep keys for servers. The built-in list was checked in December 2026: each package and address exists. The servers themselves were not all tried. Questions from a server were tried with a local fake server and a stand-in screen, not in a real terminal with a real server. `/config` cannot change servers; only `/mcp add`, `remove` and `restart` do. |
| Pages | `look_at_page` sees the page as a headless Chrome shows it one second after the load event. Scripts that wait longer, clicks, logins, and hover states are not covered. Layout checks find only width and cut-off text; overlapping elements are not checked. |
| Browse | One browser per conversation, kept between requests and opened again at the last address after an idle close, Esc, or `/clear`. Sites are asked for by name, not by pattern; a site that a link or a redirect reaches is blocked and named, and only asked for when the model opens it. Text typed into a site is asked about unless the user wrote it in this conversation. A site's scripts and pictures from other public hosts load through Anka's proxy, which checks each name's address; the proxy asks for no password, only listens on this computer on a random port while the browser runs, and forwards only public names on port 443. A plain `http://` address is opened as `https://`; a site without a secure address, or on another port, does not open. A button outside a form is asked about by its words only, so a script behind a harmless word can still send. Not done: a visible window to sign in (the browser is headless; sign-in pages are left to you), a live view of the page, and frames of other hosts are not loaded. A form that really sends was tried with stand-ins only. Tried on the real browser with python.org, a Wikipedia search with Enter and a followed link, and a page of a content delivery network; no other sites. A closed console left no browser behind in the pseudo-terminal test with a project page. Tried with a local shop page and a small local model only for the measurements. |
| fetch_url | A name must resolve only to public addresses, and the connection goes to the address that was checked; each redirect is checked again. An address written as a number, or localhost, that the user approved is fetched as before. Not checked: the pictures and scripts of a fetched page. |
| Page picture | Only the window, not the whole page. Large pictures are sent as JPEG; if still over 3.5 MB, none is sent. |
| Phone width | Without a viewport tag, a page is laid out at 980 px on a phone, as on a real phone; the check reports that width. |
| Pictures | A model that cannot see pictures gets the page's text only, after one refused request. |
| Browsers | Tried with Google Chrome on macOS only. Chromium, Edge, and the Linux and Windows paths are found but not yet tried. |
| PDF | Text only: no pictures, and tables lose their shape. |
| Word, Excel, PowerPoint | Text only: no pictures, charts, comments, footnotes, headers or footers, and no macros. Excel numbers come without their format (0.25, not 25%); dates come as dates. Office files are never changed. |
| Notebooks | A cell is emptied, not removed, when Anka deletes its text. Cells are not run, and outputs are shown short. |
| Linters | Only new lines of a linter's output count as new problems, so an old problem can show up again when its text changes. |
| Imports | After an edit, Anka names the files that import the changed one, for Python, JavaScript, and TypeScript only, judged by their import lines. |
| Linux | The sandbox needs bubblewrap. Ubuntu 24.04 blocks it by default (`kernel.apparmor_restrict_unprivileged_userns`); `anka doctor` shows whether it works. Commands with access `net` are refused, so package downloads need access `full` or your own shell. |
| Git on Linux | A command in the sandbox cannot change existing Git data, but it can create a new `.git` folder where there is none. |
| Network access | Access `net` works on macOS only, with port 443 of the names in `sandbox.allowed_hosts`; other ports, addresses, and names that resolve to private addresses are refused. Anything a command sends to an allowed host leaves your machine, so such hosts are a way out for data as well as a way in. |
| Windows | Only the tests of Python projects run in a sandbox, always on a copy. Projects that also have other tests are not tested, and every command needs your approval. A change that cannot be tested is not applied by `anka work` unless you add `--allow-untested`; `anka run --approval-mode Autonomous` does apply it. Tested automatically, but hardly used by people yet. Use WSL for everything. |
| Sandbox on Windows | What it keeps in, and what not, is listed [below](#the-sandbox-on-windows). |
| VS Code | One task at a time. Closing or reloading the window forgets the conversation and changes that were not applied. Changes to existing tests, web search, and commands that need approval belong in the console. Not in the Marketplace yet. |
| `anka run`, `anka work`, API | They work on a copy without the Git history, the network, or files Git ignores, and cannot install anything. Tasks that need one of these belong in the console. |
| `anka watch` | Affected tests are chosen for Python; for other languages all tests run after each save. Tests that pass only after others have run can show a false failure; `a` shows the truth. A file that is written all the time and that Git does not ignore, such as a log, keeps restarting the tests. |
| `/undo` after commands | Files over 1 MB come back only where the disk can clone files (APFS, Btrfs, XFS) and the project is on the same disk as `~/.anka`; elsewhere Anka names them, as it does beyond 256 MB of smaller files. Copies use at most half of the free space, and large files in old restore points at most 5 GB, oldest deleted first. Hidden files and files Git ignores are not covered. What you save yourself while a command runs counts as its work. |
| Large projects | The tools look at the first 20,000 files. A search for plain text in a Git project covers all of them. |
| Parallel tasks | Each one is its own conversation and uses your model limits; free and local models often answer only one request at a time. Their steps are shown when a task ends. The API works on one task at a time. |
| API | One token and one workspace. Not meant for several users or a public address. |
| MCP | Tools, prompts, and resources; prompts and resources only in the console, and only once the servers have started (first request or `/mcp`). Resources are read as text only; pictures and binary data are left out. Signing in (`anka mcp login`) works with services that register programs by themselves or give you a `client_id`; it has only been tested against a stand-in, not yet with real services. The older SSE transport is not supported. `/undo` does not take back what such a tool did. Unattended runs use only the servers you name, and their tools that say they only read, or that you allowed. |
| Projects of others | MCP servers that you have set up start in the project folder, so one started with `python -m` or `npx` may load a program of the same name from there. Look at a stranger's project before you use such servers in it. |
| Certificates | Commands cannot read `.env`, `*.pem`, and `*.key` files of a project, nor move or delete the folders around them. |
| Programs | They run outside the sandbox and only while the console is open. One that detaches itself completely keeps running. Files they change are not covered by `/undo`. |
| Pictures | The model must be able to see. PNG, JPEG, GIF, and WebP up to 3.5 MB; macOS shrinks larger ones. Stored conversations keep only their names. Tasks in the queue cannot have any. |
| Web search | Without a key, only Stack Overflow. `anka run`, `anka work`, and the API do not search. |
| Copies brought together | A repository that defines filters or merge drivers in its own config is refused; Git LFS is not supported. Symbolic links are not brought in. Filters of your own global Git config still run in Anka's Git calls. On Windows only Python tests run on the result. |
| `anka usage` | Requests that fail or are stopped midway are not counted, although a provider may bill them. It is no invoice. |
| Own model servers | They count as free unless you state their prices, so a budget does not stop them. |
| A killed `anka work` | A worker whose process has gone is recognized at once; a pid that another program has since taken looks alive until the 60-second heartbeat runs out. |
| Talking while Anka works | A message typed meanwhile reaches the model at its next step, as before; no extra note was kept: three such notes (answer first, pointer to the last answer, reminder of the open work) were measured with a small local model on twelve scripted talks in three rounds and did not change the passes (16 of 36 with them, 18 of 36 without, the difference only in a talk without a message during work). |
| Long conversations | A summary made without a model, used when no model gives a usable one, keeps the requests word for word only as far as the window allows; longer requests are shortened, and what the model saw is still in the saved conversation. A summary is accepted only if it is not empty and not far shorter than what it replaces. Kept results are stored up to 2 MB each. They go with their conversation when `/resume delete` removes it. |
| Notices | On Windows a notice is only the bell: no desktop notice is sent there yet. The result text counts tests only from the summary lines of pytest and jest, so a runner with another format says "tests passed" without a number. A sound on Linux needs a `notify-send` whose help names `--hint`; without one the bell rings. |
| Helpers | The goal has no command: it ends when no follow-up is left, a round fails, or 5 rounds are done. Two windows at once are kept apart by a lock file; a task "doing" whose process has ended is open again at the next run of that helper. Secrets are caught by pattern, so a word with a colon can be refused by mistake. `/helper new` writes the file from the model's words: read it before you say yes. The notes of a helper are shown to `ask_agent` only, not to other runs. The cost on a helper's page adds up the runs of its tasks as Anka counted them; a run that fails before any model call shows none. The page does not list skills yet. A moved helper keeps its file, notes, goal and open tasks, not its finished tasks or their cost; it is moved by `anka helper export` and `anka helper import`, the console and the plain sentences above, and a helper of a plugin cannot be moved. `/helper all` costs what its helpers spend; its joint answer is one more model call that is not counted in the helpers' budget. Its helpers read the project and their notes; no answer changes a helper's notes or tasks. The plain sentences cover the phrasings above only; other words go to the model, which may not pick the action. A helper cannot search its own notes: all of them, at most 40, go into each of its runs. A helper run from the command line or the console has no parent agent, so its file's servers are not granted there; a `write` sub-agent keeps the default tools of its mode. MCP tools of a helper have not been tried against a real server. | There is no model for a small question yet: the kinds are plan, write, review and subagents. Stopping a sub-agent or a background helper goes by its number or, for a background helper, the one that runs; a repeat is refused only when the task text is the same after spaces and case are ignored, not when it means the same. The plain sentences for the helpers are in English and Turkish only. |
| Comments that start work | `anka watch --comments` reads the comments of Python by its tokens, and of a few languages with `#` or `//` at the start of a line; there, a line of a long string that begins with the sign counts as a comment. A comment behind code and a block comment are no requests. Git is asked for the history of the file; when that takes more than 10 seconds, the comment is not started. A patch put in with `git apply`, or another program that writes into the folder, can still start a request; a change waits for your yes. |
| Parts | The model says which files each part touches, and may be wrong: then two parts can conflict, nothing is brought in, and `/parts again` does the later one anew. The parts start from your last commit, so uncommitted changes are not in them. A plan has six parts at most, and a new goal replaces the last plan; the copies of the old one stay. |
| Backup | Keys are found by their shape, by the word in front of them, and by the variables of this computer; a password in a plain sentence of a conversation is not found. Files with keys, and the trust you gave to projects, are not in a backup, so on a new computer you enter and give them again. |
| Window | Hiding on close was tried on macOS only. While the window is hidden there is no icon for it: `anka desktop` brings it back. |
| Recipes | A step without `agent` changes files: it runs alone, even when it does not need the others. The project's tests judge it as they judge any task, and its `check` comes on top of them; a step with a `check` may also run in a project without tests. On Windows a `check` has to be a Python command, such as `python -m pytest -q`, because only those run in the sandbox there. A failure gives the next try its output, as often as `tries` says; a step that still fails is taken back newest change first. A change that cannot be taken back (the files changed meanwhile) is kept and said so. In the console each writing step is one turn of the chat: `/undo` takes back the latest turn only, so a step that needed several tries has several checkpoints, and undoing an older one is by hand. `/recipe new` and `anka recipe new` write a recipe from words; the model may write a file that does not do what was asked, so read the plan before you say yes. |
| Plan comments | Steps are the numbered lines of the plan, so a plan without numbers gets only comments on the whole plan. A comment typed while the plan is being made again waits for that turn to end. The desktop window and editors (ACP) keep a plan in memory too: a restart loses it. Their go is the same rule as the console's, and the window shows only one button under a finished plan. |

## The sandbox on Windows

Tests run in an AppContainer without any capability, with a restricted token, in a job. No
administrator is needed. Before Anka uses it, it tries on your computer whether it holds, once a day
and after each update of Windows; if anything gets out, or in doubt, there is no sandbox.

Tried with programs that attempt it, as a normal user on Windows Server 2025 (Intel/AMD) and
Windows 11 (ARM):

- **Writing:** only in the temporary folder of the run. Not through junctions, symbolic links, hard
  links, streams, or network shares.
- **Reading:** nothing in your user folder but that copy and Python itself. Not your part of the
  registry, where `setx` puts keys, not the Windows credential store, not the memory of Anka.
- **Network:** no connection to the internet, to other computers, or to programs on your own computer;
  no names are looked up. Programs of the same run can talk to each other.
- **End:** everything a run started ends with it, also when Anka is killed.

Not covered:

- What every program may read stays readable: Windows itself, `C:\Program Files`, variables set for the
  whole computer (`setx /M`), and folders that somebody opened to all apps.
- The names of running pipes and similar things can be seen. Mistakes in Windows itself can let a
  program out. Memory, processor time within the time limit, and disk space are not limited.
- Anka adds two entries to the ACLs of the folder of Python and of the project's `.venv`, and takes
  them out when it ends. If it is killed, the next start does that. Until then they stay; they name
  nobody but the containers of that one run of Anka.
- Python must belong to you, as from python.org, uv, or in a `.venv`, or be installed for everybody in
  `C:\Program Files`. Elsewhere, and with Python from the Microsoft Store or with more than 60,000
  files, tests do not run.
- Git, Node.js, shells, and other programs a test starts may fail inside, so a test that needs them
  can fail there and pass outside. Python started with `-I`, `-S` or `-E` lacks the help Anka gives it
  for temporary folders and pipes.
- Windows 10, Windows 11 on Intel/AMD, and computers managed by a company were not tried.

Security boundaries are described in [SECURITY.md](../SECURITY.md).
| Talking while Anka works | A message typed meanwhile is read at the next step. Whether it is a stop word or a question is decided by rules, not by the model: a stop word ("stop", "enough", "yeter", "dur", "bırak") stops the work as Esc does, and a question is answered at once without tools, and only when the whole message is one. Messages in other languages, and a question that asks for something, are taken as words for the request. A turn answers at most eight questions, one at a time; a question that gets no answer goes into the request. Measured with the local model hezarfen-llama3-2-16k over 12 scripted talks, three rounds, 36 talks: 15 passed before, 23 after. The stop words went from 0 of 6 to 6 of 6, and the order talks did not change. Questions were answered in words in 9 of 12 talks, but only 1 of 12 passed the talk's own check: the model answers in English to Turkish questions and often writes its next call as text. Answers in the editor and the window come as the same messages; not measured with a real editor or a real window. |
| Long conversations | A summary made without a model, used when no model gives a usable one, keeps the requests word for word only as far as the window allows; longer requests are shortened, and what the model saw is still in the saved conversation. A summary is accepted only if it is not empty and not far shorter than what it replaces. Kept results are stored up to 2 MB each. They go with their conversation when `/resume delete` removes it. |
| Notices | On Windows a notice is only the bell: no desktop notice is sent there yet. The result text counts tests only from the summary lines of pytest and jest, so a runner with another format says "tests passed" without a number. A sound on Linux needs a `notify-send` whose help names `--hint`; without one the bell rings. |
| Helpers | The goal has no command: it ends when no follow-up is left, a round fails, or 5 rounds are done. Two windows at once are kept apart by a lock file; a task "doing" whose process has ended is open again at the next run of that helper. Secrets are caught by pattern, so a word with a colon can be refused by mistake. `/helper new` writes the file from the model's words: read it before you say yes. The notes of a helper are shown to `ask_agent` only, not to other runs. |
| Comments that start work | `anka watch --comments` reads the comments of Python by its tokens, and of a few languages with `#` or `//` at the start of a line; there, a line of a long string that begins with the sign counts as a comment. A comment behind code and a block comment are no requests. Git is asked for the history of the file; when that takes more than 10 seconds, the comment is not started. A patch put in with `git apply`, or another program that writes into the folder, can still start a request; a change waits for your yes. |
| Parts | The model says which files each part touches, and may be wrong: then two parts can conflict, nothing is brought in, and `/parts again` does the later one anew. The parts start from your last commit, so uncommitted changes are not in them. A plan has six parts at most, and a new goal replaces the last plan; the copies of the old one stay. |
| Backup | Keys are found by their shape, by the word in front of them, and by the variables of this computer; a password in a plain sentence of a conversation is not found. Files with keys, and the trust you gave to projects, are not in a backup, so on a new computer you enter and give them again. |
| Window | Hiding on close was tried on macOS only. While the window is hidden there is no icon for it: `anka desktop` brings it back. |
| Recipes | A step without `agent` changes files: it runs alone, even when it does not need the others. The project's tests judge it as they judge any task, and its `check` comes on top of them; a step with a `check` may also run in a project without tests. On Windows a `check` has to be a Python command, such as `python -m pytest -q`, because only those run in the sandbox there. A failure gives the next try its output, as often as `tries` says; a step that still fails is taken back newest change first. A change that cannot be taken back (the files changed meanwhile) is kept and said so. In the console each writing step is one turn of the chat: `/undo` takes back the latest turn only, so a step that needed several tries has several checkpoints, and undoing an older one is by hand. `/recipe new` and `anka recipe new` write a recipe from words; the model may write a file that does not do what was asked, so read the plan before you say yes. |
| Bug report | `anka bug-report` redacts keys and the home folder, but it cannot see every secret a log line might hold; it shows the report first and writes it only into the Anka folder or `--file`. The log is the last 200 lines of `anka.log`. Nothing is sent by it. |
| Feedback | A decision: Anka collects no usage data and sends no telemetry, now or later without a new yes from the user. `anka feedback` and `/feedback` write the words and the bug-report facts to a file. Only after a yes do they open a new issue on the project's GitHub page in the browser, with the words (cut to 1,000 characters), the version, and the system name; no log, no paths. The user presses send there. |
| Changes | `anka changes` reads the changelog shipped in the installed package (`anka/guide/CHANGELOG.md`). A copy built without it names the web page instead. The release notes are only as complete as the changelog. |
| Outdated settings | `anka config outdated` finds only defaults that were recorded in `RETIRED` (anka/cli/outdated.py). The list is empty today, because no default of a current setting has changed; a future change must add its entry, or it is not reported. |
| Log detail | `log_detail` changes how much `anka.log` holds at the next start. `info` writes Anka's routine steps; those do not contain requests or answers, but a future message might name a file. Keys are masked on writing and again in the report. |
| Experiments | None is in progress. A new part is a field of `ExperimentsConfig`; its switch is off until `/config experiments.NAME on`. The on and off path has no part to test yet. |
| Models list | `anka models` and `/models` list the models of keyed providers, configured servers and local Ollama. They do not check that a model works, and a server's models are read over the network as `/model` does. |
| Kiro import | Checked on 27 December 2026 against Kiro's public documentation (kiro.dev, configuration and custom-agent references): servers are read from `~/.kiro/settings/mcp.json` (`mcpServers`), agents from `~/.kiro/agents/*.json`. Not checked: Kiro's later versions, the workspace `.kiro` folder, Markdown agents (not read), `disabled` servers (refused and named), `toolAliases`, `keyboardShortcut`, `welcomeMessage`, and files that Kiro writes elsewhere. Agents keep only name, description and a plain prompt; their tools, model, permissions, hooks and servers are never copied. |
| Exit codes | Codes 0 to 10 are documented in `docs/usage.md`. A script that stops on any non-zero code still works. Bad options exit 2, not a separate code; `--continue` with an unknown task still exits 1. Interrupted runs exit 9. |
| Fixed replies | `--model fixed:FILE` is accepted only on the command line of `anka run`. A project's settings, roles, fallbacks, a saved or typed choice, and ACP or the window refuse it. Replies are read in order; when they run out the run fails. Each `anka run` starts again from the first reply. |
| Plain sentences | The console sends a sentence to the model to pick an action from a list. The new examples for bug report, changes, outdated settings, models, Kiro import, feedback and the log detail were not measured with a capable model: the only model available on this computer, qwen3:4b, passed 33 of 108 of the existing examples before the change and about 36 after, so it cannot measure the list. Measure before a release. |
| Feedback issue in the browser | The browser opens the GitHub page with the words in the address; the address is kept in the browser history. Anka cannot check that the page opened or that the issue was sent. |
| Python 3.9 | The tests of everything this part touched pass on Python 3.9 and 3.12, except the nine languages other than Turkish, which are not translated yet. The guide and limits are not checked on 3.9 beyond that. |

## Private files

`private_files` in your settings (globs such as `*.csv`, `secrets` or `clients/*`) hides files from
the model: reading, search, the file list, the code map, `@file` attachments, pages, instruction
files, and the output of `git_diff`. A project's `.anka.yaml` can only add to the list, and only
after you said yes to that file. Where it cannot hide them:

- A command with full access can read any file, so look at it before you say yes. On Windows, and
  on Linux without `bwrap`, every command is one of these.
- With private files set, `run_command` refuses `git show`, `git cat-file`, `git blame`,
  `git grep`, `git diff`, `git stash` and `git log -p`, because git reads committed files from its
  own store, which the sandbox does not hide. Use `git_diff` or `read_file` instead. This is a
  check of the command's words: a script written to get around it could still read old versions
  that were committed. A file that must stay secret does not belong in the repository.
- The list is read when a conversation starts. A mistake in a settings file never opens the files:
  when the list cannot be read, all files are closed until the file is right again.
- The screen (`anka screen`) and Anka Desktop show the diffs of changed files to you, as before.

## Dangerous commands and locked folders

- The refusals read the words of a command, as the shell would split them, but not what a
  script in the project contains: a `./clean.sh` that runs `rm -rf /` is not seen. A variable
  whose value is not known (`rm -rf $DIR` with `DIR=/`) is not seen either.
- A relative path such as `../..` is read only with the folder it starts from; the command rules
  do not know that folder, so there it is not refused.
- A forced push or the deletion of a branch is refused when the command names `main` or `master`.
  Forcing another branch is asked about, and so is `git push --force` without a branch name.
  Other default branch names (such as `trunk`) are not recognised.
- What a pipe hands over is not seen: `echo / | xargs rm -rf`.
- `reboot` is not refused; it is not a turning off.
- The words that /undo cannot take back are listed; a command that destroys work another way is
  not named.
- An address is checked for a secret by the redaction patterns Anka uses on the screen, and for a
  run of more than 200 characters of base64, hex or percent-encoding. A long path of letters and
  slashes can be asked about by mistake.
- `never_write` is enforced for commands on macOS (sandbox-exec) and on Linux with `bwrap`. On
  Windows, commands are not restricted by it; the editing tools still refuse. This was not tried
  on Windows.
- `never_write` does not reach a command run with full access (outside the sandbox, with your own
  rights), nor a program started with `start_program`, nor the language servers, which run in the
  sandbox but without the read-only list. The editing tools still refuse edits everywhere.
- A `never_write` pattern is checked against the files that exist when a command starts. A file
  that a command creates and that matches a pattern is not stopped during that same command.
- Running as administrator is detected from the process: a root process on macOS and Linux, and
  `IsUserAnAdmin` on Windows. It is only a warning; Anka still runs.

## The console screen

- The head is one line: the mascot, Anka, the folder and the branch. A newer version is told once
  for each version, in one grey line under the head; `/status` has the version and the update. The hints about commands show only in a first conversation.
- The quiet line under the box shows the permission mode on the left and the short name of the
  configured model on the right. It names the configured model, not the one that answered: no
  answering model is recorded yet. A `status_line:` you set replaces it.
- The line about the work is a single line with no timer, and the steps that went well are not
  listed; `Ctrl+T` and `Ctrl+O` show them. A timer for a long command is in the panel.
- The time after the answer is shown as the console has always shown durations (`12.3s`, `2m 05s`),
  not in words such as "12 sn".
- `system` reads the terminal background only from `COLORFGBG`, which some terminals set. Otherwise
  it uses colors that read on both white and black, which are not the bright colors of the dark
  look; `/theme dark` brings those back.
- Some languages still lack the new texts of the look and the console, and show English.

## Keys, the status line and reply styles

- Keys are read at start: a change in `keys:` takes effect with the next start. Only Ctrl+letter
  can be given. A key that the terminal or a built-in shortcut of the input box
  already uses is not checked against those; the one given wins in the box.
- Hints on the screen, such as "Ctrl+O shows all", name the default keys; `/keys` names yours.
- A reply style changes the answers to you and `/btw` only. Helpers, checks and compaction do not
  get it. A style is wording, not a rule: it cannot give a right, and the model may still ignore it.

## Packages

- The well-known lists are written by hand: about 300 names each for PyPI and npm, 100 for
  crates.io. A look-alike is a guess from spelling. A correct name that is close to a known one
  (a real package next to a famous one) is asked about too.
- Go, RubyGems and Packagist have no look-alike list; only the online check looks at them.
- Manifest edits are checked for look-alikes only. Known holes come from installs and from
  `anka packages check`.
- A name that is written with a variable or a pattern cannot be read; the question says it is not
  checked. Code run by an interpreter, such as `python -c`, is not looked into.
- Without an exact version, only holes that have no fix yet are shown: the newest version is what
  would be installed.
- With `online`, the names are sent before the question whether the command may run.
- Lock files are read with simple text rules, not with full parsers.

## The record of calls

- `/record` is kept by Anka on your computer, and only you can read it. Anyone who can write your
  data folder can change it; it is no proof against an administrator or a program you run outside
  Anka.
- Only the name of a call and its command, path or address are written, cut short and masked. A
  command that hides a key in its own text, or a key that no name shows, may still appear once.
- A line cut off by a crash is skipped by the reader. Nothing is sent anywhere.

## Answers that last

- "Yes, for an hour", "for a day" and "until Anka is closed" are kept by your data folder, judged
  by the latest time Anka has seen, so a clock set back does not extend them. A clock set forward
  ends them early; nothing is extended by it.
- "Yes, and stop asking about files in a folder" covers only the files directly in that folder, not
  its subfolders. It never covers a deletion, a file a rule of your settings asks about, or a file
  with a warning from the package check. Edits in a folder stop being asked about in ask mode only.
- A request that /undo cannot take back, such as a reset of Git, is asked each time: no "always" is
  offered for it.
- "Yes, always" counts at once. A rule you want to check first can be tried for a week with
  `/permissions try RULE` (for example `/permissions try write:pytest -q`): while on trial it does
  not count, each call it would have allowed is counted, and `/permissions` shows the count. After
  the week you are asked again, and a yes then makes it count. An "always" at any time ends the trial
  and counts at once. A rule that is already allowed for
  good cannot be put on trial; take it back first. A timed yes ("for an hour") counts even beside a
  trial.
- "Yes, for 4 hours: every command in the sandbox" lets commands that may change project files run
  without a question for four hours. Commands with full access, commands that reach outside the
  sandbox, deletions and commands /undo cannot take back are still asked. Each such command shows the
  minutes left; `/permissions` shows the same time.

## Known bad add-ons

- An add-on whose name, source or file is on the list is not installed, and an update that brings
  one in is refused. The list is `known-bad-add-ons.txt` in your data folder (lines `name:`,
  `source:` or `file:` with a SHA-256), plus the entries shipped with Anka. The shipped list is empty
  for now: Anka does not yet ship a checked list, so the check only knows what you write down.
- Nothing is sent anywhere for this check. A bad add-on that is not on the list is not found.

## Hosted models and your data

- Anka does not know what a provider keeps. The answer is what you write in `privacy.providers`;
  the shipped table is empty, so a provider is "unknown" until you say so.
- The setting is checked for every request, wherever it comes from: the console, helpers, `anka run`,
  reviews, the editor and the desktop. A model it refuses is not sent to, including each source the
  free chain may move to. The refusal says which setting it is.
- The setting is read from your own settings file only; a project's file cannot loosen it. A file
  that cannot be read counts as `no_data_kept`.
- The desktop still lists the models of all your keys; the list is not yet filtered, but a request
  to a refused model is refused.

## Saved secrets

- Today the store is useful only for commands that need no network: a command that calls an API
  with a token is refused with the secret. Network access per host with a secret is not built.
- A value is saved only in the system's key store. Without one, nothing is saved, and
  `anka secret` says so. Tested here with a file-backed store standing in for the key store, and
  with the null store; the macOS keychain, Linux secret service and Windows store were not tried.
- Only a sandboxed command without network gets a secret; a command that needs the network, or runs
  with full access, is refused with the secret. The model sees the name, never the value.
- Saving a value is a terminal command, `anka secret set NAME`, not a sentence in the console: a
  typed value would be shown in the input and in the history.
- Every tool's text is masked for the exact value: what a command prints, what a file says, what a
  page or a search gives. A command that changes the value first (encodes it, reverses it, or
  writes it in pieces, such as one character a line) is not found, and its text can show. After a
  command ends, each file it changed is checked for the value and named, by its name only, when it
  holds one. A file changed by the agent's own edit tools is not checked.
- A value is read from the key store once per session, at the first tool result. A value saved
  while the session runs is added when it is used. Without a key store nothing is read, and the
  calls go on.
## Notes about you

- Notes about you (all your projects) are listed, changed and removed in `/memory`, but `/memory check` does not look at them: nothing in a project shows that one is gone or doubled.
- `/memory history` and `/memory restore` cover the project's notes only.
- They are not searched by meaning; the whole list is in the model's instructions, up to 20 notes.
- Pointing back finds words by shared word beginnings, not by meaning: "the price" does not find "cost". Only the newest 200 conversations of the folder are searched, and a conversation over 20 MB is skipped. Turkish endings are cut by the first five letters, so a short word can match a different one.

## Folders outside the project

- `/folder` searches text only, and only the folders you add. Office files, PDFs and documents are not read yet.
- The model searches these folders only with the search tool's `where: added`, as plain words that must all be on one line; a search with no `where` never reads them. Office files and PDFs are not read.
- Up to 2,000 files and 300 KB a file are read per search; `find` shows at most 50 lines.
- `/sources` lists folders first and pages after them, and numbers them in that order; the old `/source` and `/folder` keep their own numbers.
- The plain sentences (`/sources`, `/forget`, `/memory about`, `/memory personal`, `/rule`, `/skill`, `/overview`, `/guidance`) are matched by fixed patterns in English and Turkish only, and not in the other languages. Other wordings go to the model, which cannot run these commands: it is not told about them.
- `/forget` matches words against each note's text; when several notes hold the words, it asks which one. A note can be taken back with `/memory history`.
- Guidance is fitted to a quarter of the model's window, in characters at four to a token; the window of a model that does not report one is taken as 32,000 tokens. The instruction files keep their own fixed limit of 60,000 characters, which does not depend on the window.

## Web pages as sources

- A page is read as text only (scripts and styles are left out); pictures, tables and logins are not. Redirects to another address are not followed.
- Pages are not read again on their own; `/source update` needs your yes.
- The model searches kept pages only through the same `where: added` search, in the text kept when you added them; it never fetches a page while searching.

## Finding memories by meaning

- Only with an embedding model that Ollama on this computer has installed; without one, `/memory find` is word search only.
- The vectors are made again on every search (no cache). The score cut-off is set by hand and not measured yet.
- Only the notes are searched, not conversations or files.

## Rules loaded by name

- `/rule` loads a rule into the conversation as reference text, not as project instructions. It is a message in this conversation, so it is saved with it and can be shortened by a summary; it is not part of the instructions the model gets at the start.
- A rule that fits the request is not loaded by itself yet; only the name starts it.

## Adding one skill

- `/skill add` takes a local folder only. Adding a skill from a repository address is not done yet; `anka plugin add` still takes a whole repository.
- The skill's scripts run only as the agent's own commands run, under the same permissions. Adding a skill does not run anything.

## A skill's own server

- The server is asked for with `/skill server` only; nothing starts when a skill is loaded or added.
- A skill of a plugin takes the plugin's name with a colon, which a server name cannot have; such a skill is refused for a server.

## Guidance from web addresses

- Only the accepted text is given to the model, under its own heading; a proposal never is.
- A page that is fetched is read as text only, the same as a web source; redirects to another address are not followed.
- Nothing is fetched again on its own; `refresh` needs your yes.

## Standing overview

- The overview names files and commands only; it does not describe code, and `/init` does not write it yet.
- It is not rewritten on its own; `/overview` needs your yes each time.
- Only the first 5,000 files count, and only the first 40 top-level names are listed.
