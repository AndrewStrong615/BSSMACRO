# Working on Honeywise Macro

Read [docs/WORKFLOW.md](docs/WORKFLOW.md) before changing how the macro plays. In short:

* Branch from `test` and open pull requests to `test`. Never merge anything else into `main`:
  andrew's copy updates itself from it. `main` only takes `test`, with the proof of a clean
  17-field round (`python -m bssmacro release <round>`).
* Take the first problem of the newest scoreboard, one cause at a time.
* Replay it in a test before it gets time on the PC (`python -m bssmacro cases <field>`).
* Tests: `python -m pytest -q -n auto` (about 3 minutes; run only the failing ones while fixing).
