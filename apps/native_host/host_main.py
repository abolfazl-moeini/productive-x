"""Native host entry (dev checkout). Installed wheels use the
pxx-native-host console script instead."""
import sys
from pathlib import Path

_here = Path(__file__).resolve()
for _candidate in (_here.parents[2] / "packages" / "pxx" / "src",):
    if _candidate.exists() and str(_candidate) not in sys.path:
        sys.path.insert(0, str(_candidate))

from pxx.adapters.native_host import main

if __name__ == "__main__":
    main()
