"""PyInstaller entry point for PhonePrintHelper.exe."""

import sys

from phone_print.launcher import main

if __name__ == "__main__":
    sys.exit(main())
