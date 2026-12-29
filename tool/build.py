"""Builds the control panel as one file that doesn't need Python:
dist/transcription-in-room-button-control-panel

It only works on the same kind of processor as the one it was built on, and on the
same or a newer version of the operating system.
"""

import subprocess
import sys
from importlib.util import find_spec

import apply_proto

NAME = "transcription-in-room-button-control-panel"


def main() -> int:
    # PyInstaller would only warn about it, and the pins wouldn't work
    if find_spec("lgpio") is None:
        print('lgpio isn\'t installed. See "Libraries" in README.md, or use make build.', file=sys.stderr)
        return 1
    if error := apply_proto.main():
        return error
    root = apply_proto.ROOT
    command = [
        *(sys.executable, "-m", "PyInstaller"),
        *("--onefile", "--clean", "--noconfirm", "--log-level=WARN"),
        *("--name", NAME),
        # gpiozero finds these by name when it starts, so PyInstaller can't see that they are
        # needed. The mock is for tool/check_build.py.
        *("--copy-metadata", "gpiozero"),
        *("--hidden-import", "gpiozero.pins.lgpio"),
        *("--hidden-import", "gpiozero.pins.mock"),
        *("--paths", str(apply_proto.SOURCE_DIR)),
        *("--distpath", str(root / "dist")),
        *("--workpath", str(root / "build")),
        *("--specpath", str(root / "build")),
        str(apply_proto.SOURCE_DIR / "transcription_in_room_button_control_panel" / "__main__.py"),
    ]
    if error := subprocess.run(command).returncode:
        return error
    print(f"Built {root / 'dist' / NAME}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
