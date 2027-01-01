"""Starts SAYLI. Run as `python3 -I deploy/sayli.py`, never as `python3 -m sayli`: -m looks for
modules in the current folder first, so a pack holding its own argparse.py would run outside the sandbox."""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from sayli.cli import main

raise SystemExit(main())
