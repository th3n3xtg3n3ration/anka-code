# Known limits

What Anka Code cannot do yet, or where you should be careful. Version 0.42.

| Area | Limit |
| --- | --- |
| Tests | A change is as good as the project's tests. Behavior no test covers is not checked, and Anka only names new lines of Python, JavaScript, and Go that no test runs. JavaScript that is compiled for the tests, as Jest and most TypeScript setups do, is left out, and what ran in a Node process that was killed counts as not run. New tests are only checked for failing on the old code, not for covering every case. |
| Examples | The examples are written by the model from the request, so one can be wrong; the model is asked once to decide. Only Python, JavaScript (node:test and vitest) and Go are run, not TypeScript, and on Windows only Python. A statement the model leaves out is not tried. |
| Stronger model | The three-ask limit counts asks of one request, not of a whole unattended run that starts several requests. The stronger model sees the question only. Not yet tried with a real paid model; a stand-in gave the answers. |
| Auto model | `/model auto` picks by length and mode only, not by how hard the task is. It was checked with stand-ins for the free source and the local server, not with a real key or a real Ollama run. |
| Keeping models ready | The local model is loaded at start, and the tool servers that run a program on this computer start in the background. Loading was tried against a stand-in server; not yet timed with a real Ollama, so the speed gain is not measured. A server that asks during its start is told nothing: a question it would have asked is not shown, and it may fail until the console starts it again. The console's own start of the servers is not run in the tests. |
| Bedrock and Vertex | Bedrock sends tools in Converse's form; the shapes of toolConfig, toolUse, toolResult, stopReason and usage were checked against the AWS API reference (Converse, ToolUseBlock, ToolConfiguration, ToolResultBlock, read 2026-12-27), and the stand-in refuses any field Converse does not take; cache token counts are not separated; the cost is shown unknown. It was checked against a strict stand-in and the AWS example signature, not with a real AWS account. Vertex runs Gemini and Claude (rawPredict and streamRawPredict, checked against Google's Claude-on-Vertex page of 2026-12-27) with a token from the environment that Anka cannot refresh; the Vertex path is checked against a stand-in, not a real project; Google's own prices for Claude on Vertex are not known to Anka, so those answers show unknown cost. The Vertex path was checked against Google's REST reference and a strict stand-in, not with a real project. |
| Quiet models | The quiet notice comes after a minute; a model given up sooner is sent the request again without it. Tested with a stand-in server and scripted events; not yet seen in the desktop window or the editor protocol. |
| Models | Results depend on the model. Free models can be slow, busy, or wrong; the test run catches only some of it. |
| Free models | One source taking over from another was tried with a stand-in server only; Gemini, Groq, Z.ai and Cloudflare were not yet asked with a real key. Limits and reset times are as read on 26 December 2026, and providers change them. |
| Limits in new code | Only comparisons, `and`/`or`, and defaults are tried the other way, a few per change. Some tries mean the same as the code, which costs a needless question to the model. |
| Homebrew and WinGet | `tools/packages.py` writes the Homebrew formula and the WinGet manifests of a release into `packaging/` from an address and a sha256 that the owner gives or that is computed from a local copy. Nothing is published: the owner's accounts are needed to hand the files in, and the formula's Python resources are added with `brew update-python-resources`. No WinGet zip with `anka.exe` is built by this project yet, so no WinGet file is written unless one is given. The form is checked by tests; no Homebrew or WinGet tool checked the files. |
| Key from any app | Windows (RegisterHotKey), macOS (Carbon RegisterEventHotKey, exclusive) and Linux with X11 (XGrabKey with Caps and Num Lock) are written and tested with fakes, and their prototypes are checked against the Windows and macOS SDK and the X11 headers. None of them was registered on this computer or tried on a real desktop. A macOS key that another program registered without the exclusive option is not detected. The X11 panel opens from the reading thread, which the window toolkit may refuse; this is not tried. On Wayland the key does nothing: bind `anka desktop --ask` in the desktop's settings. The panel is a typing box only; speaking from it is not built. A failing start is said in the terminal, not in the window. |
| Start entry | `anka desktop --install` writes a start entry: a macOS app bundle, a Linux desktop entry, a Windows Start menu shortcut made by PowerShell. Tested in made home folders with a stand-in for PowerShell; nothing was installed on this computer and no icon was seen in a real menu. The picture is the window's mascot drawn by the program itself (PNG and ICNS or ICO files), not an artwork. No binary installer exists, so the window is not installed by a download. |
| Container | A workflow builds the image on a tag `v*` and pushes it to the repository's registry (`.github/workflows/container.yml`); it has not run on GitHub yet, and nothing was built or pushed here. The image has not been run, so its sandbox and its tests inside a container are not known to work. A key is saved in the volume, not in the system keyring, since a container has none. |
| Web calls | Web calls are checked and queued, but the queue does not run them by itself: `anka work` does. The service secrets are kept in the system key store when there is one; where there is none, in a file in the state folder with owner-only rights, and `anka webcall add` says which. Replays are refused for the window of the timestamp; the nonces are kept in a file, so a restart inside the window keeps them. Only the first call of a nonce is taken; a call that could not be queued may be sent again. Nothing about a call is written to a log. The reasons in the answers are English, for the calling program. Setting up a service is a command, not yet a plain sentence in the console. Tested with a real call over the loopback address, not over the network. |
| Keep | A kept console runs on macOS and Linux only; its owner is a small process with the standard library. The output kept for a new terminal is the last 256 KB, so an older screen is not shown again. Window size follows the terminal that is attached, and a second terminal can take over only after a yes. Tested with a fake console, not with the real one and a model; Windows is not there yet. |
| Links | `anka link install` writes the link files after a yes: a desktop entry with `xdg-mime` on Linux, the current user's registry on Windows, and a small app bundle in ~/Applications on macOS. Tested in made home folders with stand-ins for the registry and `xdg-mime`; nothing was registered on this computer, so a click in a browser was not tried. The bundle's launcher is a shell script: whether macOS passes a clicked link to it as an argument was not checked on a Mac, so macOS links may not reach Anka. A link only fills the console's box; it never sends a request or names a mode, model or command. |
| Check-ins | A check-in is made from the records of this computer only, and is shown as a notice; it is not sent to a chat app. It is cut to 1,500 characters, so a busy week is shortened. A sentence such as "send me a daily summary" is read by the local rules or a model that chooses the action; a wrong choice is shown before it is kept. |
| Standing orders | `anka always run` is one process per user and must be started by the login item. It looks every 30 seconds, so an order is up to 30 seconds late. A `when` watch takes its first look as the baseline, and that baseline is lost when `always run` restarts. Quiet hours hold the news of the chat apps too, but what `anka work` holds back is lost when it ends before they are over. Orders run only while the computer is awake; a sleeping computer runs a missed order once, when it wakes. The login item starts at the next login: nothing starts it now. Only macOS, Linux with systemd, and Windows with schtasks are written; their item was checked as text, not installed. |
| Page steps | `use_page` works in headless Chrome, one page at a time; the page stays open between calls for ten minutes, until Esc, the end of the conversation or "close the page". It works in frames of the same site when the page comes from a server; frames of other sites, and frames of a project page opened as a file, are named and left alone. A dialog waits for an answer step; one nobody answers is cancelled when its page closes. That the browser ends when Anka is killed was tried on macOS by hand and is tested on Linux and Windows. The cover check looks only at the one element a step acts on, so other overlaps are not checked. A page that never rests is left after five seconds. A kept test of a page on this computer runs in a turn only while a server that Anka started in the conversation runs. |
| A silent run | The notice after two minutes of silence counts events, not time spent on the model's side: a model that thinks for ten minutes without a single event is told once and not stopped. Anka does not stop it by itself. |
| Questions one at a time | `/ask-me` asks at most five questions, one at a time, and drops a repeat; "enough" ends it. The model decides what to ask, so it can ask what the code already says. Not tried with a real model. |
| A checkable goal | `/goal <aim>` (`anka/agent/goal_check.py`): the model proposes one sentence and one command, refused by the danger rules, run once to show it fails now. The command may still check the wrong thing, and a passing command is only a proof that the goal's command works, not that the goal is right. Read both before you say yes. |
| `[ask]` steps | A parked step starts only on a sentence made of yes or go-on words, its own number and title, and polite fillers, in either order (`anka/agent/asks.py`); anything else goes to the model and the step stays parked. A table of yes and near-miss sentences in English and Turkish is tested. Stages ask in the console only; a parked spec task is answered in the console. Not tried in the real window or with a real model. |
| Tests of a folder added for a conversation | The folder's own tests run on a copy of it, in the sandbox, after a yes naming its real path; the folder is never written by them, and its results are a line after the turn, not the proof card. |
| Company approval signing | The company's approval signing (`anka/company`) covers the project only; changes in a folder added for a conversation are asked by Anka, not signed. |
| Changes in a folder added for a conversation | Edits, writes and undo work there; commands and the sandbox do not reach it yet, so checks run only on the project. Validation of that folder's own tests is not run. Not tried with a real model. |
| A quick spec | `/spec quick` gets the three files from one model reply, so a small model may write thin requirements: read them before you say yes. Not tried with a real model. |
| Tables and sound | `/copy table` copies tables of an answer, not of a window or an Office file; the desktop window does not show tables as tables yet. Sound is heard only by a speech program already on this computer (whisper.cpp or faster-whisper) with a speech model; the words are as good as that program. Video is read with ffmpeg only where it is already on the computer: eight pictures and the sound; not tried with a real speech model. |
| Pictures | `/image` makes and edits pictures with the provider or local server the user chose. The price is the `price_usd` the user sets; Anka knows no price list. When a provider is chosen and no price is set, the first `/image` asks once for it in dollars, or for "I do not know", and keeps the answer (`price_asked`); each yes then shows the price, or says it is not known. A local server must be on this computer. A provider that answers with a link instead of the picture is refused: Anka does not fetch the link. Tried only against a stand-in server on this computer and a real console; no provider was called. |
| A site | `/website` writes texts from a model, one part at a time; a small model may write thin or odd texts, so read the plan before the yes. Only three layouts, no images, no forms, no build step. Publishing is not done here: `anka/agent/site.py` has a place (PUBLISH) for it. Not tried with a real model or a real browser. |
| A site | `/website` writes texts from a model, one part at a time; a small model may write thin or odd texts, so read the plan before the yes. Only three layouts, no images, no forms, no build step. `/website change WORDS` rewrites the two files after a diff and a yes; a change that adds code from another place is refused. `/website publish OWNER/REPO` goes through `/publish`. The site check serves the folder and presses links at two widths, without a model; the model repairs only what it found. Not tried with a live model. Site check limits: the "before" is the last look of this server, so an edit made outside Anka between two looks is not known; the picture of a problem is kept as a file and shown on the proof card as a small picture that opens large (checked in headless Chrome, light and dark, with the preview's example data); a fixed port taken by another program is told and not replaced (only a Vite-like `--port` gets a free one); a forbidden word on a form's button keeps that form unsent even when the user asks; forms go only to this computer. Tried with real node (npm script: answering, 8 seconds to answer, crash at start, Vite-like port taken) and python http.server (answering, port taken); no Flask, Django, Rails or PHP server was run, no npm install. Pointer acts (hover, double click, right click, drag, scroll, keys and shortcuts) are in use_page and browse by name or number, asked about as a click is; tried on made pages (a hover menu, a double click, a context menu, a drag, a scroll, ctrl+k, a slider by arrows) and a cover that opens on the way is refused. Not done: the acts are not drawn on the recorder's picture yet, and use_page does not ask about a risky name for each step (as before). |
| Tables | An answer's pipe table has Copy as CSV and Copy as Markdown and scrolls sideways in its own 640-pixel box. An attached CSV or Excel file shows its first 30 rows and 20 columns as a table; an Excel cell that holds a bar may shift a column. Word and PowerPoint files are not shown as tables. Tried with the page's own script and a small generated workbook; not tried in the desktop window with a real model. |
| A spec draft | `/spec draft` turns an idea into a goal and checks from one model reply. A small model may give a thin goal or invent checks: read goal.md before the yes. The spec name comes from the model and is cut to letters, digits and dashes. Not tried with a real model. A design as the start: a picture is sent in the same way as a picture typed in chat, and was tried with a stand-in only, not with a model that sees. A diagram is read as its source text. |
| A design to start from | Only a text design file, or a picture when the model can see pictures, is accepted by the check. The design does not yet start a spec. |
| Long plans | A task with many steps runs in one conversation, which the model shortens by a summary when the window is 70% full (`Agent.compact`); each stage in a fresh conversation was not built, since that summary already keeps the user's requests word for word. Not measured on a long real run. |
| Comments on a plan | The plan of plan mode is commented by its numbered steps; a plan without numbers takes comments on the whole. The go holds only for the plan shown. The button in the window was not tried in a real window yet. |
| Waiting for you | With `unattended.ask` set to `park`, an unattended task that needs an action of yours waits, and keeps its copy of the work with a record of its steps. The answer goes on in that copy, and each kept step is checked again before it counts. A copy that is gone or damaged starts the task again, and says so in one line. Only a command outside the sandbox, an edit that a rule asks about, and a rule that asks are parked; a yes covers that one edit or command, and a package that is refused is not parked. A recipe step marked `ask: true` is asked about where someone is there, for that one run only, and a yes is never kept. Where nobody is there (a script, `--yes` without a terminal), the run stops before the step with "waits for your yes"; that stop is not yet parked for `anka queue answer`, and no command answers it later.  A parked task gives one desktop notice with its name and its question; the desktop window lists the question and takes the answer; there is no message to your phone. |
| Pausing a task | A paused task keeps its copy and its steps; when resumed it goes on in that copy, and each kept step is checked again before it counts. What you changed meanwhile is taken up, or joined when you and the task changed different lines of a file. For the same lines the task asks you, and nothing is overwritten. In a project without Git every file that both changed is such a question. Nothing it had written is applied, since changes are applied only as a whole after their tests pass. |
| Taking back an earlier request | `/undo N` works only when no later request built on the same lines; otherwise it changes nothing, and the console says which line and which request is in the way, then offers: `/rewind` to before request N (it also takes back the later requests and the conversation after it), or Anka taking only that part out as an ordinary edit, shown and asked before it is made. After it, go back to an Anka older than 0.32 only with care: that version does not know such a take back. |
| Background commands | A request ends only when its background tests and commands that may change files have ended; Esc stops them. Keeping the computer awake was tried on macOS only. |
| Second look | The same model judges its own patch, so it can miss mistakes or raise false alarms. Off by default. |
| Benchmark | Thirty tasks, six small and twenty-four harder, mostly in Python, with some in JavaScript, Go, SQL and shell. They tell weak models from capable ones, not good ones from the best, and are not comparable with public benchmarks. Other agents (`--agent`) are not sandboxed. |
| Languages | Tests of Python, npm, Go, Rust, Maven, RSpec, Rake, Swift packages, and `make test` are found without settings, and Gradle on Linux; others need `validation.commands`. Packages must have been downloaded once. Gradle and .NET tests cannot run in the macOS sandbox, because they need local connections. Tests of Android projects and of Swift packages for iPhone are not run. |
| Code map | Definitions in languages other than Python are recognized by patterns, so unusual formatting is missed. Uses are matched by name, not by type; after an edit, at most four changed names are followed. Renaming goes by the name alone, so the model has to put back what means something else. |
| Own agents | They advise and cannot change files. `tools` in files made for other programs is ignored. |
| `/when reviews` | Reviews new pull requests of the remote `origin` with the GitHub CLI, through the same review as `anka review --pr`; posts nothing. Not tried on real pull requests with a real model. |
| Notes offer | The wish is found by English and Turkish patterns only; a wish in another language is not offered (it can still be noted with `/remember`). |
| GitHub | `anka issue` needs the GitHub CLI and works with the remote `origin`. `anka ci` reads GitHub Actions only, not checks of other services. |
| `anka screen` | Read-only: approvals and changes stay in the terminal. A rename shows as one deleted and one new file. |
| Anka Desktop | Tried on macOS only. The list shows the open conversations, then the saved ones of the folder, newest first, 20 at a time with "Show earlier"; a saved one opens with one click. Linux needs GTK or Qt. The window is one column and is 420 px wide at least; the layout was checked at 420 and 1120 px in both looks, not in a real window on Windows or Linux. The settings sheet holds the most used ones: language, look, model, mode, notices and quiet hours. Only notices and quiet hours are written from the window as `/config` writes them; a change that asks first shows its question there, and No is the default. The other settings stay in the console and the settings file. A text sent while Anka works is taken by the work at its next step; a text the window refuses waits and goes when the work ends. **+** names a project file with @ and a command with / but does not list the names yet. The microphone sign shows only where voice works (see Speaking in the usage guide), and a press records with the words put in the box; The model that answers is shown when the engine reports it (a turn that has not started yet shows the chosen or default model). |
| Another way | `/fork` rebuilds the files of a request from the checkpoints. A file that changed by hand or by a command after a recorded change is named and asked about; a file no checkpoint ever touched is taken as it is now. Only the 50 latest requests keep their checkpoints; an older request refuses. Ignored files, symbolic links and submodules are not copied, and `/fork` works from the top folder of the project only. A copy of a copy is not made. |
| Plugins | A plugin's servers and hooks run only after a yes, shown in full first (see Plugins in the usage guide). The download from Git has no size limit of its own; the plugin itself has. |
| Language servers | They must be installed already. Not on Windows, whose sandbox runs only Python tests. One that Anka found by itself and that stops answering is left out quietly; one from your settings is named. |
| Plugins | Hooks in a plugin's `hooks/` folder are left out and named. A plugin's `.mcp.json` (servers and hooks) is turned on by one yes: in the console (asked when it appears or changes, or by `/plugins allow`) or with `anka plugin allow` in the terminal. The download from Git has no size limit of its own; the plugin itself has. Plugin lists are files on this computer that you name. Anka ships three small example plugins in one list of its own (`plain-commit`, `test-first`, `read-only-review`), shown by `/plugins browse`; each still installs only after its content is shown and a yes. The known-bad list is empty until a source is verified bad.
| Language servers | They must be installed already. Not on Windows, whose sandbox runs only Python tests. |
| Plugins | Hooks in a plugin's `hooks/` folder are left out and named. A plugin's `.mcp.json` (servers and hooks) is read and turned on only by `anka plugin allow` in the terminal, not from the console. The download from Git has no size limit of its own; the plugin itself has. Plugin lists are files on this computer that you name. Anka ships three small example plugins in one list of its own (`plain-commit`, `test-first`, `read-only-review`), shown by `/plugins browse`; each still installs only after its content is shown and a yes. The known-bad list is empty until a source is verified bad.
| Language servers | They must be installed already; a missing one is named once per project with its install line, and Anka never installs it. Not on Windows, whose sandbox runs only Python tests. |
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
| `anka acp` | Not tried in a real editor yet. JetBrains: checked against the published schema and a stand-in editor only; no JetBrains IDE was tried. The model setting (`session/set_config_option`) uses the parameter names and the option fields of the published schema v1 (`sessionId`, `configId`, `value`; `configOptions`, `type` select, category `model`), pinned by a test. A real editor was not tried. |
| `/map` | Text only, in the console; the window does not draw it yet. Definitions come from the code map, so folders with many definitions show the top ones and say how many more. Out of date is judged by commits only, not by uncommitted edits. |
| Charts (`anka/cli/ui/chart.py`, `anka/desktop/page/app.js`) | Bar charts only, up to 20 bars, values not negative. The console draws text bars; the window draws SVG with a table of the same numbers beside it. The window shows the project map from its "…" menu as bars with a table of the same numbers; it is not the console's text map. |
| Editor context (`anka/agent/editor_context.py`, VS Code `editorNotes`) | Not tried in a real VS Code or a real ACP editor; the VS Code part is tested through `core.js` only, and the window's follow-up asks do not send it yet. Errors come from the language servers that VS Code runs. |
| `read_batch` | A list of calls, not a program: no loops, no conditions, only one plain reference: an item may run for the paths of an earlier search or listing (`"each": "$1.paths"`), with a filter of contains and limit. Only one plain edit: the last call may be `edit_files` (over found paths, up to 20 files); other writes and commands are called one at a time. Ten calls, about 12,000 characters in all. |
| `rewrite_code` | Python is read by its syntax tree; JavaScript, Go, Java, Rust and C# by tokens, with no parser behind them, so a name takes one balanced run of tokens and never a top-level comma, and a file that cannot be read with certainty (a regular expression after a brace, a text block, an interpolated C# string, an unclosed string) is left out and named. A match is by shape, not by meaning: `$x` matches any code, so check the dry run. Comments and layout inside a match are lost. A rewrite that spans lines needs its own indent. Files over 1 MB and past the first 300 are not searched. |
| `edit_files` | One question for the whole step, with every diff shown; "Ask about each file" asks file by file. A file with its own rule (an ask rule, a package manifest) makes the step ask file by file. A refusal or a write error puts back what was written; a crash in the middle of the writes can still leave some files changed. A file that changes while the question is open stops the step. Notebooks are not in it. |
| Notes | Kept by the path of the project, so a moved project starts without them. Anka 0.32 and older drop the notes that carry a proof when they write the file. |
| `/when` | Works only while the console is open, and ends after 24 hours or 20 starts. It cannot watch web addresses. A command to watch needs the sandbox. |
| A project's own files | Anka asks only in the console, not in `anka run`, pipes, the desktop or an editor. A yes counts for the files as they were then; one that changes while the console is open is asked about at the next start, except instructions in folders below, which wait for that. |
| `/new private` | What you ask still goes to the provider of the model, and stays there by its rules. The changes to files stay, and cannot be undone after it ends. If Anka is killed, its temporary folder goes at the next start, on Windows two days later. |
| `/resume delete` | Commits, exports, notes and anything a provider kept are not touched. |
| `/all` | A queued task cannot be cancelled there; `anka queue cancel` does. |
| Commands in other languages | The help screens (`anka --help` and each command's `--help`), option names and option descriptions stay English, as do the messages that Click and Typer write themselves, such as `Usage:` and `Missing argument`. Commit messages, GitHub comments and the requests sent to models stay English. Task status words in `anka run` and `anka work` output are translated, but a value that a plugin or a model wrote is shown as it is. |
| Chat outbox | A message is kept in `chat/outbox.json` of the config folder (0600, at most 50, a day at most) before it is sent, and removed after. A crash between keep and send is proven with a child process that ends itself there; one between send and remove sends the message once more with "(sent again)". The app may still have received the first one: that is what the mark says. An approval question left over is never sent again: it is dropped and asked anew. A message the app refuses for good (a 4xx other than 408 and 429) is dropped with one line, so it cannot block the ones after it; a refused connection stops the line and is not marked; a damaged file is moved aside as `outbox.damaged.json`. News waits in the outbox during quiet hours. Tried with a child process and the stand-ins only. |
| Teams | Sends one Adaptive Card to a Workflows link of the user (`logic.azure.com`, `powerautomate.com`, `powerplatform.com`; https only, no redirect, no port but 443); the link is a secret in CredentialManager and never in a message or an error. Teams' outgoing webhook (work from Teams) needs a public address: it works only through a tunnel of the user's own into `anka webcall serve` at `/teams`, checked with Teams' HMAC (SHA-256 over the raw body, base64 key, compared in full) before anything is read. Without a tunnel nothing can start work from Teams. The outgoing webhook is only for team channels with an @mention; Teams allows it five seconds to answer, and the answer is only the shared rules' short reply. Teams limits: a card is 28 KB at most (the text 3,000 characters), Teams throttles more than four calls a second, and Workflows links belong to the workflow's owner. Tried: the HMAC and the card written against Microsoft's documents, the redirect refusal and the link check against a loopback stand-in; no real Teams tenant, workflow or tunnel was used. Files and the owner's private chat are not in Teams. |
| `anka telegram` | Telegram itself can read the messages, and they are not end-to-end encrypted. Messages sent while Anka is not running are not answered. Tried with a fake Telegram server only, not yet with a real bot. Stop reaches the queue only, not repeated tasks. A news message can be up to about 10 seconds late. `off` deletes the token here; only BotFather can revoke it. |
| Chat apps not done yet | Teams work needs a tunnel of the user's own (see the Teams row); its files and its private chat are not there. A chat can answer a waiting task only when the user switched that on for the app (`anka chat approvals`); only edits in the project and plain test or lint commands are answerable from a chat, and each answer is one allow with a code valid ten minutes; the rest is answered at the computer. A console conversation is not shared with a chat yet (waits for the shared sessions). Smart home is not in the list of known servers: the address and the transport of Home Assistant's MCP endpoint were not verified here, so a home server is added by its address only, and that was not tried. Telegram groups answer only a member the owner named (`anka chat members telegram add ID`), only when the message mentions the bot; other sentences are held. Telegram groups were tried with a stand-in server only. Files that come into a chat are taken in only as the rules allow: the owner's own in private at once, a member's only when the owner approves the proposal; Slack and Discord files only, from their own hosts, and only the kinds Anka takes as its own attachments (pictures, PDF, Word, Excel, PowerPoint), up to 50 MB; Telegram files (the owner's, in private, up to 20 MB) are taken in the same way; the download was tried against stand-ins only, and the token is kept out of every message and error. Telegram's private chat takes approve and the yes-code too; Telegram groups take a member's files as proposals, fetched only on the owner's yes, as in Slack and Discord; tried with the stand-in server only. Plain sentences for chat ("send report.pdf to me on Slack") are not yet in the console; use `anka chat`. |
| Chat apps not done yet | Teams is not connected (its bot needs a public address). A chat can answer a waiting task only when the user switched that on for the app (`anka chat approvals`); only edits in the project and plain test or lint commands are answerable from a chat, and each answer is one allow with a code valid ten minutes; the rest is answered at the computer. A console conversation is not shared with a chat yet (waits for the shared sessions). Smart home, mail and documents are in the list of known servers, with the addresses their makers document: Home Assistant's `/api/mcp` on your own address (checked in Home Assistant's documentation of 2026-12-27), and Google's Gmail and Drive MCP endpoints (checked in Google's reference of 2026-12-27). Each needs its sign-in (`anka mcp login NAME`), and Google's needs a Google Cloud project with the server switched on. Home Assistant on your own network may use plain http (`http://homeassistant.local:8123`) after one question that says the traffic is not encrypted; the address must be private or a `.local` name, and only this entry may do it. Redirects are not followed, and the token goes only to that address. Google's documentation names no read-only tools, so every Gmail and Drive call asks. None of the three was tried against a real account or a real Home Assistant; the plain-http path was tried against a stand-in server on 127.0.0.1 and a stand-in resolver. Telegram groups answer only a member the owner named (`anka chat members telegram add ID`), only when the message mentions the bot; other sentences are held. Telegram groups were tried with a stand-in server only. Files that come into a chat are taken in only as the rules allow: the owner's own in private at once, a member's only when the owner approves the proposal; Slack and Discord files only, from their own hosts, and only the kinds Anka takes as its own attachments (pictures, PDF, Word, Excel, PowerPoint), up to 50 MB; Telegram files (the owner's, in private, up to 20 MB) are taken in the same way; the download was tried against stand-ins only, and the token is kept out of every message and error. Telegram's private chat takes approve and the yes-code too; Telegram groups do not take files. Plain sentences for chat ("send report.pdf to me on Slack") are not yet in the console; use `anka chat`. |
| `anka chat send` | Sends one file of the project after a yes, up to 8 MB. Slack's three upload steps and Discord's message with a file were tried against stand-in servers only. Files that come into a chat are not downloaded; only their names are shown. Images are sent as files, not previewed. |
| `anka chat` (Slack, Discord) | Tried against stand-in servers on loopback only: no real Slack workspace or Discord bot was reached, so the live connections, the rate limits and the privileged intents are not proven. Slack and Discord messages are not end-to-end encrypted. Messages that arrive while `anka chat run` is not running are not answered. News of finished work goes to the owner's private chat, or to one channel named after a yes; a news line may be up to about a second late. Proposals wait in a file of this computer for at most a day; each one holds the first 2000 characters of the sentence. |
| Key from any app | `anka desktop --key` checks a key and saves it, and the listener that opens the window from other apps while Anka Desktop runs is built, on macOS and Windows; speaking from the panel is not built. `anka desktop --ask` is written and its request path is tested; the window itself was not opened on a screen here. The checks on macOS and Windows were not run against the real system (the suite uses a stand-in), and no key was registered on the computer where this was written. On Linux the key is bound in the desktop's own settings. |
| `anka telegram` | The step news is off at the start and turns on only after a yes. Telegram itself can read the messages, and they are not end-to-end encrypted. Messages sent while Anka is not running are not answered. Tried with a fake Telegram server only, not yet with a real bot. Stop reaches the queue only, not repeated tasks. A news message can be up to about 10 seconds late. Steps are told as they start and finish, with no setting yet to switch them off; the step text is the one the plan shows, cut and checked as on the phone. `off` deletes the token here; only BotFather can revoke it. |
| Console actions by plain words | The tool names 30 actions; the others are found by `other`, from the words of their names, descriptions and examples, and by one short question to the model when those do not decide. Measured once with the local model hezarfen-llama3-2-16k on 32 sentences: 14 right, 15 before the change; near misses (requests for code work) were 0 of 8 right, and such a request can still start a step that changes files, as it could before. A step the user did not name in words is not checked again by the route. |
| Languages of the console | Translations other than Turkish and English were written by a model and not yet read by native speakers. Corrections are welcome in `anka/cli/languages`. Languages written from right to left are missing. |
| MCP servers | `/mcp add` reads commands, addresses and JSON by rules only; plain words are refused, not given to the model. Only a program on this computer, or a launcher such as `npx`, `uvx` or `python`, or a path, is accepted. A key is only kept out of the file when it is written as a variable; the console does not keep keys for servers. The built-in list was checked in December 2026: each package and address exists. The servers themselves were not all tried. Questions from a server were tried with a local fake server and a stand-in screen, not in a real terminal with a real server. `/config` cannot change servers; only `/mcp add`, `remove` and `restart` do. |
| Pages | `look_at_page` sees the page as a headless Chrome shows it one second after the load event. Scripts that wait longer, clicks, logins, and hover states are not covered. Layout checks find only width and cut-off text; overlapping elements are not checked. |
| Browse | One browser per conversation, kept between requests and opened again at the last address after an idle close, Esc, or `/clear`. Sites are asked for by name, not by pattern; a site that a link or a redirect reaches is blocked and named, and only asked for when the model opens it. Text typed into a site is asked about unless the user wrote it in this conversation. A site's scripts and pictures from other public hosts load through Anka's proxy, which checks each name's address; the proxy asks for no password, only listens on this computer on a random port while the browser runs, and forwards only public names on port 443. A plain `http://` address is opened as `https://`; a site without a secure address, or on another port, does not open. A button outside a form is asked about by its words only, so a script behind a harmless word can still send. Signing in is done by the user in a visible window of Anka's browser, and only the site's cookies are kept (see `docs/usage.md`); not done: a live view of the page, and frames of other hosts are not loaded. A form that really sends was tried with stand-ins only. Tried on the real browser with python.org, a Wikipedia search with Enter and a followed link, and a page of a content delivery network; no other sites. A closed console left no browser behind in the pseudo-terminal test with a project page. Tried with a local shop page and a small local model only for the measurements. |
| Signed-in sessions (`anka/agent/sign_in.py`, `anka/cli/sign_in_console.py`) | Sign-in is by the user in a visible window with a new profile; Anka keeps the cookies of that site only, one file per site in a folder only the user can read, and sends them only to that exact site. Encryption: the file is sealed with the `cryptography` package and a key in the system key store only when both are there; `cryptography` is not a dependency of Anka, so by default the cookies are kept as plain text in a file only the user can read. Not used in unattended runs. Expired cookies are not removed, and a session ends when the site ends it. Tried: headless Chrome started with a new profile, asked for its cookies, and closed with its folder removed (a test); the sentences in English and Turkish; a damaged, foreign or sealed file without a key; a failed write keeps the old session. Not tried: a real site's sign-in with a real password or two-step check, and a visible window on screen. |
| Desktop with the mouse and keys (`anka/agent/desk.py`, `anka/agent/desk_mac.py`, `anka/cli/desk_console.py`) | Only in the console (`/desk`, or "let Anka use PROGRAM"); the model has no tool for it yet, so it cannot use the desktop by itself. Each program asks; never terminals, password managers, settings or money programs; never in unattended work; a picture before each act; no password field is typed into; the user's mouse or any key stops the run at once. Presses go through the accessibility press where it works; a mouse press is asked about and the mouse goes back. Not built: the see-through pointer of Anka (the mouse that is moved is the user's own, after a yes), and Windows and Linux. Tried: the rules and the run with a stand-in for screen, mouse and keys (tests); the mac side's commands are checked with a stand-in, the real screen and mouse were not used. Not tried: a real press in a real program. |
| iPhone simulator (`anka/agent/ios_sim.py`, `anka/cli/simulator_console.py`) | Builds with xcodebuild for the booted iPhone, installs and starts the app with simctl, and takes a picture with simctl io; only with Xcode on macOS. Fixed argument lists, the scheme name and the folder are checked, the app's bundle name is checked before install. A picture appears only when it is whole. Not done: taps and typing (simctl has no command for them, and Anka says so), booting a simulator, Swift tests (they stay on macOS, outside this), and the simulator's own window. Tried: the whole flow with a stand-in for xcrun and xcodebuild (a strict one that refuses other arguments), including a failed build and a failed picture; no real simulator and no real build was run on this computer, the owner's simulators were left alone. |
| fetch_url | A name must resolve only to public addresses, and the connection goes to the address that was checked; each redirect is checked again. An address written as a number, or localhost, that the user approved is fetched as before. Not checked: the pictures and scripts of a fetched page. |
| Page picture | Only the window, not the whole page. Large pictures are sent as JPEG; if still over 3.5 MB, none is sent. |
| Phone answers | Tried with a stand-in task and the real page server on loopback, in headless Chrome at 375 px in English and Turkish, light and dark: the buttons are 44 px high or more and long commands wrap. Not tried on a real phone or over a real home network. The page still travels as plain http, so the cookie could be read on the same network (as for the look and stop). Answers only from the paired device, and not while a tunnel runs unless named. Replayed, changed, expired, and two answers at once are refused in the tests; the switch is not kept between runs. |
| Menu bar and tray icon | Tested with stand-in modules for pyobjc and pythonnet only: no icon was placed on the machine that wrote it, on macOS or on Windows. Not yet seen in a real menu bar or tray, so the click, the counts on opening and Quit closing the window are unchecked there. Quit uses the window's own destroy call, which may not ask first when work runs. Linux, or a computer without pyobjc or pythonnet, shows no icon. The counts come from the run files on this computer. |
| Writing from the phone | Tried in headless Chrome at 390 px against a real loopback server, in English and Turkish: a request was sent and queued, and the list showed its state; the dark box was looked at, light was checked for the answers only. Not tried on a real phone or with dictation. Limits: 4000 characters, 20 an hour, the owner's cookie only, and only while `writing on` is set. Not done: the console's own question to switch writing on only sets it for the page the console started (see Phone page in the console). The Reply button under a finished task of the queue was not tried in the browser; the reply itself is tested on the server. |
| Phone page in the console | The console starts the same page as `anka phone` (a sentence such as "connect my phone", or `/phone`), lists it in `/programs`, asks the pairing question and the look or write choice itself, and ends with the console or "stop the phone page". Tried in a pseudo-terminal with the real console in English and Turkish, and with a phone-side script on the home address: the pairing was let in from the console, and the page was stopped from a sentence. Tests use the real server on loopback. Not done: a QR picture (there is none in `anka phone` either; the address is typed); a tunnel is never started from the console; answers are not switched on from the console. Not tried on a real phone. |
| Phone width | Without a viewport tag, a page is laid out at 980 px on a phone, as on a real phone; the check reports that width. |
| Pictures | A model that cannot see pictures gets the page's text only, after one refused request. |
| Browsers | Tried with Google Chrome on macOS only. Chromium, Edge, and the Linux and Windows paths are found but not yet tried. |
| PDF | Text only: no pictures, and tables lose their shape. |
| Word, Excel, PowerPoint | Text only in the reader: no charts, comments, footnotes, headers or footers, and no macros. Excel numbers come without their format (0.25, not 25%); dates come as dates. Office files are never changed. The window's preview of a Word or PowerPoint file (`anka/desktop/office_view.py`) shows headings, bold and italic, lists, tables and PNG, JPEG or GIF pictures (up to 4 MB each, 20 MB in all, 40 pictures); a PowerPoint shows one card per slide with its title, text and pictures. Not shown there: charts, SmartArt, shapes, EMF and WMF pictures, headers, footers, notes, comments, page layout, fonts and colours, and Excel (its preview is the table view). External pictures and links are never fetched. The preview function is in place; no button in the window opens it yet, and it has been looked at only in headless Chrome with files made here, not in the desktop window. |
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
| MCP | Skills a tool server offers are one file each, read as text; a skill longer than 16,000 characters is left out, since the server's text is read in one piece. Their yes is kept by the fingerprint of the texts, and only the console asks. A project's `.mcp.json` is refused for any path outside its folder, including absolute paths to a program on this computer, so a project server names a program on PATH or a script inside the folder. A link to such a file is refused. A project's hooks are shown with its servers and need the same yes; `/hooks` lists only your own. The editor link and unattended runs never ask: they start only the project servers that were approved in the console. A changed settings file restarts a server only after its running call ends, and calls that come in meanwhile are not held back, so a server that is always busy may keep its old settings for a while. Tools, prompts, and resources; prompts and resources only in the console, and only once the servers have started (first request or `/mcp`). Resources are read as text only; pictures and binary data are left out. Signing in (`anka mcp login`) works with services that register programs by themselves or give you a `client_id`; it has only been tested against a stand-in, not yet with real services. The older SSE transport is not supported. `/undo` does not take back what such a tool did. Unattended runs use only the servers you name, and their tools that say they only read, or that you allowed. |
| Programs that crash | A program that ends with an error is started again three times at most, after 2, 4 and 8 seconds. Its output before the restart is not kept for the model, and a restart does not repeat what the program did before it (a database that was half changed stays so). A program that ends with error code 0 is not started again. |
| Views of a tool server | A page is shown after a yes for its exact HTML; a changed page asks again. It opens from a quiet line under the step, in a small window of its own (`anka/desktop/view_window.py`): the window's shell has no access to Anka, and the page runs in one frame with sandbox `allow-scripts` and no same-origin, with no network, no images from outside, no forms and no navigation. The shell's policy allows eval, because pywebview runs its calls through eval; the page's own frame has a policy that does not. Tried in the real window with a made page: its script runs; fetch, an image from a site, `window.open`, `top.location`, `parent.pywebview`, `parent.document`, `localStorage` and a form all fail. The main window's policy still blocks a frame of its own, so no page is put there. The window was not opened from a real tool server's result in the desktop window; the line and its button were not clicked in the real window. The console shows the text and asks, and an unattended run never shows one. The page travels as an extension field (`_meta`) of the protocol, which other clients ignore. |
| Pages in an answer (`anka/agent/answer_page.py`) | The model makes one page in a block fenced with `anka-page` only when the request names a page and something to try on it; the prompt gets a note for that request only. The console prints a line instead of the block, and `/page` (or "open the page") saves the shell with the page under the config folder's `pages` and opens it in the browser. The shell's frame has scripts only, no network, no forms and no navigation; the page is set by the DOM from a JSON block. Up to 60,000 characters are shown; a longer page is refused. Tried in the real console with a scripted model: the line appeared, `/page` saved and opened the file, and the file was photographed in a real window with its counter shown. In the desktop window the block is a quiet line, "Open the page", that opens it in a window of its own with the same policy; "Show the code" shows the block. Earlier answers' pages go out with the next request as one line each; the newest stays whole only when the request speaks of a page (`_pages_out` in `anka/agent/engine.py`), and the stored answers keep them. Tried: the console with a scripted model; the desktop policy in tests. Not tried in the real desktop window: the line photographed and clicked, because the step that holds the line could not be opened by the test driver. Not tried: a real model's page. |
| Plugin views (`anka/agent/plugin_views.py`, `anka/cli/plugin_view_console.py`) | A plugin's `views.json` names pages (HTML in `pages/`), panels and commands; each name, text and prompt is checked, and a bad item is left out with a reason that the install shows. Nothing of a plugin runs; a page is opened in the browser through the same shell as an answer's page; a command is filled into the input line and never sent. In the desktop window they are in the "…" menu, as Plugins: a panel is drawn from its rows as text, a page opens in its own window, a command puts its prompt in the box. No plain sentence opens them yet. Tried with a made plugin installed by `anka plugin add` and the console driven in a pseudo terminal: the list, a panel, a filled command that was not sent, a page that opened, and a wrong name. Not tried: a plugin from Git or a real plugin of another author. |
| A project's or plugin's programs | Its servers and hooks run in the sandbox like the model's own commands: no network, writes only to a scratch folder that is removed afterwards, and the user's secret files stay out of reach. The yes covers the file `.mcp.json` and every file of the folder that a command, argument or hook names, also as a bare name, after `--flag=`, as a module (`pkg.run`), or as a folder (up to 300 files and 2 MB); a change of any of them asks again, and the check is made again before each start, restart and hook run. Not covered: files a program loads by itself (its imports, a file it opens by a name that is not written in the command), so a changed helper that is only imported is run in the sandbox without a new question. A project's servers that need the network do not start: there is no network setting for them yet. On Windows, where this sandbox is not available, a project's servers and hooks are refused. A system program outside the folder is refused for a server (the path rule), and allowed for a hook but still run in the sandbox. |
| Projects of others | MCP servers that you have set up start in the project folder, so one started with `python -m` or `npx` may load a program of the same name from there. Look at a stranger's project before you use such servers in it. |
| Certificates | Commands cannot read `.env`, `*.pem`, and `*.key` files of a project, nor move or delete the folders around them. |
| Steps that cannot be undone | The question says "This cannot be undone" for commands that `/undo` does not reach (`git push --force`, `git reset --hard`, `git clean -fd`, `git branch -D`, dropping tables, `terraform destroy`, `npm publish`, `gh ... delete`, and removing files outside the project folder), and for tool calls whose name says delete, remove, drop, publish, send, push or similar. Those questions are never kept by "always". The names are read from the text: a step worded otherwise, or a command that hides its words in a script, is not named. A tool the user already allowed by a saved rule is not asked again. |
| Add-on names | Before an add-on is installed, its name is compared with a short list of well-known package names, offline. A name that looks like one (a typing mistake such as `requets`) is warned about in the preview, never refused. The list is short and written by hand: a name that is not close to it is not thereby safe. |
| Addresses | Before a site opens, the address is checked: a saved secret of 8 characters or more is refused (also percent-encoded twice or in base64); a shorter saved value, a key-like pattern, a long encoded lump, or a value from a private project file is asked about. Private file values are the words that look like keys, tokens or ids; names and ordinary words are not used, so a long word in a private file is not taken as a secret. Words of a private file are kept while the files keep their time and size, and the file list is read on each check. Sites that are opened by the browser tool are checked the same way. |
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
| Model approves | With `agents.model_approves` on, a model may allow one plain question once: a test, lint or read of the project, or an edit inside the project that is not a deletion and not a secret or settings file. The rules in code come first; the model's word is only ALLOW. It is tested with a scripted model, not a real one, and nothing checks what a real model would answer. A command that names a network host, a package or a shell trick is always asked. Each such question costs a model call. Not yet: approving a program, a click or a fetch; a budget for these calls. |
| Repeated tasks that fail | Three failed tasks in a row pause a repeated task, with one line in the log of `anka work` and no desktop notice of its own. The count goes by the tasks Anka ran; a task that was not run, such as one whose budget was used up, does not count. Skipped dates are compared with the local date of the run, so a schedule that is caught up after the computer slept does not queue the missed day. Not tried on a real computer over several days. |
| Chained tasks | A task "after" another one starts only when that one has succeeded; a chain of tasks is not reordered. Only the window's cards with start buttons and a commit action are not built yet: a chain is made from the console, the command line and the plain sentences. The chained task is cancelled, with the reason, when the one before it fails or is cancelled. Not tried in the desktop window. |
| Looks for work | A look reads the marked lines of the named folders and asks the model at most twice a day, and only when the lines changed. Its model call is not limited by a budget yet beyond the model's output size, and a look uses the default model, which may be paid: the yes at `/always look` is the only yes. It looks at TODO, FIXME and XXX lines only: failing tests and open issues are not looked at yet. Only the timer of `anka always run` makes a look, so nothing is looked at while it is not running. A look that fails is counted and its lines are asked again. Each proposal starts only after a yes, as a request in the console; `anka always start` only queues it. The model's answer was checked with a scripted model, not with a real one. |
| Crew | Members only read: a team does not make its own copy of the code and cannot change a file, so its result is for you to act on, not an approved change. Each exchange is one model call of a member with the questions and answers as data; the money of a call that has started is counted after it ends, so one call can take a run a little past its budget. The order of speaking is by round, not by when each answer is ready. The plain sentences cover the English and Turkish phrasings above only. The transcript of the last run is kept per project in the Anka folder. The team was checked with a scripted model only, not with a real model, so it is not claimed to answer better than one agent. |
| Comments that start work | `anka watch --comments` reads the comments of Python by its tokens, and of a few languages with `#` or `//` at the start of a line; there, a line of a long string that begins with the sign counts as a comment. A comment behind code and a block comment are no requests. Git is asked for the history of the file; when that takes more than 10 seconds, the comment is not started. A patch put in with `git apply`, or another program that writes into the folder, can still start a request; a change waits for your yes. |
| Parts | The model says which files each part touches, and may be wrong: then two parts can conflict, nothing is brought in, and `/parts again` does the later one anew. The parts start from your last commit, so uncommitted changes are not in them. A plan has six parts at most, and a new goal replaces the last plan; the copies of the old one stay. |
| Lead of small models | The lead's check is a model's reading of the diff: a small model may accept a wrong change or send back a right one. The platform checks come first (changed files, a secret, the tests of the copy), but the tests of a copy are the whole suite, not only those that touch its files, and without a test command or a sandbox the tests may not run at all. A question to the person is answered only with "Decide yourself" for now; words to a part go by `/parts tell`. A worker's question costs one lead call, and each answer, check and worker call counts in the money of the goal, which stops the parts when it is used up. |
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
| Long conversations | `/compact from` takes the requests before the chosen one word for word, and only the rest goes to the summary; a sentence can name the point too. A summary made without a model, used when no model gives a usable one, keeps the requests word for word only as far as the window allows; longer requests are shortened, and what the model saw is still in the saved conversation. A summary is accepted only if it is not empty and not far shorter than what it replaces. Kept results are stored up to 2 MB each. They go with their conversation when `/resume delete` removes it. |
| Talking while Anka works | A message typed meanwhile is read at the next step. Whether it is a stop word or a question is decided by rules, not by the model: a stop word ("stop", "enough", "yeter", "dur", "bırak") stops the work as Esc does, and a question is answered at once without tools, and only when the whole message is one. Messages in other languages, and a question that asks for something, are taken as words for the request. A turn answers at most eight questions, one at a time; a question that gets no answer goes into the request. Measured with the local model hezarfen-llama3-2-16k over 12 scripted talks, three rounds, 36 talks: 15 passed before, 23 after. The stop words went from 0 of 6 to 6 of 6, and the order talks did not change. Questions were answered in words in 9 of 12 talks, but only 1 of 12 passed the talk's own check: the model answers in English to Turkish questions and often writes its next call as text. Answers in the editor and the window come as the same messages; not measured with a real editor or a real window. |
| Helpers | The goal has no command: it ends when no follow-up is left, a round fails, or 5 rounds are done. Two windows at once are kept apart by a lock file; a task "doing" whose process has ended is open again at the next run of that helper. Secrets are caught by pattern, so a word with a colon can be refused by mistake. `/helper new` writes the file from the model's words: read it before you say yes. The notes of a helper are shown to `ask_agent` only, not to other runs. |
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
- `never_write` also refuses `/undo` and `/rewind` of a file in such a folder, and says so before anything is written; the rest of a checkpoint is not undone in that case. `never_write` does not reach a command run with full access (outside the sandbox, with your own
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
- `/full` shows the last 5000 lines of the chat; older lines are only in the normal scrollback. The mouse wheel is not used in it (the terminal may send it as `Up` and `Down`). `Esc` goes back to the console and does not stop the work.
- Some languages still lack the new texts of the look and the console, and show English.
- `plain_text` removes colour, the turning mark, the animation, the bars and the rules; a step is shown as the live line, redrawn when it changes, and not yet as a line printed above the prompt. The menus keep their arrow keys, and no screen reader has been tried with it.
- `/diff tool` runs the tool git names; Anka waits for it without showing its window, and a tool that does not open shows git's last line only.
- Kept answers only cover plain answers: a request that changed files or used tools is retried as a new turn, as before. Undo and rewind points of the dropped answer are removed with it.
- The starts read only a few files and never run tests; a TODO past the first 300 text files is not found. They are not shown in the window yet.
- Plain sentences match fixed patterns only; a sentence worded differently goes to the model as before. Picture copy and tidying are not in the Turkish list of the window yet.
- The unread mark is kept per conversation on this computer only; a conversation that was never opened here since this version is not shown as new.
- Clicking a link depends on the terminal: where it does not know the link code, the address is still shown as text. Nothing is tried in a real terminal of every kind.
- A message moved to after the work cannot be moved back to the next step; the console only goes one way. The window does not have the key yet.
- On Windows `/copy picture` writes the file: no system tool there renders a picture here.
- `/copy picture` writes an SVG file, not a PNG, and puts no picture on the clipboard yet.
- `/tidy` uses Ctrl+_ for the first text; some terminals send it differently. Not tried in a real terminal yet.
- Audio is not sent to the model at all; a mention is named as not sent. Video is sent as eight pictures and its words, never as the file.
- Pins: the colour is kept and unread marks and a hand-made order are built; `/resume` does not show the colour yet.
- `/save` and `/open` are commands only: a sentence does not start them yet, and `/open` does not put the
  opened conversation back into the model's context.
- The size warning counts a request's text at three characters to a token, not with the model's own count, and
  it is not shown for the conversation as a whole, which is summarized at 70 percent as before.
- The next step after an answer is made from rules only: no model suggests it, so it covers the
  two plain cases and nothing else. It is not shown in a private conversation.

## The browser watch

- The watch keeps a picture after each step of browse and use_page, not a live video: while the
  conversation works, the window reads the record about once a second and shows the newest step.
  Frames of the page as they change (screencast) are not built.
- A page with a password field gets no picture at all. Addresses are kept without their query.
  At most 200 steps and 50 MB are kept per conversation; the oldest go first.
- Pause holds the next step of browse and of use_page, between two acts; an act already begun is finished.
- Take over opens the paused page in a visible window of Anka's own browser, with a profile of its own
  under the config folder (never the user's profile). Anka does not read what is typed or shown in
  that window while it is held. Giving it back, or closing the window's flag going stale, makes Anka go
  to the address the step was at and look again before its next act. What the user did in that window
  is not carried over. The visible window does not go through Anka's own proxy; it is the user's
  browsing, started by their own click.
  Taking over is not a way to sign in or to pass a step that needs the user's cookies: the window
  has another profile, so what the user does there is lost for Anka. Until a sign-in window carries
  its cookies back, Anka does not do that job; the user must do it in their own browser.
- While a page is paused, its address is kept whole in the conversation's browse folder, only until
  the step goes on, so that the window can reopen it.
- The pointer is drawn from the step's event by the window; no event means no pointer. Steps made
  before the pointer exists show the picture without one. The pressed element is framed when the
  event has its element box; the page's size is kept with each use_page step.
  Pointer events are not made by browse or use_page yet: they wait for the sitecheck part.
- A private conversation writes no steps and no pictures; nothing is kept under the config folder.
- A pause is a flag the window refreshes every 10 seconds while it is open. A flag not refreshed for
  30 seconds counts as going on, so a closed window does not hold the browser. The console says so
  in one line and goes on on Enter in an empty box or with "go on".
- A paused use_page waits before each act, as browse does; the page itself stays open meanwhile.
- Notes, names and texts of steps go through the same hiding as the screen. Addresses lose their
  query and any long random part of their path (such as `/reset/TOKEN`). Pictures are not scanned:
  a page that shows a secret on screen can show it in its picture.
- The watch is in the window only; the console does not show it.
- The console has no split of panes: two conversations side by side are for the window only.
- The split is a second copy of the window's page, shown in the same window. Only the first copy
  reads the engine's events; the second gets its own conversation's events and the shared ones. It
  has no list, no settings and no title buttons. Escape does not close it; the same key does.
- Two copies never show the same conversation through the split's own choice. A new conversation
  started in the second copy is shown there only, until the window's own choice moves.
- The split was checked in the macOS window with a scripted model: two conversations, a request and an
  approval inside the second, typing in both boxes, Ctrl+\ from both sides, 1100 and 860 wide, dark.
  The name of a very long conversation was not checked.
- The second copy shows only the conversation's live turns, as the window does: turns from before the
  window was started are not read back into the page in this version.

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

- "Check my add-ons" looks up the packages of the project's lock files and the npm or PyPI packages that
  installed plugins start for their MCP servers (`npx` and `uvx` in their `.mcp.json`) in osv.dev, after
  one yes. A malware match is shown as refused, and the console then asks whether to switch off that
  plugin's servers; a yes takes back its approval, nothing is deleted.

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
- A key typed in a request is named before it goes to a hosted model, with a line that says how to
  send the request again without it; the text is still sent as written. A key inside a file the model
  reads is sent as it is, unless the file has a name Anka keeps from the model (`.env`, credentials,
  key files). Nothing masks a key in a file before a hosted model gets it.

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

- `/folder session PATH` (one conversation only, read only) is typed in the console only; a plain sentence such as "also work in ../api" is not routed to it yet, and unattended runs cannot add a folder. Its search takes plain words on one line, not regular expressions, and reads no PDF or Office file. Editing such a folder is not built: see the next limit.
- Editing a folder added for one conversation is not built. Each folder has its own checkpoint store (the store is keyed by the root, so a second one can live beside the first), but /undo would have to take back both roots or neither, and no record ties a turn's two stores together yet; without it a crash between the two writes cannot be undone as one.
- `/folder` searches text only, and only the folders you add. Office files and PDFs are read by `/sources`, not by `/folder`.
- A folder is refused when it is the home folder or holds it, when it holds Anka's own folder or a folder of keys and logins (`.ssh`, `.aws`, `.anka`, `.claude`, `.codex` and similar), or when it is the project or in it. Not yet: reading a file of an added folder by its path (`alias:path`), listing it, editing it, running commands in it, a short alias, or a folder that lasts only one conversation: added folders are kept per project until removed, and no plain sentence adds one.
- The model searches these folders only with the search tool's `where: added`, as plain words that must all be on one line; a search with no `where` never reads them. Office files and PDFs are read as text.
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

## Conversations handed to your own script

- The script runs only at `/new` and `/exit`. A closed window, a kill or Ctrl+D does not hand the conversation over; the file stays on this computer and `/new` or `/exit` will send it later.
- The script sees requests and answers, not the files that tools read or changed.

## Shared conversations

- A shared link is not locked: anyone who has it can read it. The preview says so before you agree.
- Sharing as a gist needs the GitHub command `gh`, signed in by you. Anka does not sign in for you.
- The plain sentence "share this chat" is routed by the model like the other requests; it was not measured with the small local models. `/share` always works.
- The text is only hidden where it matches a known key shape or a value in this computer's environment; a secret written in another form can still go out, which the preview shows.
- Taking a link down needs the same way it was made: `gh` for a gist, the same server for a server link. If it fails, the link stays known and `/share off` can try again.

## Versions of a page

- Only changes made through Anka's file tools and approvals are kept. A page changed by a command (a script, `sed`, a formatter) is not kept as a version, and `/undo` still works for it as before.
- A page of more than 2 MB is not kept. Versions are not pruned, so the folder grows with each change.
- If a version cannot be kept, the change is applied and the console says so.
- Putting a version back is an edit that the model did not make; it is written as a new version too.

## Context for another chat

- `/copy context` takes the files of the latest change only, not every file the conversation read; a file over 40,000 characters is cut, and the whole text is kept under 200,000.
- Secrets are hidden by their shape and by the values of this computer's key variables. A secret written in another form can still be copied; read the text before you paste it.
- The clipboard is this computer's; a clipboard manager may keep the text.

## Notes and skills in a folder of yours

- The privacy check asks GitHub only for a remote named origin on github.com; other hosts count as unknown. A private repository that `gh` cannot read counts as unknown too.
- Settings do not sync unless you ask: `anka sync FOLDER --settings` (or "sync my settings too") carries only the harmless ones, each difference shown before it is taken. Keys, addresses, budgets and rights never go. Not tried between two real computers.
- Two computers that sync at the same time through a drive may leave a conflict copy that is only noticed at the next sync.
## Tips

- Tips show in the console only; the window does not show them yet.
- A tip counts a command as used when you type it in the console; a command run from a sentence or from a skill does not count.
- The sentences that switch tips on and off are matched exactly; other wording goes to the model as before.
| Voice | Recording needs `rec` or `ffmpeg` and is not offered on Windows; a recording ends after ten minutes, and when Anka ends in any way. The tests use stand-ins for the microphone, the recogniser and the voice. Speech programs were not run on real sound; the model was not fetched. Reading aloud stops on a new request, not on any key. A sound file over 200 MB is refused. faster-whisper keeps its models in its own cache: Anka does not fetch them. The phone sends a recording as a file over the home network without encryption; the words come back to the phone page, not into a console box. A long recording may outlast the phone page's wait. |
- `/chats` cannot stop another conversation: a conversation that runs in another console window is not stopped from here.
- A note reaches the model only when that conversation is opened here; the window does not show notes or the list yet.
- On macOS `/copy picture` saves the file and does not put the picture on the clipboard: the one macOS tool for SVG draws on a square at the wrong size. The picture is light in both appearances (white, dark text), not a dark version.
## Fast mode

Fast mode (`/effort fast`) is only sent to the Claude models whose prices the Anthropic pricing page lists
for it: Fable 5.2, Mythos 5.2, Opus 5.6, Opus 5.5 and Opus 5 (research preview). The prices are written in
`anka/models/fast.py` as the page gave them on the day of the change. A price that changes on the page
does not change here until someone copies it again. The cost of a fast answer is taken from the reply's
`usage.speed`: an answer the provider did not mark fast is billed at the normal price. Cache reads cost the factor the pricing page gives for the model (0.025, 0.05 or 0.1 of the input price), and writes 1.25 times, the 5-minute price. Fast mode is not
sent through Bedrock, Vertex or other providers, and a model switched in the middle of a session keeps the
fast setting, but is sent it only if it has fast mode.

## Routes through the gateway

Bedrock, Vertex and the stronger model are sent through the same `execute_request` as the other models,
so `privacy.hosted` is checked for them there: a refused provider is not sent to, and no adapter is built.
The budget is checked by the engine before each request, as for other models. Masking (`anka/agent/hidden.py`)
hides secrets in tool output shown to the user; the gateway does not mask what it sends to a model, for
any model, old or new. This is tested for the privacy check only.

## Next-step experiment

Removed. A small local model named the next step before each request, as a note; it was switched off by
default. It was measured on the local server with `hezarfen-llama3-2-16k` and twelve small tasks, without and
with the setting. Only part of it ran: the server was shared, and then the server went away with a restart of
the computer. The runs that finished showed no clear gain (one of four passed without the setting, one of three
with it), so the code was taken out rather than kept as an unproven switch. The repair of calls written as text
(escaped quotes) is checked by unit tests only: its before and after runs on the local model were not finished.

## Long jobs on your own computer

- Only the SSH route is built for your own computers. The Lagari cloud job route (`run`, `runs`, `stop`) is written against the maker's contract, and was tried only with a stand-in server (tests/lagari_stand_in.py) through the real MCP hub, not with a real `lagari mcp`. Not tried: a real Lagari Core, a real project with an agent, a real suspended job.
- A file that is not a text file is checked for known keys only as bytes; keys in a pattern Anka does not know are not found.
- Tried for real: `/place add`, `/place run` and `/place status` in the real console, with a stand-in `ssh` that checks its arguments and a stand-in `anka` on the place; the change came back as a patch and the project here was not changed. Not tried: a real computer, a real sshd, a real `anka run` with a model on the place, a host whose key is new or changed (the stand-in does not check host keys).
- Stop ends the job's process group on the place; a process that left the group on purpose is not ended. Not tried on a real place.
- No price: a place is your own computer, so the question says that no price is known.
- A job that the place lost, or a start cut off before the place got the files, shows as failed with a sentence saying so; nothing is retried by itself.
- Files over 2 MB, and projects over 5,000 files or 50 MB, are not sent as one job.

## Jobs in your own cloud (Lagari Core)

- Tried with a stand-in server (tests/lagari_stand_in.py) through the real MCP hub, and in the real console in a pseudo terminal: the permission question, the agent picker, a start without a yes under the limits, the line that a job ended, and "stop starting cloud jobs by yourself". Not tried: a real `lagari mcp`, a real project with a real agent, a real suspended job, a real stop of a running job.
- The stand-in follows the maker's contract as the coordinator described it; field names not in that contract (branch, commit) are only left room for.
- The window (Anka Desktop, through the editor protocol) shows the one line when a job ends or waits. It does not show the start question, the agent picker or the list of jobs; those are asked in the console. Not tried in a real window.
- "Use job N here" gives the answer to the model as unattended data once; a test with the scripted model checks that the next request holds it once and that the request search does not count it. Not tried in a real model.
- Company rules are read from the folder the company and computer rules come from; the tests use fake layers, not a real company folder.
- Two consoles at once: the "told" mark is re-read before it is written, which tells a job once; two consoles starting the same job at the same moment are not compared, and the key stops a second job only for one call.
- Limits are in tokens and job counts. Lagari has no money limit, so none is shown.
- The answer is kept up to 64 KB (its end); the console shows the first 4,000 characters of it, cut at the end of what fits.
- Not built: the watch in the Anka Desktop app's own window (only the editor protocol's window has it); the list of agents comes from the state tool's resources of kind agent only.

## Live pages

- Started by `/publish` or by a sentence such as "publish src to owner/repo"; the take-down is `/publish down`, typed.
- Tried with a stand-in for git and gh that records the calls: no force push, rollback of the branch when the site cannot be switched on, the record only when live, and taking down after a yes. Not tried on GitHub: no real repository, no real push, no real Pages site.
- A page is one folder of static files; a folder over 500 files or 20 MB is refused.

| Voice | Recording needs `rec` or `ffmpeg` and is not offered on Windows; no recording was made in the tests, which use stand-ins for the microphone, the recogniser and the voice. Speech programs were not run on real sound; the model was not fetched. Reading aloud in the console stops on any key; in the window on Esc, the sign or a new request. Push to talk while a key is held down is not done: a terminal does not report the key's release, so F5 toggles the recording. A sound file over 200 MB is refused. faster-whisper keeps its models in its own cache: Anka does not fetch them. The phone sends a recording as a file over the home network without encryption; the words come back to the phone page only; there is no "Send to the computer" button, because no way from the phone into a running console or window exists yet. A long recording may outlast the phone page's wait. |
| Commit and request | `/commit` and `/pr` ask the console's model for the message, the title and the body, in a short shape, with 25 seconds and 200 answer tokens; when no usable answer comes back, the message is the person's last real request, or the file names. `/pr` opens requests on GitHub only (github.com, exact host), through the GitHub command-line tool; GitLab, Bitbucket and Azure are not opened yet. Files that do not belong are found by name, size and the repository's key rule, not by every secret pattern. A key in commits that would be sent stops the push. Git and the GitHub tool never ask for a password here: a sign-in that is missing is said in one sentence. Measured on this computer with the local models (see the commit that added this row); tested with real git repositories and a stand-in tool. |

## Other coding agents over ACP

The agent of a `command:` file is a program of this computer with its own tools. Where the system has a
sandbox it runs there, writing only in its copy; where it has none, the run needs a second yes, and the
agent then runs with the user's rights and can write anywhere it can reach, and read what its own
account allows. The sandbox gives the agent a fresh environment; its sign-in works only if its folder is
named with `login:`. Network is off inside the sandbox unless `hosts:` names hosts, and then only those
pass the proxy. Places named in permission requests are checked; an agent that writes without asking
is held by the sandbox, not by the check. A stop ends the group within two seconds (tested with a
stand-in and a child process); the kill when Anka itself dies is the same guard as for commands and was not
tried with a real agent. The models the agent uses are not counted in Anka's budget. Only the stand-in agent
of the tests was run; no real Claude Code, Codex, Cline, Kiro or Gemini agent was started.

## REST: events and conversations

The event stream sends the states of a task, not the steps inside it; a client that needs the steps reads the
conversation or the task result when it ends. Streams are polled once a second on the server. The API
was tried with FastAPI and its test client, not with a real network client on another machine. A stream
that a client leaves open does not end before its hour is over, and it counts against the eight.

## Python library

`anka.library` (see docs/library.md) has no own rights: it runs the executor of `anka run` with its
approval modes. A thread running `Run` cannot be forced to end; `stop` asks the engine to end at its next
step. `answer` takes the oldest question without comparing it with the text. The examples and the tests use
a fake engine, so no model was called and no real question was answered by a person.

## VS Code: next-edit suggestions

An experiment, off by default (`anka.nextEdit.enabled`). When on, `anka next-edit` asks a local model
(`anka.nextEdit.model`, `ollama/...`) for one short completion at the cursor, within 2 seconds; Tab takes it,
Escape drops it. Nothing is kept. Private or secret-named files (by name only) and hosted models are never sent.

Measured on this computer with ten made examples (Python and JavaScript, one line each, checked by a fragment
of the expected answer), by running the real command: gemma3:4b four times, qwen3:4b twice:

- `gemma3:4b`: answered 10 of 10 and was useful on 8 in the first run; answered 8 and useful on 6 in the
  next three. The misses were the first two requests after the model had been unloaded: a cold load alone
  takes about 2.5 seconds, longer than the limit.
- `qwen3:4b`: answered 8 of 10 and useful on 1 in the first run; answered 9 and useful on 1 in the second. Its
  answers are mostly prose ("We are given a file ..."), not code.

So gemma3:4b is usable warm on this sample, and qwen3:4b is not. Ten examples, one machine, and the
"useful" check is a fragment match, not a reviewer's judgement; a larger sample was not made. The setting stays
off by default and is an experiment. Not tried: other editors, a model other than the two named, any
measure of how often a suggestion is accepted, and the first request after a restart.

The setting is read from VS Code only; the command itself has no key and sends nothing.

## Web page tasks

- A learned task finds an element by its role and name only. If the page is changed, the run stops
  and says which thing is missing; the model is not asked yet (the hook exists, not wired to a model).
- A send, buy, delete or sign-in step is never done from the console, because a run there cannot
  ask for the yes. Learning such a step is refused.
- The messages of the recipe engine are in English; Turkish is given for the console's own sentences only.
- Tried: headless Chrome on pages served from this computer, learn and run; the real console with
  a scripted model. Not tried: remote sites, a model asked for a missing element, and the router
  with a real model choosing `site_learn` and `site_do` from a sentence.
## Company and computer rules, and the audit log

- Windows: the folder of the computer rules is asked from Windows itself, never from an environment
  variable; when Windows cannot say where it is, work stops and says so. The owner of a folder
  cannot be checked there yet, so computer rules are not used, and Anka says so. The company file
  still needs `ssh-keygen`.
- The audit log and its head file live in the user's Anka folder. Whoever owns that folder can
  delete the whole log; the hash chain shows changes and cut-off ends, not a deletion of everything.
  An administrator who needs proof keeps a copy of the head somewhere the user cannot write.
- The log writes one line per tool call with the name and one argument, and one line per approval
  with its kind, yes or no, and whether a person or a rule gave it. Approvals given in the window
  take the same route, which was tried through the toolbox, not in a real window. If the log cannot
  be written, the call fails with the error; the action is not undone.
- The rules are read when settings load. A change to a rule file takes effect at the next load.
- Rules can name the models anybody may use (`models`) and forbid unattended runs
  (`unattended: false`). The gateway checks every model of a request, its fallbacks and the free
  chain before anything is sent; the queue takes no task while unattended runs are forbidden.
  Tried with stand-ins, not with a real paid model.
- Not yet built: the line in the desktop window when a rule refuses (the console shows the
  sentence), and a signed company file that can be fetched from a server.
- A broken rules file in a trusted folder stops work at every door, and `anka company status`
  and `anka doctor` show the file and the reason. A folder that is not trusted is only a note
  there; the one line at the start of the console, the window and `anka run` is not built yet.
- A budget from a rule caps `anka run --budget`, `/budget`, queued tasks and the worker. Nothing
  else raises it. A rule's budget of 0 is the strictest limit, not "no limit".
- Turning the audit log off always asks; a rule that keeps it on refuses the change.
- Folder approvals are checked before a pull request is opened, by `anka` on this computer. A
  push made by hand, by git, or by a tool outside Anka is not checked.
- The approval gate reads the `allowed_signers` of the system folder only. On Windows the owner of
  that folder cannot be checked, so folder approvals are not used there and the change is refused.
- A path with spaces cannot be typed in the plain sentence for `approve`; the command form works.
- Team setup: skills, rules, recipes and notes are read once accepted. A team recipe's first run asks
  again after its digest changes; `--yes` does not skip that question.
  The shared folder is read when you ask; a change made in it is shown only then.
- A branded build paints only its accent, and only in a look where it keeps a contrast of 4.5; the
  other colours are shown by `/build` only. A build's model applies only when the user chose none, its
  look only when the user saved none, and its hidden commands are not listed and not run in the console
  (a plain sentence cannot reach them either). Tested through a signed preset in unit tests, not in a
  terminal run.
- The window's appearance setting offers light, dark and system only. The colour themes (`gece`,
  `orman`, `kum`) are for the console; the window does not show them yet.
- A branded build's window title is its name; the other windows keep their own titles.
- Folder approvals: a page or pull request made by hand with git, outside Anka, is not checked. A
  yes made on Windows is refused, since its owner rules cannot be read there.
- A build's preset cannot name an address; an address would need your yes first, which is not built.
- A branded build is signed with keys that the maker lists; there is no server that updates it.

## Anka Desktop: conversation list and answer menu (0.40)

- The "2 / 3" count starts at 1 when a conversation is opened again; it counts the answers the engine keeps, not their order.
- "Summarize before this" refuses a request whose text is named more than once in the conversation; the summary waits for the model, and the window waits with it.
- The summary line and the note line are kept only while the window is open; a reopened conversation shows the summary itself, not the line.
- Notes from other conversations are given when a conversation is opened; a note left while it is already open is given on the next open.
- Saving and picture use the window's own file dialog; the picture is an SVG file, not a copy to the clipboard.
- The list shows the open conversations and the pinned ones; the others are found by typing in the search. The colour dots have their names only as a tooltip and a screen-reader label.
- A note can only be left from an open conversation of this project; the note is given to the model when the target is next opened.

## The phone page as an app

- Installing needs a secure address. Over the plain http address of the home network the browser does not install the app or run its service worker; the page still works. Not tried on a real phone.
- Tried with the real server in tests: the manifest, icon, service worker (its cached list and that it is only the shell), the offline notice, the policy and the pairing. Not run in a browser: the service worker's behaviour when the computer is gone is not tried.
- No store app: that needs the owner's account.

## Guests on the session

- Anka does not charge; the price is only what you write in `knowledge_base.price`, and it is shown, not checked.
- The search goes to the server you connected, which decides what it does with the words.
- Results are cut at 6000 characters and are data, but a server can still send misleading text; read what the model uses.
- The price is what the tool or you wrote; Anka does not check it against the service's bill.
- Only one knowledge base; only the search tool named in the settings. It is tested with a stand-in server, not a real paid service.
- A guest's suggestion is printed for the owner to copy into the console; it does not enter the agent by itself, and `send` does not pass it on automatically. That is by design, and it means the owner does the last step.
- The guest page shows the work read only, the same data as the owner's `/api/look`: runs, tasks and repeated tasks. There is no shared conversation view; the page does not show chat text, files or settings, and a test checks which routes a guest can open.
- Tried with the real phone loop and headless Chrome (a scratch driver outside the repo, not a committed test): join with a code, the owner's `y guest N`, the work shown, no suggestion box for look, a write guest's suggestion, `suggestions`, `guest remove N` and the page saying access ended. Not tried on a phone on a real network.
- The page's title stays "Join the Anka session" after joining.
- The guest page is in English and Turkish only; other languages show English.

## Reaching the phone page from outside

- Only the tunnels the owner names are used: an ssh host of theirs, or cloudflared if it is already here. Nothing is installed or looked for by Anka.
- The public name is let in only while the tunnel runs. For cloudflared the name is read from its log.
- Tried: the plan and its arguments, the yes before start, the stricter pairing, the closing of guest codes at start, the public host and origin rules, output read to the end, the end on its own, the cookie flags. Stand-in programs only; not tried with a real ssh host or real cloudflared. Who may reach the host is the owner's to keep.

## Logging in to a place from the agent

- Only a plain `ssh HOST [command]` to a saved place gets the host rule. Options (for example `-p`), pipes, chains and variables are asked each time.
- The rule is a text rule like the other saved command rules: "always" for a host allows commands to that host, and the remote command is not checked. That is the point of a login; the owner decides it per host.
- Tried: the rule's text and its matching cases, the places file read only for an ssh line, a damaged places file giving no rule (unit tests). Not tried end to end: an agent turn that asks and then runs a real `ssh` to a real host; the rule is not run through a model here.

## The places and jobs window

- `/place window` builds one read-only page of the saved places and recent jobs, and opens it with the desktop's window helper. Every value is escaped; the page has no script.
- Tried: the page rendered in headless Chrome from the real page code; the console command with a fake opener; the message when pywebview is missing. Not tried: the window itself, because pywebview is not installed here.

- It links notes by words, not meaning: two notes about one thing with no shared words get no line.
- At most 60 notes are drawn; the rest are only counted, and the list shows only those drawn.
- The layout is a circle, not a force layout, so it does not show clusters well. It is for a quick look.
- It was looked at in the window with a small set of notes, in light and dark; not with hundreds of notes.
- A learned task finds an element by its role and name. When one is not on the page, the model is
  asked once for its number, never for a step that may send, buy, delete or sign in.
- A send, buy or delete step asks in the console each time, with No as the default. In a run that
  has no console to ask in, such a step is not done.
- Tried: headless Chrome on pages served from this computer, learn and run; the real console with a
  scripted model, `/site` and a plain Turkish sentence; the model question with a stand-in gateway.
  Not tried: remote sites, and the model question with a live model.
- "do this in stages: ..." and "bunu aşama aşama yap: ..." start the run from the plan in STAGES.md. The words after the colon are not turned into a plan; write the stages in the file first.
- Sending a job to a place (`anka places`) copies the project's files to that place; it does not
  push commits, so no folder approval applies to it. What the job changes comes back as a change.

## The site check

- It checks what a browser on this computer can open: pages of the project's own server, on
  127.0.0.1 or localhost. A server that needs a database, a login or a remote service may show errors
  that come from that, not from the change; the answer shows them as they are.
- It does not fill in forms with real data, and does not submit a form that sends data: a POST is held
  and told, not sent. A site that needs a sent form to show its next page is checked up to that page.
- Forbidden words are a guard, not a proof: a button with a word outside the list is pressed. The
  browser's own read-only rule is the main guard. Buttons whose name, address, id or label says one
  of the words are not pressed, so a legitimate "Order by" control is skipped too.
- Each check has a limit of 60 seconds and 40 presses, and at most six pages. A larger site is
  checked in part; the answer says so.
- A change that a check cannot see (a value, a focus, a download, a dialog that is not shown) is a
  note: "could not see what it does". It is never sent to the model as a problem to repair.
- Only the server of the project is started, and only after the user's yes. Its port is free when it
  is chosen; a server that prints its address is found by that address, one that prints none is
  found at its port. A server that starts another server on a fixed port may still clash.
- Web sockets and requests a page makes after a long wait are not held by the read-only rule: the
  check looks at what the browser reports, not at every byte.
- Anka's own file server serves GET and HEAD of files in the folder: no folder listing, no hidden or
  private file, no link out of the folder, and only to this computer's own names. It is not a
  production server.
- The proof card and the desktop window do not yet show the pictures and the pointer's path; the
  pictures and a file of the acts (`.acts.json`) are kept in the Anka folder, beside the check's
  results, for the recorder to draw.
- Problem texts come from the page and the browser in English; the one line and the words around them
  are in each language Anka speaks, and the rest is shown as it is.
- The check was tried on made sites on this computer, one clean and one with planted faults, a small
  Python server, and a Node server; not on a real project's site.
- The words given to "do this in stages: ..." are planned by the model: a weak model can still write a poor plan, and the checker only tests that each stage has an aim and a command that runs, not that the command proves the aim. Read the plan before the yes.
- Without words, "do this in stages" runs the plan in STAGES.md.

## Open conversations (`/live`)

- A conversation is listed only once it has had a request: a console that was just started, with nothing asked yet, is not seen by the others.
- What a conversation "does" changes only when its request starts and ends; a process that is killed is seen as ended once the system has freed its number, and one whose number was reused by another program can show for a moment longer.
- The window's own list does not show the others yet; `/live` is in the console only.
- `/ask` messages: a session reads at most 3 per request (the rest waits); a message is at most 8,000 characters; 20 wait per session; 10 a minute per sender; a chain stops after 4 messages. An answer is the last text of the other conversation's turn, cut to 8,000 characters; a turn that was stopped or refused says so. The same text is not sent twice to the same inbox, in any state.
- A message is read at the start of a request and between its steps.
- `/inbox`: work from another conversation is not run by itself, and is not given to the model; each one needs your own `yes`. A work turn that is killed shows again, marked, and is not run again unless you say yes.
- Background sessions (`/start`, `start_session`) are queued tasks. The console that started them runs them one at a time, in the background, only while it is open (it takes only its own conversation's tasks); when it closes, the rest waits and it says so. `anka work` in the same project takes them too when it runs, and the store's lock keeps each task with one worker. Their outcome comes back to the conversation as a report in its inbox. Several at a time: `agents.sessions_at_once` (one by default, never above `agents.at_once`); a change of that setting takes effect at the next start of the console's runner. The report is shown in full only in the console line and the inbox, not as a separate window. Their money counts against the one that started them. The console's own run was tried in a real pty with a scripted model: a real copy of the project was changed, the run ended failed (no runnable tests), its report reached the next turn, and a console killed with kill -9 left its conversation's sessions to wait for the next console of that conversation (store.recover).
- Background sessions (`/start`, `start_session`) are queued tasks: they run only while `anka work` runs, and their answers and outcomes are not sent back to the conversation that started them yet. Their money counts against the one that started them.

## The desktop: what was not tried for real

Version 0.40. Anka can use a program on this Mac with the mouse and keys, while the user watches. The
rules are checked in tests with a stand-in for the Mac, and the parts below were not run on a real Mac.

- The Mac side was not run: the screen capture, the mouse and key events, the accessibility scripts, the
  bundle id lookup and the window list were written but never called. The stand-in does the same calls.
- The accessibility list comes from System Events. A window with very many things may take longer than the
  limit (30 seconds) and then shows no list; a program that does not expose its things shows none either.
- A model is known to read no pictures only after it refused one: the first picture of a run may be sent to it.
- The pointer window is not proven. It needs AppKit from the desktop extra, which was not installed here,
  so the window was not drawn, nor rendered to a picture; the glide and the ring are checked as the steps
  sent to it, not as seen on the screen.
- Scrolling presses Page Up or Page Down; the mouse wheel is not used.
- Only the first 60 things of a window are listed; the rest are counted, and a scroll shows more.
- Typing goes one character at a time, so a long text is slow.
- A press uses the program's accessibility press by name; two things with the same name are pressed at their
  point, after a yes for that click.
- Programs are checked by name and bundle id. A program that is not found by its id is refused, not guessed.
- The sentence form covers "open NAME and REST" with a capital letter for NAME, and in Turkish
  "NAME uygulamasını aç ve REST". Other forms go to the model as ordinary requests.
- The texts of the desktop were added in Turkish and in the nine other languages, but the translations of
  texts that other work added earlier are not complete in every language (the language test shows them).
- The sign-in folder is kept out of notes sync, helper moves, places, /copy context and the sandbox's reach;
  these were checked with tests, not with a real sign-in on a real site.
- Outside programs that pass on your approval (`anka pair`): the code, token, rights, questions and audit
  were checked with unit tests and with the CLI in a scratch folder. The local API routes were not run:
  FastAPI is not installed in the test environment, so their test is skipped. No real program was paired.
  The routes serve the project the API is started in, and answers use the same rules as chat answers.
- Carrying a conversation on in Telegram (`/handover telegram`): only Telegram, only the owner's private chat with the bot. The owner's words wait until the conversation is idle and then run as its typed words; they are never a yes, a mode change or a rule. Answers go back shortened to 1,200 characters. Tried in tests against the same stand-in Telegram server the Telegram tests use (the bot loop, the owner check, a stranger's words ignored, the outbox, stop here). Not tried: a real Telegram account, and a console with a real Telegram bot in a pty. Slack and Discord are not carried on yet. Sent answers and owner words are files in the Anka folder, not encrypted beyond the folder's own rights.
- The sessions board of the window (the list mark, cards, Yes/No, Stop) was checked only in headless Chrome with a stand-in API (anka/desktop/page/fake.js) and in the DOM dump; the real window and the real API calls were not run in this part.
- `/broadcast`: one question to all open conversations after one yes. The joint summary is one line per conversation, made by the program with no model, shown on request (`/broadcast` alone); it is not pushed to the console when the last answer comes, and a model's joint reading (as helper_all makes) is not made.
- The desktop window's sessions board (anka/desktop/sessions_board.py, page `#board`): the list mark, the cards, Yes and No for work, Stop for started sessions. The "Yes" puts the work's words in the message box, and the user sends them; it never starts a turn by itself.
- `stop_session` was run in a pty with two consoles and a scripted model: a background session that was copying the project was stopped, and its outcome read "Belge: iptal · 0 dosya değişti" (cancelled, no file changed). A background session that is stopped after it has written files keeps those files as the task's copy; that was not run in the pty.
- The real macOS window of the sessions board: not run in this part; the board was checked in headless Chrome only.

- A picture a tool server returns is kept in memory only, for the last 32 pictures of the session, and is never written to disk or fetched again. The window asks for its bytes by id; the console shows its name and size only.
- An answer's page remembers the text files its turn read, as they were read (a fingerprint, never the text).
  The window checks them whenever the page line is drawn (also when a conversation is opened) and when the window gets the focus again; /page checks them
  too and says so in one grey line. Pictures, PDFs, Office files, kept results and private files are not
  kept. In the console the check runs on /page only, not when a conversation is opened.
  "Draw again" sends one ordinary request with the changed file names; no file is watched and no model is
  asked by itself.
- The sessions board in the real macOS window (pywebview, the app's own window, seeded home): light and dark, 1100 and 640 wide, with a running session, a waiting one, a finished one and a question from another conversation. Screenshots checked by eye. Not run: keyboard-only use, and the open-elsewhere list popover in the window.
- Stopping a session after it wrote files: the copy's changes are kept as the project's last task and the outcome line says so (pty: "Belge: cancelled · 1 changed · the changes are kept as the project's last task").
- The joint summary of `/broadcast` comes by itself once, as one block, when the last asked conversation answered or after ten minutes; `/broadcast` alone still shows it.

## Times, labels, formatters and easy requests (0.42)

- Times are read by fixed phrases and cron lines, never by a model. Another wording is refused with the list of forms.
- A time zone needs its zone data. On Windows without the Python tzdata package, a rule with a zone is refused with a message that says so; a rule without a zone works.
- Clock changes: a time that does not exist runs at the jump, a time that happens twice runs at its first happening. Both were checked with New York's 2026 changes only.
- `/labels` writes the workflow with the released action (of its own version). The workflow is not yet run on GitHub itself; the check of who may label uses `gh api` and needs the token to read collaborators.
- The formatter offer knows six tools by their files and looks for the program on the PATH only; a formatter that lives in the project's own `node_modules` is not offered.
- Easy requests are judged by signs. A wrong judgement is seen only when a check fails: with no check in the project, an easy request's answer stands on the cheaper model.

## A request that did not finish (0.42)

- Kept are requests of the console and the window, not those of a private conversation or of unattended work,
  which has its own recovery. The conversation is written at each step, so a step that was cut is asked again.
- When going on is cut a second time, "Take its changes back" covers the first part; what the second part
  changed goes back with `/undo`.
- The window does not ask yet; open the conversation in the console (`anka --continue`) for the question.

## A lead with very small models (0.42)

- Measured on 2026-12-28 with qwen3:4b as lead and as workers, against one conversation with the same model, on a busy
  computer. Two tasks could be compared: both ways failed the hidden test on both, and the lead took longer (646 s
  against 473 s; stopped after 900 s against 240 s). So there is no measured gain with a model of this size.
- The parts were split and joined as they should; the wrong code came from the model, and a project without tests
  gave nobody a way to notice. Look at a part yourself when its line says that no tests ran.
