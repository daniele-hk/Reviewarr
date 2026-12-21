"""Emby media source (0.8.11, experimental): the same as Jellyfin (jellyfin.MediaServer), with Emby's differences.

Emby and Jellyfin share their API (Jellyfin was born from Emby). What changes, from Emby's own documentation:
- item ids are numbers (32 hex characters on old servers): both are accepted, nothing else goes in a path;
- the key travels in the X-Emby-Token header, who is asking in X-Emby-Authorization (never in a URL);
- every path starts with /emby, which every Emby version answers (old ones need it);
- the web app's link of a title is /web/index.html#!/item?id=<id>&serverId=<server>.

In the library an Emby item has the key "em" + its id (as Tracearr's plays, tracearr.keys_for). A title also on Plex
or Jellyfin stays one title and gains the Emby id (field "em"). Users signed in to Emby only with Emby Connect need a
local password on the server to link their account (Emby › Users › the user › Password). Not tested on a real Emby
server: the guide and the Integrations tile say "Experimental"."""
import re
import sys

from .jellyfin import MediaServer, _bind, API
from .util import urlopen as _urlopen  # noqa: F401  (replaced by the tests; used through SERVER.mod)

ID = re.compile(r"[0-9]{1,19}|[0-9a-f]{32}")
PREFIX = "em"

SERVER = MediaServer(sys.modules[__name__], "Emby", "emby", PREFIX, "emby", ID, base="/emby", emby=True)
globals().update(_bind(SERVER, API))
