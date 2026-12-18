import multiprocessing
import sys

from trellis_app.main import main

if __name__ == "__main__":
    multiprocessing.freeze_support()  # a packaged app re-runs itself for worker processes
    sys.exit(main())
