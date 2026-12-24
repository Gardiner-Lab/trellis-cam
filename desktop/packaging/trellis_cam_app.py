"""Entry point of the packaged Trellis Cam app (PyInstaller): see README.md here."""
import multiprocessing
import sys

from trellis_app.main import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
