"""Reviewarr: a self-hosted review journal for your movies, shows and anime."""
VERSION = "0.9.7.1"

import os as _os
import re as _re

# the release channel of this image, set when GitHub Actions builds it: "stable" (a v* tag on main) or
# "develop" (the develop branch); empty for a local build. COMMIT is the short commit id it was built from.
CHANNEL = _os.environ.get("REVIEWARR_CHANNEL", "") if _os.environ.get("REVIEWARR_CHANNEL") in ("stable", "develop") else ""
COMMIT = (_os.environ.get("REVIEWARR_COMMIT") or "")[:7] if _re.fullmatch(r"[0-9a-f]{7,40}", _os.environ.get("REVIEWARR_COMMIT") or "") else ""
