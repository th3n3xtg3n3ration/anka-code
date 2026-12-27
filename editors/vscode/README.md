# Anka Code for VS Code

A coding agent that tests its work. Ask for a change; Anka makes it on a copy of the
project, runs your tests, and shows you the result as a diff. Nothing touches your files
before you press **Apply**, and one Undo takes it back.

- `Cmd+Alt+A` / `Ctrl+Alt+A`: a question or a change, about the selection or the file
- The Anka panel in the side bar: ask, watch the steps, and see the conversation of this
  session. Each change has a card with *Show diff*, *Apply*, and *Discard*. Going on builds
  on the last request; starting anew does not. The file or selection a request is about
  stands above the field, and can be left out.
- *Plan and Questions* (a second view in the Anka side bar): the plan of a request as steps with
  their state, and each question of the agent with its whole diff or command and the buttons it
  offers. It talks to `anka acp`, the Agent Client Protocol; Escape says no to the question that
  waits. A question nobody answers is refused when the view closes.
- *Go on…*: ask for something else about the change you see, before or after applying it
- The light bulb on an error: *Fix with Anka*
- *Anka: Review My Changes*: looks for bugs in what you have not committed yet
- *Anka: Open the Console*: the full agent beside your code

It needs [Anka Code](https://github.com/th3n3xtg3n3ration/anka-code) on your computer, with
a model set up. If `anka` is not on the PATH, set `anka.command` in the settings.

Settings: `anka.command` (the program), `anka.model` (empty: the model the terminal uses),
and `anka.budget` (the most USD one request may cost; 2 by default).
