# What we build on

Ideas that were measured elsewhere, and what Anka does with them. A number from a paper is a reason
to try something, not proof that it helps here: an idea stays only when paired runs of
`anka bench` show it. The numbers come from different setups and do not add up.

| Idea | Measured there | In Anka |
|---|---|---|
| Try again, and choose by a test that fails on the old code and passes on the new | 37.8% → 52.8% solved ([2610.03984](https://arxiv.org/html/2610.03984)) | yes, `--attempts` |
| Repair what one model gets wrong most often | 19.5% → 41.5% from a minimal start ([2606.09498](https://arxiv.org/pdf/2606.09498)) | yes, for silent, cut-off and stuck replies |
| Name the tests that belong to an edited file | 6.1% → 1.8% of old tests broken, none more solved ([2603.17973](https://arxiv.org/html/2603.17973v1)) | to be tried |
| A reviewer that reads the change before the request | 56.2% → 63.2% ([2608.08950](https://arxiv.org/html/2608.08950)) | `second_look`, off until measured |
| Leave old tool output out | half the cost, about as many solved ([2508.21433](https://arxiv.org/abs/2508.21433)) | yes |

Measured not to help, so not built: several agents with roles on one task
([2612.28759](https://arxiv.org/html/2612.28759v1)), a loop in which the model audits itself
([2610.03984](https://arxiv.org/html/2610.03984)), machine-written project overviews
([2602.11988](https://arxiv.org/pdf/2602.11988)), a longer system prompt by itself
([2604.25850](https://arxiv.org/pdf/2604.25850)).

Tried here on three tasks that a small free model gets wrong, one to three runs each, so a hint and
not a proof: asking the model to attack its own change found none of the three mistakes, and tests
written from the documentation by a second model that never saw the change found none of the two that
were tried. The model knows the rule but does not try it at the place that broke. So Anka compares
what the old and the new code do on the same calls, without asking a model.

That check was run over 25 real solutions of one free model, working in two agents, to the hard
Python tasks. Of the 10 wrong ones, all but one passed the tests they came with; in 3 it showed the very mistake, such as
`index.add(1,'b'); index.add(1,'a'); index.range(1,1): ['a'] -> ['a', 'a']`. Of the 15 right ones it
spoke in one, naming the change that was asked for. How often a model then repairs its work is not
measured yet.

**How a small model best changes a file.** Four ways were tried with three models that run on a
laptop (gemma3 4B, qwen3 4B, and a tuned qwen3 8B), on 16 small tasks, twice each: an exact old text
with a new one, line numbers, a patch, and the whole file. The exact text was the best for all three,
so Anka does not choose a way per model. What helped was reading the calls that went wrong. Told that
a text stands in two places and that `replace_all` exists, the models set it and changed both; and
asked for more lines around it, they could not copy them. They do know the line, so now the tool asks
for that. It also takes the whole line away when its text is deleted, and understands line numbers and
indentation copied half. On 20 new tasks that nobody had looked at, one run per model, the right
results went from 26 to 34 of 60, and files with a wrong place changed from 19 to 9.

We also read the open source of other agents for ideas. No code is taken from them.
