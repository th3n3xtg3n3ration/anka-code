# Anka Code for VS Code

A coding agent that tests its work. Ask for a change; Anka makes it on a copy of the
project, runs your tests, and shows you the result as a diff. Nothing touches your files
before you press **Apply**, and one Undo takes it back.

- `Cmd+Alt+A` / `Ctrl+Alt+A`: a question or a change, about the selection or the file
- *Go on…*: ask for something else about the change you see, before or after applying it
- The light bulb on an error: *Fix with Anka*
- *Anka: Review My Changes*: looks for bugs in what you have not committed yet
- *Anka: Open the Console*: the full agent beside your code

It needs [Anka Code](https://github.com/th3n3xtg3n3ration/anka-code) on your computer, with
a model set up. If `anka` is not on the PATH, set `anka.command` in the settings.
