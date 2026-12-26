"""Emby media source (0.8.11, experimental): the same as Jellyfin (jellyfin.MediaServer), with Emby's differences.

Emby and Jellyfin share their API (Jellyfin was born from Emby). What changes, from Emby's own documentation:
- item ids are numbers (32 hex characters on old servers): both are accepted, nothing else goes in a path;
- the key travels in the X-Emby-Token header, who is asking in X-Emby-Authorization (never in a URL);
- every path starts with /emby, which every Emby version answers (old ones need it);
- the web app's link of a title is /web/index.html#!/item?id=<id>&serverId=<server>.

In the library an Emby item has the key "em" + its id (as Tracearr's plays, tracearr.keys_for). A title also on Plex
or Jellyfin stays one title and gains the Emby id (field "em"). Users signed in to Emby only with Emby Connect need a
local password on the server to link their account (Emby › Users › the user › Password).
0.9.7, tried on a real Emby 4.10.3: the year, the date of a play and the episode counts come only when asked (EMBY_MORE,
user_items, _count), a premiere is the midnight of the server's clock (_date), and a Like is accepted and not kept (NoThumbs)."""
import re
import sys

from .jellyfin import MediaServer, _bind, API
from .util import urlopen as _urlopen  # noqa: F401  (replaced by the tests; used through SERVER.mod)

ID = re.compile(r"[0-9]{1,19}|[0-9a-f]{32}")
PREFIX = "em"

SERVER = MediaServer(sys.modules[__name__], "Emby", "emby", PREFIX, "emby", ID, base="/emby", emby=True)
globals().update(_bind(SERVER, API))
