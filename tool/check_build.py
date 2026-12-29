"""Starts dist/transcription-in-room-button-control-panel, and checks that it connects to a server

Run it after tool/build.py. It has its own server and simulates the pins, so it doesn't need a
Raspberry Pi and never uses the real buttons and lights.
"""

import platform
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import grpc

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from cvc.transcription.room.v1 import room_pb2, room_pb2_grpc

# It unpacks itself first, which can be slow
TIMEOUT = 60


class RoomService(room_pb2_grpc.RoomServiceServicer):
    def __init__(self) -> None:
        self.connected = threading.Event()
        self.stopping = threading.Event()

    def WatchRooms(self, request, context):
        yield room_pb2.WatchRoomsResponse(rooms=[{"uuid": "check", "name": "Check"}])
        self.connected.set()
        self.stopping.wait(TIMEOUT)


def main() -> int:
    service = RoomService()
    server = grpc.server(ThreadPoolExecutor())
    room_pb2_grpc.add_RoomServiceServicer_to_server(service, server)
    port = server.add_insecure_port("127.0.0.1:0")
    server.start()
    with tempfile.TemporaryDirectory() as directory:
        # Without the PATH, so it can't use the Python that is installed here
        environment = {
            "GPIOZERO_PIN_FACTORY": "mock",
            "GPIOZERO_MOCK_PIN_CLASS": "mockpwmpin",
            "SCRIBE_SERVER_URL": f"http://127.0.0.1:{port}",
            "SCRIBE_API_KEY": "check",
            "SCRIBE_ROOM1_UUID": "check",
            # Nothing calls them
            **{f"SCRIBE_ROOM1_{verb}_WEBHOOK": "http://127.0.0.1:1/" for verb in ("START", "PAUSE", "STOP")},
            "TMPDIR": directory,
        }
        panel = subprocess.Popen([ROOT / "dist" / "transcription-in-room-button-control-panel"], env=environment, cwd=directory)
        connected = service.connected.wait(TIMEOUT)
        panel.terminate()
        try:
            stopped = panel.wait(20)
        except subprocess.TimeoutExpired:
            panel.kill()
            stopped = None
    service.stopping.set()
    server.stop(grace=None).wait()
    if not connected:
        print("It doesn't connect to the server", file=sys.stderr)
        return 1
    if stopped != 0:
        print(f"It connects, but doesn't stop like it should: {stopped}", file=sys.stderr)
        return 1
    print(f"It works on {platform.machine()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
