"""Runs in the sandbox. Gives `coli run` a question from stdin.

`coli` takes the question only as an argument, and every user on a computer can read the arguments
of every process. `coli` is a Python script, so it runs inside this process and nobody sees them.
"""

import os
import runpy
import sys

coli, *options = sys.argv[1:]
question = sys.stdin.read()
os.dup2(os.open(os.devnull, os.O_RDONLY), 0)
sys.path.insert(0, os.path.dirname(coli))
sys.argv = [coli, "run", *options, "--", question]
runpy.run_path(coli, run_name="__main__")
