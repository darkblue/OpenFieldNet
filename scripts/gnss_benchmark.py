"""Use the installed, versioned GNSS runtime."""

import sys

from ofn_edge.gnss_cli import main

if __name__ == "__main__":
    sys.argv[1:1] = ["benchmark"]
    sys.exit(main())
