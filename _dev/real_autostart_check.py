"""Real registry check with a TEST-ONLY value name (never "moum player"); the value is removed at the end."""
import sys
sys.path.insert(0, "src")
from moum_player.platform.autostart import Autostart, WinBackend

NAME = "moum player TEST (delete me)"
au = Autostart(WinBackend(NAME))
try:
    assert not au.is_enabled()
    assert au.enable(True)
    print("enabled:", au.is_enabled(), "minimized:", au.is_minimized())
    print("value:", au.backend.read())
finally:
    au.disable()
print("after remove:", au.is_enabled(), au.backend.read())
