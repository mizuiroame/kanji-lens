"""Entry point of the portable Windows build."""

import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()
    from kanjilens.cli import main

    sys.exit(main())
