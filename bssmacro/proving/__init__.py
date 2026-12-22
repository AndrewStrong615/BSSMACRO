"""How a change gets from an idea to andrew's version (docs/WORKFLOW.md).

* :mod:`.scoreboard` reads a live round's log and gives every field a pass or
  fail on five checks, worst field first;
* :mod:`.rounds` plays a live round, short or all 17 fields, and saves what
  was on screen before each failure;
* :mod:`.cases` keeps the list of live failures and the tests that replay them;
* :mod:`.release` decides whether the test version may become andrew's.
"""
