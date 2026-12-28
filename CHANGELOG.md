# Changelog

Versions follow [Semantic Versioning](https://semver.org). Until 1.0, a new minor
version may change commands and settings; the changes are listed here.

## 0.42.0 (2026-12-28)

Safer:

- **A project cannot run its files as part of Anka.** `anka keep` and the picture of the pointer started a second Anka
  in the project's folder in a way that also loaded Python files lying there: a downloaded project with a file named
  `json.py` could run it outside the sandbox, without a question. Every such start now ignores the project's folder.
  Please update.
- What looks like a secret key in a sentence goes to a model only after a yes, and is not written to the history file.
- A page's question ("Delete it?") is agreed to only when it is the one that was meant.

New for you:

- **Anka leads small models.** "Split this up, give the parts to small models and check the results yourself": Anka
  shows the parts, hands each to a worker in its own copy, answers its questions, looks at the result, sends it back
  with what is wrong, and brings the parts together with the tests passing. You can speak to one part while it works.
  Models take turns, the number of tries and the money are limited, and nothing enters your project without your yes.
  Each part says what stands behind it: tests that passed, or only a look at the change. With a very small model
  (4B, on this computer) it did not beat one conversation in our first measurements; see `docs/limits.md`.
- **Nothing is lost when Anka is killed.** After a crash, a closed terminal or a power cut, opening the conversation
  asks about the request that did not finish: go on, take its changes back, or leave them.
- **Every feature by a plain sentence.** What had only a command, such as "show my permission rules" or "3 numaralı
  bakışı duraklat", now has its sentence. What changes, sends or deletes something asks once, No first.
- **A page stays open between steps.** Anka goes on in the same page, answers the questions the page asks, works in
  frames of the same site, and reports buttons that do nothing. The browser ends with Anka, however Anka ends;
  on Windows everything Anka started now does.
- **Times as people say them**: "every weekday at 9", "her ayın ilk günü 08:30", cron lines and time zones; the next
  three runs are shown before your yes.
- **Work from GitHub labels**: "start on issues with a label" writes a workflow that solves an issue labelled `anka`
  and reviews a pull request labelled `anka-review`; only people with write access can start it.
- **It offers, once, what you would have to look for**: to keep a lasting wish as a note, to commit each finished task,
  to use the project's own formatter, to review new pull requests. At most one offer after a request.
- **The window** lists your saved conversations and has a settings sheet.
- When one request cannot be taken back alone, `/undo` says which later one is in the way and offers the ways on.
- `/model auto` can start easy requests on a cheaper model of yours and move to the stronger one after a failed check;
  a model for small approval questions can be named. Both are off until you set them.
- Voice starts and stops by a sentence or F5; the price of a picture is asked once and kept; a missing language server
  is told once with the line that installs it; `/status` names your sign-in sources.

For small models:

- An edit that is already done, sent again, is said to be done instead of failing.
- A test run that ran nothing names the project's own test command.
- A local model that stops with a compute error is loaded again once, instead of ending the work.
- A task that needs no splitting is done, not only called too small.

## 0.41.0 (2026-12-28)

Safer:

- **Typing at a question never answers it.** Before, one letter of a sentence typed while "Edit cart.py?" was open could
  allow the change, or switch to accepting edits without asking. Now a letter answers only when it stands alone, what
  lasts longer than one answer needs Enter as well, and a typed sentence goes to the model as your words, with nothing
  allowed. Please update.
- Messages between conversations are read in the order they were sent.

New for you:

- **Save and send in plain words.** "Save my changes" (`/commit`) shows the files and a message and saves on one yes;
  "open a pull request" (`/pr`) names the project that will show it and sends the branch. Files that may hold a secret,
  build output and very large files stay out and are named; every commit to be sent is looked at for keys. A model that
  is slow or missing does not stop it: Anka then writes a plain message itself.
- **A first start without dead ends.** With no model ready, Anka says what is missing and offers the ways on; your
  sentence waits and goes on afterwards. A refused key, no credit or a server that is down is said in two plain sentences.
- **It says what a local model is doing**: loading, reading, writing, and how long earlier answers took.
- **Big projects**: the model is given the project's shape in a few lines first.
- **More everyday sentences** work at once without a model, such as "stop everything", "take back what you just did"
  and "hand this to another conversation", which now takes the work along.
- "What did I miss" also says what was done last in this conversation.
- A finished task of the queue can be committed from the window and with `/queue commit`.
- The window sends work to another place after the same question as the console.
- The split window shows a saved conversation beside this one when no other is open, and the browser steps, long names
  and the commit card fit every window size.
- Without a model, sentences that need none ("stop everything", "what did it cost") still work.

## 0.40.0 (2026-12-28)

New for you:

- **It tries your site for you.** "Try the site": Anka finds how the project starts, starts it in the background after
  your yes, opens every page, presses the buttons, fills the forms with made-up data and says what is broken, with a
  picture. Its own mouse pointer shows where it is; yours never moves. You can pause it, take the page over, and give
  it back.
- **Learn a page once.** Show the steps of a page task in plain words with `/site`; Anka keeps them as a recipe and runs
  them again.
- **Conversations that work together.** `/sessions` lists every open conversation of the console and the window. Hand
  one a job, ask it something, or send to all; what comes from another conversation is a note, never an order.
- **Go on without the terminal.** `anka keep` leaves the console running when you close it, `anka attach` shows it again.
  Jobs can run on your own computers over SSH, and the change comes back to be looked at.
- **From your phone.** "Connect my phone" opens a page on your home network: read, and after your yes write requests. Answers from the phone are off until you allow them, and then only for harmless questions.
- **Slack, Discord, Teams and Telegram** take work from the people you name, each in the folder you gave them.
- **Voice** on this computer: speak a request, have answers read aloud. Nothing goes to a server.
- **Answers you can click.** Charts, maps of the project, small pages and the views of tool servers open under the answer
  or in a window of their own, with no network and no files. When the files behind a page changed, it offers to draw it again.
- **Split window, full screen and replay.** Two conversations side by side; every browser step can be looked at again.
- **Helpers from other makers.** A helper can run another coding agent you have installed, always in a copy.
- **A crew.** Several helpers share one aim and may ask one another; a timer can look for marked lines and propose work.
- **Your company's rules.** Rules on the computer or signed by the company hold everywhere, and a log shows when it was
  changed afterwards.
- **Lagari Core runs jobs.** Start, watch, answer and stop an agent's job in your own cloud. Plans are still approved
  only there.
- **Publish and share after a yes**: a folder as a GitHub page, a conversation as an unlisted link, notes and settings
  through a folder of yours.
- **More models**: Amazon Bedrock, Google Vertex, signing in to OpenRouter instead of pasting a key, and
  `/model auto`, which picks a free or local model for each request and never a paid one.
- **Change code by its shape** in Python, JavaScript, Go, Java, Rust and C#, and several files with one question.

Better:

- A question about a file shows every change before the yes; a wrong step can be taken back also in added folders.
- An outside program that connects to Anka is paired once and holds only the rights you gave.
- Three color themes in the window, and a preview of Word and PowerPoint files.
- More errors are said in your language.
- `plain_text` writes the console for screen readers.
- Add-ons with a name close to a known one, and packages known as bad, are named before they are installed.
- Plain http is refused for tool servers, except on your own network after a yes.
- Bedrock, Vertex, the chat apps and real SSH hosts were tried only against stand-ins; `docs/limits.md` says which.

## 0.39.0 (2026-12-27)

New for you:

- **It uses websites.** "Open python.org and find the newest version": Anka opens the site after your yes, reads it,
  clicks and types by number. Sending, buying, deleting and words you did not write are asked every time; passwords,
  codes and cards are never typed. With a small local model 7 of 12 such tasks were solved, none before.
- **A calm screen.** The console has one line of head and one line about the work; steps that went well fold away
  and `Ctrl+O` brings them back. The desktop window is one column, with the permission mode and the
  answering model under the text.
- **System, dark or light.** `/theme light`, "make it light", or **Appearance** in the window; both keep the same choice.
- **How full the conversation is** shows under the box from half full on.
- **Helpers you can steer.** `/agents` shows each one's seconds, last step and cost; "stop helper 2" stops one. A
  helper has a page, its own notes, and moves to another computer in one file that is shown before it is taken in.
  "Ask all helpers" puts one question to all of them.
- **A model for each kind of job**, also named by a helper's own file.
- **Security findings with proof.** `anka scan` reads the whole project. A finding is called proven only when a
  test fails by running its own lines; the rest is called a guess.
- **It listens while it works.** Ask "why did you skip that?" and Anka answers and goes on. "Enough" or "yeter" stops
  it at once, whatever the model; anything else joins the request.
- **It remembers.** "As we decided last time" finds your own words in earlier conversations and notes. "What do you
  know about me" and "forget that" work, and `/sources` lets it search folders and pages you add.
- **Say it instead of looking for the setting**: "write a bug report", "what is new in 0.38", "which models can I
  choose", "take over my Kiro settings".
- **Comment on a plan before it runs.** In plan mode write "2: keep the old name"; the plan is made again. "Go" or
  Enter carries out exactly the plan you saw. `/goal make the parser faster` turns a rough aim into a goal with a
  command that proves it, and `/ask-me` asks what is still open, one question at a time.
- **Paused work goes on where it was.** `anka queue pause` and a task that waits for your yes keep their copy. What
  you changed meanwhile is joined; when both changed the same lines, Anka asks and nothing is lost.
- **Allow for as long as you like**: once, an hour, a day, until Anka is closed, a folder, or four hours of
  sandbox commands, behind one choice. `/permissions try` tests a rule for a week first. `/record` lists what was
  allowed, refused and run.
- **Secrets that a command may use and the model never sees**: `anka secret set NAME`. Each use asks.
- **Only providers that keep nothing**: `privacy.hosted: no_data_kept` holds for every request. You say which these are.
- **Reviews in reading order** with `/guide`, and reviews on GitLab, Bitbucket and Azure DevOps (tried against
  stand-in servers only so far).
- **`anka merge N`** merges the pull request you name, once people approved it and its checks passed. It asks once
  and never forces.

Better:

- The window ends a job with one line and a quiet "Proof"; a warning stands there instead when there is one.
- The language server starts while a change is still being asked about, so its errors come sooner.
- `fetch_url` connects only to the address it checked, so a site cannot lead it into your own network.
- A task given to helpers twice, or the whole request handed over unread, is refused.
- Your own decisions ("never", "from now on") stay word for word when a long conversation is shortened.
- The list of console actions that goes with each request is half as long and no longer grows.
- A question from a tool shows exactly what would be sent.

## 0.38.0 (2026-12-27)

New for you:

- **Work at set times, also when the console is closed.** "Run the tests every morning at nine", or
  `/always add at 09:00 mon-fri !pytest -q`. A plain command needs no model, which is woken only when the command
  fails. `anka always on` starts it with your computer, after showing what it installs. Quiet hours
  hold notices back.
- **Your own cloud, Lagari Core.** "Connect to Lagari": Anka reads its projects, logs and state, checks a
  change and saves a plan. You approve the plan in Lagari, never Anka.
- **Tool servers from a sentence.** `/mcp add` takes a pasted command, an address, the JSON of a guide, or a
  known name; `/mcp list` shows the known ones. Keys never go into the file. A server can ask you
  something in the middle of its work.
- **Commands that destroy are refused, even after a yes**: wiping the computer or your home folder, formatting
  a disk, overwriting `main` on a remote. What `/undo` cannot bring back says so in its question.
- **Places nobody writes to.** `never_write: [docs/legal, "*.lock"]` holds for edits and for commands.
- **Addresses that carry a secret** or a long lump of data are always asked about before they are opened.
- **What worked becomes a skill.** `/skill new` writes one from the conversation, shows it, and keeps it
  after your yes. `/pin` keeps a conversation at the top; old ones can be cleared after a time you choose.
- **Your own commands take words by place**: `${1}`, `${2:default}`.

Better:

- `OLLAMA_HOST=127.0.0.1:11434`, as Ollama itself writes it, works.
- The roadmap leaves none of the 358 features of the others out any more.

## 0.37.0 (2026-12-27)

New for you:

- **Your pull request is looked after until it is merged.** Say "look after pull request 12", or `/pr follow`.
  Anka repairs failed checks and answers new review comments with commits on that branch, five rounds at most
  and within your budget. It never merges and never forces, and pushes only its own commit: when you worked
  there meanwhile, or the repair changes what GitHub runs, it waits for you.
- **Fake packages are caught before they are installed.** `requets` instead of `requests` is always asked
  about, also with `npx` and `uvx`, and in manifest files. Nothing is sent for it. "Are our packages safe?", or
  `/packages`, asks osv.dev for known holes after your yes.
- **Word, Excel and PowerPoint files are read** as text, with headings, tables, formulas and dates; drop
  them on the window or name them in a request.
- **Notebooks as cells.** Anka reads and changes a Jupyter notebook cell by cell, adds cells, and the diff
  shows the cells instead of JSON.
- **Answers the way you like them.** "Answer shorter from now on", or `/style short`, `explain`, `teach`, or a
  file of your own.
- **Your keys and your status line.** `/keys` shows the shortcuts, which your settings change; `/statusline`
  chooses what stands under the input box.

## 0.36.0 (2026-12-27)

New for you:

- **A big goal in parts, side by side.** `/parts GOAL`, or a plain sentence, splits a goal into two to six
  parts. You see the split and say yes once; each part is then worked on in a copy of its own. All parts go
  into your project or none, never when a test fails, and `/undo` takes them back. A part that conflicts
  with the others is done anew from their result.
- **Comments in your editor start work.** With `anka watch --comments`, save a line such as
  `# use a cache here AI!` and Anka makes the change and removes the line; `AI?` gets an answer. What came
  in through Git starts nothing.
- **Close the window, the work goes on.** Anka Desktop asks when something still runs, and tells you when it
  is done or needs you. `anka desktop` brings the same window back.
- **Everything of yours in one file.** `anka backup` packs settings, notes, helpers, recipes and
  conversations, without keys. `anka backup --restore` shows what changes, asks before a setting gives
  anything a right, and keeps the state before.
- **Hooks from a sentence.** "Make a hook that runs the formatter when a file changes" writes one and shows
  it first. `/hooks` lists them and switches one off. New moments: a file changed, a helper started or
  ended, a conversation ended.
- **Anka's own log.** `/log` or `anka log` shows its last runs and errors, without your texts.

Repaired:

- Helpers, and the readers of a recipe, now obey the `deny` rules for commands in your settings, as the main
  agent does.

## 0.35.0 (2026-12-27)

New for you:

- **Work goes on while a helper works.** An agent can be sent off with a question while the main work
  continues; its answer comes in when it is ready. They share the budget that is left.
- **One failed step, not the whole recipe.** `/recipe release again` repeats the step that failed and
  what depends on it. What was done stays done.
- **Files the model never sees.** `private_files: [customers, "*.csv"]` closes files and folders to
  every tool, to search, Git, commands in the sandbox, and pull request reviews. When a settings file is
  broken, they stay closed.
- **Fresh copies set themselves up.** `copy: setup: [npm ci]` runs in each new worktree, in the sandbox,
  and `copy: files:` brings ignored files along. `anka copy setup` proposes both from your lock file.
- **Instructions made of files.** A line `@docs/style.md` in `AGENTS.md` pulls that file in. When a
  pulled-in file changes, you are asked again before it counts.
- **Hooks that decide.** A `before_tool` hook can change the input of a call, and a `permission` hook can
  answer routine questions. Deletions and commands outside the sandbox always stay yours to answer.

Better:

- **Small models edit files better.** When a text stands in several places, the model now names the
  line instead of copying more text or changing them all. A deleted line leaves no empty one behind,
  and line numbers or indentation that a model copied half are understood. With three small models on
  60 runs of new tasks: 34 right instead of 26, and 9 files damaged instead of 19
  ([how it was measured](docs/research.md)).

## 0.34.0 (2026-12-27)

New for you:

- **Recipes: a plan of steps you can read, run again and check.** `/recipe` runs one from
  `.anka/recipes`. Steps that only read run side by side, those that change files run alone, and a
  command can prove each. A step that fails gets the reason and another try; the last failure is taken
  back. A stopped run goes on where it was. "Write a recipe that updates the packages" makes one.
- **The window catches up.** Drop or paste pictures and PDF files into Anka Desktop, choose the model
  beside the box, search, open and delete earlier conversations. It asks, like the console, before a
  new project's own instructions count.
- **Helpers that remember.** `/helper reviewer Check calc.py` gives work to a named agent with its own
  job, its own notes and its own task list. Next week it still knows what it learned about your
  project. Give it a goal and it goes on in rounds, five at most. "Make me a helper that watches the
  docs" writes one; a private conversation keeps nothing of it.
- **Ask Anka about Anka.** `anka help WORDS`, or a plain question in the console, looks into Anka's own
  guide instead of guessing.
- **`/find WORDS`** searches the open conversation: requests, answers, and the whole output of commands,
  also what a summary left out.
- **Settings without a file.** `/config budget.max_usd_per_task 2` changes one value, shows the old one
  and asks when it could cost money or loosen a guard; `/config undo` takes it back.
- **`/logout PROVIDER`** and `anka auth remove` delete a saved key after a yes.
- Pictures that are too large are made smaller on Linux and Windows as well, when Pillow is installed.

Changed:

- A saved conversation that another console or window has open is not deleted, on Windows as well.
- `anka help` with words searches the guide; `anka --help` still lists the commands.
- In a narrow window the changes wait behind a button instead of making the page scroll sideways.

## 0.33.0 (2026-12-27)

New for you:

- **"Tell me when the checks are through."** `/when` looks at CI checks, a pull request, a file or a
  command without a model, so waiting costs nothing. It tells you, or starts the request you gave it.
- **Notes that notice when they are old.** `/memory check` lists notes that name what is gone, whose
  command failed, or that say the same twice. `/memory history` and `restore` bring one back. Anka
  also finds what you decided in earlier conversations of the project.
- **All your work on one screen.** `/all`, or `anka all`: every project, those that wait for you first.
- **A stranger's project gives no orders.** The first console in a folder asks before its
  instructions, skills, agents, commands and settings count, shows them, and asks again for those
  that change.
- **Nothing hidden.** Invisible characters in files, pages and command output are shown as marks.
- **Private conversations.** `/new private` keeps nothing on this computer once it ends.
  `/resume delete` removes a saved one with its words in the input history and the undo list.
- **Give the model what a command printed.** `!!npm test` runs it, and Tab hands its output over.
- **News and stop on Telegram.** `anka telegram setup` pairs one account. It never takes tasks or
  approvals. Tried with a stand-in server only.
- **Drawings in the console.** A small Mermaid flowchart or sequence in an answer is drawn with
  characters.

Each of these starts from a plain sentence as well, except Telegram's setup.

Changed: `/away` lists a cancelled task under "Finished".

## 0.32.0 (2026-12-27)

New for you:

- **A plain console.** One quiet line per step; the output of a command that went well waits behind
  `Ctrl+O`. The answer stands out, and one line below it says how long it took and what changed. The
  frame around the input is gone, and the mascot greets you and then leaves the room to the work.
- **Anka tells what it does.** It says in a sentence what it found and what comes next. `Ctrl+T` opens
  the steps, helpers and programs that run now. Anka Desktop shows the same, folded when done.
- **Why is this line here?** `anka why app.py:12` names the request that wrote a line, the model, the
  tests that ran after it and the choices it made. The record stays on your computer.
- **Take back one earlier request and keep the later ones.** `/undo 3` does it when the later ones do
  not build on it; otherwise it changes nothing and says why. `/redo` brings back what `/undo` took.
- **What happened while you were away.** `/away` lists what finished, what Anka decided without you
  and what waits for you, without a model.
- **Look and stop from your phone.** `anka phone` shows the work on a phone in your home network,
  paired with a code. Look and stop only.
- **Ask on the side.** `/side` opens a conversation beside the work; nothing of it reaches the main one
  unless you bring its answer.
- **Go on with a conversation of Claude Code or Codex**: `/resume from claude`, `/resume from codex`. It is read as old
  data, with secrets hidden.
- **Long commands in the background.** `Ctrl+B`, or Anka starts them that way itself. A request still
  waits for tests and for commands that may change files. The computer stays awake meanwhile.
- **An easier input.** "No, and say why" lets the work go on with your reason. `Ctrl+S` puts a request
  aside. `@app.py#20-45` attaches those lines, `@src/` the names in a folder. Commands are found by
  what they do, `?` shows the keys, and there are vim keys as a setting.
- **Notices that say the result**, with a sound if you like.
- The roadmap lists 358 features of seventeen other agents and what Anka does about each.

Changed: a plain line per step replaces the longer blocks in the console. `anka run` and pipes print
as before.

## 0.31.0 (2026-12-26)

New for you:

- **A plan that stays alive.** Anka Desktop shows each requirement of a spec with its proof: proved,
  done, open, or finished with an old text. Change a sentence, and only the work that it touches is
  done again. Anka also lists what the requirements forget or leave unclear; you take a sentence,
  open it, or leave it, and can undo that. Comments go on any passage, tasks that do not need each
  other run side by side, and a bug gets a spec of its own.
- **Try it another way.** "Go back to my second request and try it with a table" opens a copy of the
  project with the files as they were then, and the conversation up to there. "Compare the two ways"
  shows lines, tests, cost and time next to each other. "Keep the second one" brings it in after you
  saw the change, and undo takes it back.
- **Uses the page it built.** Anka clicks, types and checks what your request describes, in an
  installed browser, on pages of the project or addresses on this computer. "Keep this as a test"
  saves the steps; they run again, without a model, whenever a page changes. `anka play` runs them.
- **Long conversations lose nothing.** After a summary, "undo the summary" brings the whole
  conversation back. Long output is kept, and the model is told how to read the rest.
- **A sandbox on Windows** for the tests of Python projects, without administrator rights: no
  network, no access to your files or keys. It tries to break out of itself each day; in doubt
  nothing runs in it. Commands still ask first there, and other languages need WSL.
- **Edits that forgive.** A change that is already in the file is recognized, and several edits of a
  file go in one call, all or none.
- **Every command speaks your language.** `anka doctor`, `anka spec list`, `anka queue list` and others
  answered in English whatever the language was. Output for programs (`--json`) stays English.
- **Small models mix up less.** A model of 4B often took work on the code for a command ("check that
  the email is valid" started a review). A pick is now checked with one more short question: of 14
  such requests, 14 were read right with two local models, before 8 and 12.
- Every code file names its copyright (The Anka Code Authors) and licence (MIT) in its first lines.

Repaired:

- When Anka was killed, the hidden browser it had opened went on running on macOS and Linux.
- A copy of a conversation (`/fork`) also takes the long results its text points to.
- On a slow computer Anka could look at the empty page a browser starts with instead of yours.
- A long task from a pipe (`anka run -`) no longer holds the terminal for a minute before it starts.
- A link to a file that an editor sends on Windows is understood.

Changed: `/fork` now asks which request to go back to and copies the files too. In a folder without
Git it copies the conversation only, as before.

## 0.30.0 (2026-12-26)

New for you:

- **Free models take over from each other.** When the free requests of one source are used up, the
  task goes on with the next one in the same conversation, and one line says so. OpenRouter, Google
  Gemini, Groq, Z.ai and Cloudflare can take part; each needs your own key and your yes. When all
  of them rest, Anka says when the first comes back, waits, and goes on by itself. It never moves
  on to a paid model.
- **What Anka decided for you.** A request always leaves something open. Anka now lists up to five
  such choices after the proof, each with the other option. Say "change the first one", or press
  "Take the other option" in the desktop window, and only that is changed.
- **Work that survives a kill.** When the computer restarts or a worker is killed in the middle of a
  queued task, the next `anka work` first takes back what was written half, then does the task
  again at once. A tool in the repository kills a worker at random moments and checks the result.
- **More computers.** Every version is now also tested on Macs with Intel and Apple chips, and on
  Linux and Windows with ARM.
- **Try what the request says** (off, `validation.examples`): the sentences of your request become
  small tests that run on the change. Off until our own measurement shows that it helps.
- **A guide sorted by what you want to do**, with every command, key and setting. Tests keep it
  complete.

Repaired:

- An empty or far too short summary of a long conversation is never kept. Anka asks again with less
  text, and else writes down your requests, the plan and the changed files itself. Your requests
  now stay word for word.
- When macOS asks whether Anka may read a key and nobody is there to answer, work goes on after five
  seconds with the key in Anka's own file. Before, `anka work` waited for ever.
- On Windows, `anka work > log.txt` and other output that goes to a file or a program no longer stops
  at the first sign the old character set does not know.
- The build caches of all projects together stay below 6 GB. Before, only each one had a limit.

## 0.29.0 (2026-12-26)

New for you:

- **Point at your page.** In Anka Desktop, open a local page, click the part you mean and say what
  to change; in the console, `/point`. Afterwards you see before and after, and what else moved
  though nobody asked for it.
- **Review in the window.** Comment on lines of a change and send the comments together, take back
  one file or one part of it, and see on a card what was tested and what was not.
- **Race models.** `anka run --race MODEL,MODEL "task"` lets two or three models try at once. Each
  try must also pass the tests of the others; the best is kept, and the rest stop early when one is
  proven.
- **Specs that check themselves.** `anka spec check` turns each requirement into a test with random
  inputs. A test counts only if it fails on a slightly broken copy of your code, and the smallest
  input that breaks a requirement is shown.
- **Jobs side by side.** A new job in the window can work in its own copy of the project. "Bring
  together" then says which copies touch the same code, tries them together with your tests, names
  the one that breaks them, and brings the rest in; Undo takes that back. In the console: "bring my
  copies together" or `/together`.

Better with small and free models:

- After a change to Python code, Anka runs the same calls on the old and the new code and shows the
  model where the answers differ, for example when a key is used twice. In solutions that a free
  model got wrong although its own tests passed, this showed the mistake in 3 of 9.

Repaired:

- When a named model could not answer, a check could go on with another configured model, which may
  cost money. No other model steps in now unless that was asked for.
- When the time of a task is over, that is what is reported, also when tidying up fails.
- On Windows, a language server's path keeps its backslashes.

## 0.28.0 (2026-12-26)

New for you:

- **Anka Desktop.** `anka desktop`, or "open the desktop app", opens a window of its own: your
  projects and conversations, the plan, each step, the changes as diffs, the specs with their
  tasks, and the questions Anka asks. It offers to install what it needs. Tried on macOS; Windows
  and Linux are new and not yet tried by hand.
- **Plugins.** `anka plugin add owner/repo` brings commands, skills and agents, also from plugins
  made for other agents. You see what is in one before you say yes, and installing runs nothing.
- **Language servers.** If one for your language is installed, Anka sees the errors an edit causes in
  other files right away, and finds definitions and uses by type instead of by name.
- **Anka looks at the page it builds.** It opens a local page in a headless Chrome, sees the
  picture, the errors and what does not fit, and corrects it. The page reaches nothing else.
- **Several tries, the best one wins.** With `--attempts`, a try whose new test fails on the old
  code and passes on the new one is taken; without such proof, the best of them.

Better with small and free models:

- An empty or cut-off reply is asked for again in other words, and a provider that is busy in the
  middle of a task is waited for instead of losing the work.
- A model that goes in circles first hears of another way; only then does Anka stop, and it still
  runs the checks. A model that only says it will change something is asked to do it.
- Calls written as text in more forms, other agents' names for tools, and edits that are nearly
  right (typographic quotes, `...` for lines left out) are read as they were meant, where only one
  meaning is possible. A file is never replaced by one that says "the rest is unchanged".
- Local models get a shorter list of tools, summaries that fit their window, and the places in the
  code whose names fit the request.

Also: `anka bench` has 18 more hard tasks, 30 in all, and takes `--attempts`.

## 0.27.0 (2026-12-26)

New for you:

- **Two consoles on one project.** `anka --worktree` works in its own folder and on its own Git
  branch, so that two of them never change the same files. When nothing changed, it cleans up
  after itself; otherwise it says how to go on and how to merge. `anka worktree list` and
  `anka worktree remove` look after the rest, and refuse to delete work that is not merged.
- **MCP servers can bring more than tools.** Their prompts are console commands
  (`/mcp:server:prompt`), and `@server:uri` puts one of their resources into a request. What a
  server sends is marked as its data; it cannot run commands or attach your files.

Better with free models:

- When a free model stays silent, Anka asks the free router once more, which usually picks another
  model, before a local model takes over. The local one is now one that can use tools, if you have
  any: before, a model that could only talk might have taken over and got nowhere.
- Runs without anybody there (`anka run`, `anka work`) no longer offer the model a tool for asking
  you.

## 0.26.0 (2026-12-26)

New for you:

- **Plain words work with small models too.** A free or local model now gets one short question
  first: which console command does this ask for, if any? A 4-billion-parameter model on a laptop
  got about nine in ten new sentences right this way, in five languages. Where a mistake would
  matter, it asks first, and "No" makes your words a normal request.
  When it finds none, your request goes on as always, and those requests are 800 tokens shorter.
- Once Anka has read something in a request, every command it wants to run from your plain words is
  asked about first, except those that only show something, in case a file or a page asked for it.
- Many MCP servers no longer cost tokens in every request. Above about 3,000 tokens of tools, the
  model gets one tool to find the others, and only those it finds are sent.
- `anka review` can comment on your pull requests by itself: the GitHub action has a
  `pull-request` input, and the guide has a workflow to copy. It never runs the code it reviews.

## 0.25.0 (2026-12-26)

New for you:

- **You no longer need the commands.** Say "how much did I spend?", "take back what you just did"
  or "keep at it until the tests pass", in any language, and Anka runs the command that does it.
  It shows which one, and asks first where that matters, for example before a goal, a timer or
  `auto` mode. Requests that a timer or a goal sends cannot use it.
  The commands stay for those who like them. This adds about 850 tokens to each request.
  Small free models do not catch every sentence yet; then the command still works.
- `anka review --fix` repairs the important findings of a review, runs your tests, and reviews the
  repair once more. The change reaches your files only through your usual approval.
- A model for some jobs: `models` in `~/.anka/anka.yaml` names one for planning, sub-agents,
  reviews and summaries, so that a cheap model can do the small work. A project cannot set it.

## 0.24.0 (2026-12-26)

New for you:

- `anka screen [--open]` shows a project's work on a local, read-only page: the running plan, the
  task queue, specs, changes and sessions. It listens on this computer only, behind an address
  that is new each time, and never starts programs that a repository names in its Git settings.
- The console and the screen speak nine more languages: German, Spanish, French, Italian,
  Brazilian Portuguese, Russian, Simplified Chinese, Japanese and Korean, next to English and
  Turkish. Anka starts in the language of your computer; `/language en` brings English back.
- Sub-agents: the model can give up to four whole tasks to sub-agents that work at the same time
  and share one budget. Those that write work on a copy and can run tests in the sandbox. Nothing
  reaches your project before each file passes your usual approval. `/agents` lists them.
- `/goal <command> [-- task]` keeps working until your command succeeds, and says so when the work
  changed tests on the way. `anka queue add --until "COMMAND"` does the same for a queued task.
- `/loop 5m <request>` repeats a request, at most 20 times. Anka can also watch a running program
  for a line such as "ready".
- `anka review [--pr N | --base BRANCH] [--comment]` reviews a branch or a pull request without
  running anything from it. Its rules come from the base branch. It never approves or merges.
- Without a `lint` setting, Anka runs the type checker that the project already uses (pyright,
  mypy, `tsc`, `go vet`) once its change is done. **This is on by default**; one that takes more than
  20 seconds is left out for the session, and `lint: false` turns it off.
- `/context` shows where the tokens go, and `/btw` answers a side question that is not kept.
  `/context` used to be another name for `/usage`.
- The up arrow in an empty box takes the last queued request back.
- `git.auto_commit` commits what a request changed once its tests passed. Off by default. Your own
  Git hooks do not run for these commits.

New for unattended work and settings:

- Commands can have the access `net` (macOS): the sandbox, plus the hosts you list in
  `sandbox.allowed_hosts`, on port 443. Anka asks each time; unattended work needs
  `sandbox.unattended: true` as well. An allowed host can also receive data: see SECURITY.md. Your
  earlier `allow` rules do not grant it.
- MCP servers in unattended work, by name: `unattended.mcp_servers` or `anka run --mcp NAME`.
  Per server: `tools: {only, except}`, `approve: read-only`, `start_seconds`, `call_seconds`.
  Pictures from their tools reach the model, and changed tool lists are read again.
- `anka run --trajectory FILE` keeps every step of a run, and `anka inspect FILE` shows them.
- `endpoints.<name>.headers` and `query`, with `${NAME}` from the environment.

Fixes:

- On Windows, a `git.exe` or other program that lies in the project no longer runs in place of the
  real one.
- On Windows, a path with backslashes in a configured test command works.
- Provider keys are not sent on when a server redirects to another host or from https to http.
- A model that repeats a failing call, or goes back and forth between two calls with the same
  results, is stopped sooner.

## 0.23.0 (2026-12-26)

New for programs and scripts:

- `anka run --events` prints one JSON object per line on stdout (task start, text, tool calls,
  tests, the result). Rich output goes to stderr. Exit codes tell the outcomes apart: 0 success,
  1 error, 3 tests, 4 budget, 5 declined, 6 overtaken, 7 timeout, 8 schema.
- `--timeout SECONDS`, and `--output-schema FILE` asks for the answer also as JSON in that
  schema. A schema that cannot be checked in full is refused with the reason.
- `--continue --task ID` continues any recent task, not only the last one. Kept tasks hide
  secrets in their texts and are kept only when they applied, planned or answered.
- `anka run --until "COMMAND"` works until the command succeeds in the sandbox; `--max-rounds N`
  limits the rounds. The command comes only from your command line.
- `anka acp` is a server for editors that speak the Agent Client Protocol (protocol version 1).
  It has not been tried in a real editor yet.

New for you:

- `/fork`, `/rename`, `/compact <what to keep>`, and `anka sessions --search/--limit/--root`.
- `anka comments [number] [--everyone]` and `/comments` read the comments of a pull request.
  Members whose membership is private may be left out.
- Untested lines and affected tests for Jest, Vitest and node:test projects.
- `--effort` and `/effort` set the reasoning effort for one task or the session.
- `permissions: {deny, ask, allow}` in settings, `--deny` and `--allow` on the command line,
  and `anka permissions list|check`. Your own settings decide; a project can only forbid or ask.
- Hooks: `session_start`, `prompt` (can refuse or add context), `needs_input`, `compact`. A hook
  that fails to answer a guard refuses; a hook gets no provider keys; what a hook adds to a request
  is shown. Only your own settings define hooks, and `notify` (bell or desktop notification).
- The agent can keep notes about a project with `remember` and `forget`, shown to you when written,
  and listed with `/memory`. Notes are never written in unattended runs, the queue, the API or by
  helper agents. `memory: false` turns them off.
- `/spec new|list|run` and `anka spec list|run`: spec-driven work in `specs/<name>/`.
- `anka update [--check]`, and a daily notice when a newer release exists. `update_check` turns
  the notice off.
- Project instructions: `AGENTS.md` in parent and nested folders, and the rule files of other tools
  (Cursor, Copilot, Gemini, Kiro, Windsurf, Cline). `instructions: {others: false}` turns the other
  tools' files off. Files that are links to secrets are not sent.

Fixes: a damaged task queue is set aside and rebuilt instead of stopping Anka; a permission for
`fetch` now covers one port; a redirect to another port asks again.

Known limits: `anka bench` runs with its own permission rules, not yours; kept tasks store the
file contents of the project as undo copies do; notes are keyed by the resolved project path.
On Windows there is no sandbox yet, so commands that need one are refused there; `anka update`
looks up uv and pipx on the PATH and may find one in the current folder.

## 0.22.0 (2026-12-25)

- `/undo` brings back files of any size that a command changed or deleted, where the disk can
  clone files (APFS on a Mac, Btrfs and XFS on Linux). Before, files over 1 MB and those beyond
  the first 64 MB of a project were lost.
- `/undo` also removes large files a command created, and takes back what a command did before
  you stopped it.
- Commands start faster in large projects: only files that changed since the last command are
  read again. With 20,000 files, the work around a command fell from about 1.2 to 0.2 seconds.
- When a file cannot be covered by `/undo`, Anka says why. A full disk no longer turns a
  finished command into an error.

Fixes from an audit of the older parts. Please update if you open projects of others.

- A Python that a project brings along in `.venv` is only started inside the sandbox. Before,
  looking for pytest ran it with your rights.
- On macOS, commands in the sandbox can no longer move the project away, read the environment
  of other programs, or leave hidden processes behind.
- `.env` files and keys are hidden from commands in every folder, also after moving them and
  from copies of the project.
- `AGENTS.md` and own commands that are links out of the project are ignored.
- Git settings of a project no longer start programs when Anka lists files, and a project that
  Git cannot read is not copied.
- "Always allow" covers less: options, further `make` targets, and other programs are asked
  about again. A permission taken back in one window stays so in others.
- `/undo` refuses when you changed a file while Anka was working on it, and works after an
  interrupted task or undo. `/rewind` says so when restore points are gone.
- Conversations that cannot be read are never overwritten, two windows with the same
  conversation keep both, and a damaged key file is not replaced.
- Files whose names end with a space are no longer confused with others.
- Closing the terminal ends programs and commands that Anka started.
- The API applies changes only after passing tests, and refuses requests over 1 MB.
- A project can lower the budget per task, but not raise it.

## 0.21.0 (2026-12-25)

- `anka watch` runs the tests that a change affects whenever you save, and all of them when
  they are fast. If some fail, `Enter` lets Anka fix it on a copy and shows you the change;
  `--fix` starts by itself but still asks before applying. No model is asked without your
  consent. Needs the sandbox, so on Windows it works only inside WSL.
- Large and deep projects are seen completely: the tools now look at up to 20,000 files instead
  of 2,000, and without Git no longer stop four folders down. Before, searches and the code map
  could say "No matches" there, and changes a command made there could not be undone.
- Typical slips of a model no longer cost an extra request: argument names of other agents, line
  breaks inside JSON, globs such as `*.{js,ts}`, a folder as a filter, plain text with brackets
  in a search, and paths that lack their first folders when reading.
- `read_file` can read just a part, and long pages end at a whole line instead of leaving a gap
  in the middle. Errors say more, such as where a text occurs several times.

Fixed:

- Edits could silently write something wrong when a file mixed its line endings, or when a model
  copied line numbers along, mixed up tabs and spaces, or lost some of the indentation. What is
  clear is now put right; the rest is refused, with the lines the next try needs.
- Replacing a whole file changed its CRLF line endings.
- After a command in a project of more than 64 MB or 2,000 files, `/undo` could delete files
  that the command had never touched. It now removes only what is certainly new, and Anka says
  when a changed file was too large to keep.
- In a project that is part of a larger Git repository, a search for `../other` could read
  files next to the project, including `.env` files.
- A key pressed before a change was shown could accept it.

## 0.20.0 (2026-12-25)

- Anka checks whether tests notice the limits in new code: it turns `<` into `<=`, `and` into
  `or`, or lets 0 count in `count or 1`, and runs the tests again. If they still pass, the
  model has to decide the case, such as 0, an empty value, or exactly the limit.
- `anka run -` reads the task from a pipe, and `anka run --continue --task ID` continues only
  the task with the `task_id` that `--json` reported.

Fixed:

- *Go on* in VS Code lost a waiting change if Anka had been used in a terminal since.
- *Apply* in VS Code could replace text that was not saved yet while a Git diff of the same
  file was open.
- Long requests from VS Code, such as those about a large selection, could not be started.
- A failed test counted as "not tested" if its output contained certain words of Gradle.
- Tests of Gradle projects with a build cache counted as "no tests" when they ran again.
- Commands that ran no tests were named among those that passed.
- `anka usage` showed guessed prices of models it does not know as if they were right, and
  left out what Gemini uses for thinking.
- `anka ci` missed a failure if the same workflow passed for another event.
- `ollama/llama3`, without a tag, was not found.

## 0.19.0 (2026-12-25)

- VS Code has an Anka panel in the side bar: ask, watch the steps, go on or start anew, and
  apply or discard each change from its card. Requests from the commands and the light bulb
  appear there too.
- Tests of Swift packages are found and run without settings; on a Mac this needs Xcode.
  Tests of Gradle projects are found on Linux. Packages you have already downloaded are
  used, and your own Gradle folder is never changed.
- When tests of Gradle, Swift, or .NET cannot run, Anka says why.
- Security: a command in the sandbox could replace its build cache with a link, and so make
  another folder writable for the next command. Such links are now removed.
- In VS Code, a new change replaced one that still waited for a decision. Now both wait in
  the panel.
- In VS Code, the buttons of an old notification could apply or discard a newer change.

## 0.18.0 (2026-12-25)

- `anka usage` shows requests, tokens, and cost per day and per model, and the share of the
  current project (`--days`, `--json`). `/usage` also names the totals of today and this
  month. The numbers are kept only on your computer, without requests or code.
- Local models can also be written the way other tools do, such as `ollama/qwen3:4b`.

## 0.17.0 (2026-12-24)

- Faster repairs in projects with slow tests: the pytest files and Go packages that a change
  affects run first, and their failure goes to the model right away. A change still passes
  only with all tests.
- Tests no longer run once more than needed after a change without new untested lines.

Fixed, most of it new in 0.16:

- A finished, tested change was thrown away when following its lines took over a minute.
- `/ci` attached pictures and PDFs whose paths a log mentioned.
- `fallback_models` were not used when a provider reports missing credit as a bad request.
- `anka ci` called checks passed that were cancelled or shared a name with others, and
  worked on an old failure while its fix was still being checked.
- Signing out of an MCP server could be undone by another Anka renewing the sign-in, and a
  slow sign-in service held up the other servers.
- In VS Code, every request continued a change that waited, so answers were not shown. Now
  only *Go on…* continues it.
- The installer could lose the working version when it was interrupted twice.
- `anka run --continue` failed after an edit of an ignored file that was not applied.
- Lines were called untested when tests start programs without Anka's search path.

## 0.16.0 (2026-12-24)

New:

- `anka ci` and `/ci` read why the GitHub checks of your branch failed, and fix it.
- `anka mcp login <server>` signs you in to MCP servers on the network with your browser
  (OAuth), so they no longer need a fixed token in your settings.
- Files that Git ignores can be edited by Anka if it wrote them itself.

Fixed, mostly found by a review of everything since 0.11:

- A finished, tested change was thrown away when the model failed while adding more tests.
- Renaming missed files in projects with more than 2,000 files, and did not say so for
  files it could not read. Mixed line endings are now kept.
- A limit per minute was taken for a used-up quota, so a substitute took over for half an
  hour. A request that a model refuses no longer goes to a substitute, and local models are
  not replaced by cloud models of Ollama.
- Very long files could block Anka for more than a minute after a change.
- Damaged or replaced coverage files could crash or block a task whose tests had passed.
- Lines were wrongly called untested after form feeds, for `while True` on Python 3.9, and
  when tests start Python with `-I`.
- `anka run --continue` failed after a change to a file that Git ignores had been applied.
- VS Code and `--approval-mode Plan` did not say when existing tests had been changed. A new
  question in VS Code no longer loses a change that waits.
- The installer keeps the old version when an update fails.

## 0.15.0 (2026-12-24)

- `anka run --continue` builds on the last task, applied or not. In VS Code: *Go on…*.
- Claude models used through OpenRouter are asked to cache the conversation, so that long
  tasks no longer pay the full price for all of it in every step.

## 0.14.0 (2026-12-24)

- `fallback_models` in `~/.anka/anka.yaml`: models that take over when the chosen one does
  not answer. When a daily limit is used up, Anka no longer keeps asking the same model.
- New lines that no test runs are now also named for JavaScript and Go.
- Corrected in the guide: apart from `openrouter/free`, no model was ever replaced by
  another without being asked, although it said so.

## 0.13.0 (2026-12-24)

- New lines of Python that no test runs are named after each change, and as
  `untested_lines` in `anka run --json`. If the change came with tests, the model is asked
  once to cover them.
- `anka bench --agent '… {request}'` lets other agents do the same tasks, judged by the
  same hidden tests.
- `rename_symbol`: the model renames a function, class, or constant in all code files in one
  step, instead of editing file by file. You still see each file first if Anka asks before
  edits, and hooks for `edit_file` run for each of them.
- Fixed: model names such as `…:free` could appear as a small picture in messages.

## 0.12.0 (2026-12-24)

- An extension for VS Code: ask about the selection, get a tested change as a diff, and
  apply it as one step; *Fix with Anka* on errors.
- After an edit that changes how something is called or what it is worth, the model sees
  where it is used, so that callers are not forgotten.
- Several of your own agents can work at the same time.
- `anka bench --level hard`: six harder tasks, also in Go and JavaScript.
- Go and Rust tests on copies of a project share one build cache, so they start faster.
- An install script for macOS and Linux.
- Windows: the console works, but without a sandbox, so changes are not tested there.

## 0.11.0 (2026-12-24)

- Tests of Go, Rust, Maven, RSpec, Rake, and `make test` run without configuration, with a
  build cache per project. Missing downloads are named instead of blamed on the change.
- `code_map` tells the model where something is defined and used, what a file contains, and
  which parts of a project matter most, without reading whole files.
- Your own agents in `.anka/agents`, `.agents/agents`, or `.claude/agents`: `/agents`, `/<name>`.
- `anka issue <number>` solves a GitHub issue and opens a pull request; also as a GitHub Action.
- Repeated tasks: `anka queue add "…" --every 03:00`, `/queue every 1d …`.
- PDF files in requests and in the project.
- The sandbox also hides the credentials of Cargo, Maven, Gradle, NuGet, and RubyGems.

## 0.10.0 (2026-12-24)

- `anka bench` measures how well models work with Anka, on small tasks with hidden tests.
- Files that only come from trying a program out no longer end up in the change: the
  model is asked once to look at what its commands left behind.
- `--allow-test-changes` for tasks such as renaming a function, which `anka run` without
  questions and `anka work` could not finish because existing tests have to change.
- Fixed: `use_skill` could show files such as `.env` from a skill's folder to the model.
- Fixed: when improving weak tests went wrong, `anka run` and `anka work` lost the
  change that had already passed.
- Fixed: text in languages such as Turkish counted several times its size in edits, so
  conversations were summarized too early.
- Imports written over several lines are noticed when Anka names a file's users.
- Tests start faster after the first run, because the interpreter is remembered.

## 0.9.0 (2026-12-24)

- New attempts: when the tests still fail after all repairs, a task can start from
  scratch, if you like with a stronger model (`--attempts`, `--retry-model`).
- Queued tasks can run side by side (`anka work --parallel 3`, `/work 3`). Changes
  are applied one by one and tested again together with those that came first.
- Linters that print full paths, such as ESLint, no longer report old problems as new.

## 0.8.0 (2026-12-24)

- Hooks: your own commands before and after each tool, and when a request is done.
  They can stop a call, comment on it for the model, or notify you.
- Linters and type checkers: name them under `lint`, and the model fixes the
  problems that its change brought in. Older ones are left alone.
- Anka says so when a local model answers because the chosen one is not available.
- Old tool results are left out later than in 0.7. Measured on simulated
  conversations, 0.7 could make short ones more expensive for models with a
  prompt cache.

## 0.7.0 (2026-12-24)

- Tests that Anka writes are also run on the old code. If they pass there, they
  prove nothing, and the model is asked to improve them.
- Second look (`validation.second_look`, `anka run --second-look`): the model
  describes its patch without knowing the request, then compares the two.
- Skills: folders with instructions for one kind of task, in the open Agent Skills
  format. `/skills` lists them, `/name` uses one.
- After an edit, the model is told which files import the changed one.
- Long results of old tool calls are no longer sent again and again, which saves
  tokens in long conversations. Claude and Gemini models are excepted, because
  their signed reasoning does not allow it.
- `/review main` reviews everything since a branch.
- Bugs are reproduced with a failing test before they are fixed.

## 0.6.0 (2026-12-24)

- Helpers: for questions that need much reading, Anka sends up to four helpers that
  search the project at the same time and return only their answers.
- `/rewind` goes back to before any earlier request, with or without the files.
- `/remember` notes something for all later conversations, in this project or in all.
- MCP servers can be reached by an address, not only started as a program.
- Of very long project instructions, the end is read as well.

## 0.5.0 (2026-12-24)

- Anka can start programs that keep running, such as a development server, read
  their output, and try them out. It asks before each start; `/programs` lists and
  stops them, and leaving Anka ends them.
- Formatters: name them in `.anka.yaml` under `format`, and Anka runs them on the
  files it changed, before the tests.
- `/pr` opens a pull request for the work on the current branch.
- `/export` saves the conversation as a Markdown file.
- `anka --continue` picks up the latest conversation in the folder.

## 0.4.1 (2026-12-24)

- Tool calls that some free models write in their own markup are carried out
  instead of being shown as an answer.

## 0.4.0 (2026-12-24)

- Pictures: mention one with `@shot.png`, drop it into the terminal, or press
  `Ctrl+V` to attach the one in the clipboard. `anka run` takes `--image`.
- Web search: works without a key on Stack Overflow, and on the whole web with
  Brave Search, Tavily, or your own SearXNG server. Anka shows you the query first.
- Local models that cannot chat, such as embedding models, are no longer offered
  or used as a replacement.

## 0.3.0 (2026-12-24)

- MCP: tools of other programs can be used in the console. Anka asks before each
  one unless you allow it for good; `/mcp` lists the servers.
- Any server that speaks the OpenAI protocol can provide the model, for example
  LM Studio, llama.cpp, vLLM, or Groq.
- `anka run` for scripts: `--json` prints the result as one document, `--stdin`
  adds what is piped in, and `--approval-mode Plan` changes nothing.
- Results of `anka run --json`, the API, and `anka queue show` contain the change
  as a patch.
- Mistakes in `anka.yaml` are reported instead of ignored, and a section in a
  project's `.anka.yaml` adds to yours instead of replacing it.

## 0.2.0 (2026-12-24)

- `anka run`, `anka work`, `/work`, and the API now work step by step like the
  console: they search, edit in small steps, run commands, and correct
  themselves. The limits of five files and 60,000 characters per file are gone.
- They do so on a copy. Your project changes only at the end, as a whole, and
  under the same conditions as before.
- Tasks can delete files, and `anka undo` brings them back.
- `anka run` also answers questions about a project.
- `anka work` refuses changes that pass only because test settings such as
  `conftest.py` or `pytest.ini` were changed.
- Task results in the API and `anka queue show` contain what the model said.

## 0.1.0 (2026-12-24)

The first release of Anka Code.

- A console agent that searches, reads, edits, runs commands, and corrects
  itself, and that you can steer while it works.
- Edits are shown as a diff and wait for approval; modes for editing freely and
  for planning only.
- Commands run in a sandbox without network, credentials, or access outside the
  project. Exceptions are asked for one by one.
- The project's tests run on a copy after a change, and failures are repaired.
- `/undo` and `anka undo` revert a request as a whole.
- `anka queue` and `anka work` run tasks unattended and apply only changes whose
  tests pass.
- Anthropic, OpenAI, Gemini, DeepSeek, OpenRouter, and local Ollama models.
- An animated mascot, four color palettes, and a console in English and Turkish.
- An optional REST API for one workspace.
