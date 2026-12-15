#!/usr/bin/env python3
"""Open the local workbench on an available loopback port."""
import os
from pathlib import Path
import sys


def main():
    if sys.version_info < (3, 10):
        print("IPC Casebook needs Python 3.10 or newer. This interpreter is " + sys.version.split()[0] + ".", file=sys.stderr)
        print("Choose a supported Python installation and run this launcher again.", file=sys.stderr)
        return 2
    root = Path(__file__).resolve().parents[1]
    os.chdir(root)
    sys.path.insert(0, str(root))
    from ipc_casebook.cli import main as cli_main
    return cli_main(["serve", "--open", "--port", "0", *sys.argv[1:]])


if __name__ == "__main__":
    raise SystemExit(main())
