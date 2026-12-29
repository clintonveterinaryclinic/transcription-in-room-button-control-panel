"""These use simulated pins, and call webhooks on localhost"""

import threading
import time
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from gpiozero import Device
from gpiozero.pins.mock import MockFactory, MockPWMPin

from cvc.transcription.room.v1 import types_pb2
from cvc.transcription.transcription.v1 import types_pb2 as transcription_pb2
from transcription_in_room_button_control_panel import room as room_module
from transcription_in_room_button_control_panel.config import Pins, RoomConfig, Verb
from transcription_in_room_button_control_panel.room import AMBER, ERROR_BLINK, GREEN_RECORDING, RED_READY, Room, State

RECORDING, PAUSED, STOPPED = transcription_pb2.RECORDING, transcription_pb2.PAUSED, transcription_pb2.STOPPED


class Webhooks:
    """The webhooks of the server. Remembers which ones were called."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.status = 200
        # Clear it to keep the calls waiting
        self.answer = threading.Event()
        self.answer.set()
        webhooks = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                webhooks.calls.append(self.path.removeprefix("/webhook/"))
                webhooks.answer.wait(10)
                self.send_response(webhooks.status)
                self.end_headers()
                self.wfile.write(b"the microphone is offline")

            def log_message(self, *_: object) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/webhook/"


@pytest.fixture
def webhooks() -> Iterator[Webhooks]:
    webhooks = Webhooks()
    # The default would make every test wait half a second at the end
    threading.Thread(target=webhooks.server.serve_forever, args=(0.01,)).start()
    yield webhooks
    webhooks.answer.set()
    webhooks.server.shutdown()
    webhooks.server.server_close()


@pytest.fixture
def room(webhooks: Webhooks) -> Iterator[Room]:
    Device.pin_factory = MockFactory(pin_class=MockPWMPin)
    pins = Pins(record=17, end=23, red=27, green=22)
    room = Room(RoomConfig("room1", "uuid", pins, {verb: webhooks.url + verb.value for verb in Verb}))
    yield room
    webhooks.answer.set()
    room.close()
    Device.pin_factory.close()
    Device.pin_factory = None


def info(state: int | None = None, problem: str | None = None) -> types_pb2.Room:
    result = types_pb2.Room(uuid="uuid")
    if state is not None:
        result.transcription.state = state
        if problem:
            result.transcription.problem = problem
    return result


def press(button: object) -> None:
    button.pin.drive_low()
    button.pin.drive_high()


def wait_for(condition: Callable[[], bool]) -> None:
    end = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < end, "it took too long"
        time.sleep(0.005)


def light(room: Room) -> tuple[float, float]:
    room.tick()
    return round(room.red.value, 3), round(room.green.value, 3)


def blinks(room: Room, monkeypatch: pytest.MonkeyPatch) -> bool:
    """If the light is red for a quarter of a second, then off for one"""
    now = float(int(time.monotonic()) + 1)
    seen = []
    with monkeypatch.context() as patch:
        for part in (0, 0.25, 0.5, 0.75):
            patch.setattr(room_module.time, "monotonic", lambda part=part: now + part)
            seen.append(light(room))
    return seen == [(ERROR_BLINK, 0), (0, 0)] * 2


def test_light(room: Room, monkeypatch: pytest.MonkeyPatch) -> None:
    # Nothing is known before the server says something
    assert blinks(room, monkeypatch)
    room.update(info())
    assert light(room) == (RED_READY, 0)
    room.update(info(RECORDING))
    assert light(room) == (0, GREEN_RECORDING)
    room.update(info(PAUSED))
    assert light(room) == AMBER
    room.update(info(STOPPED))
    assert light(room) == (RED_READY, 0)
    # Not a state that we know
    room.update(info(99))
    assert blinks(room, monkeypatch)


def test_light_of_problems(room: Room, monkeypatch: pytest.MonkeyPatch) -> None:
    room.update(info(RECORDING, "the microphone is offline"))
    assert blinks(room, monkeypatch)
    # It only matters while it's recording
    room.update(info(PAUSED, "the microphone is offline"))
    assert light(room) == AMBER
    room.update(None)
    assert blinks(room, monkeypatch)
    room.update(info(RECORDING))
    room.disconnected()
    assert blinks(room, monkeypatch)


def test_light_is_common_anode(room: Room) -> None:
    room.update(info())
    room.tick()
    assert room.red.pin.state == pytest.approx(1 - RED_READY)
    assert room.green.pin.state == 1


def test_record_button(room: Room, webhooks: Webhooks) -> None:
    for before, verb, after in [
        (info(), "START", RECORDING),
        (info(RECORDING), "PAUSE", PAUSED),
        (info(PAUSED), "START", RECORDING),
    ]:
        room.update(before)
        webhooks.calls.clear()
        press(room.record_button)
        wait_for(lambda: webhooks.calls == [verb])
        room.update(info(after))


def test_end_button(room: Room, webhooks: Webhooks) -> None:
    room.update(info())
    press(room.end_button)
    for state in (RECORDING, PAUSED):
        room.update(info(state))
        webhooks.calls.clear()
        press(room.end_button)
        wait_for(lambda: webhooks.calls == ["STOP"])
        room.update(info(STOPPED))
        assert room.state == State.IDLE


def test_nothing_to_end(room: Room, webhooks: Webhooks) -> None:
    room.update(info())
    press(room.end_button)
    room.close()
    assert webhooks.calls == []


def test_without_a_connection(room: Room, webhooks: Webhooks) -> None:
    # It could be to start or to pause, but stopping is always safe
    press(room.record_button)
    press(room.end_button)
    room.close()
    assert webhooks.calls == ["STOP"]


def test_pressing_too_fast(room: Room, webhooks: Webhooks) -> None:
    webhooks.answer.clear()
    room.update(info())
    press(room.record_button)
    press(room.record_button)
    # Stopping doesn't wait for the server to confirm the start, but is sent after it
    press(room.end_button)
    press(room.end_button)
    wait_for(lambda: webhooks.calls == ["START"])
    webhooks.answer.set()
    room.close()
    assert webhooks.calls == ["START", "STOP"]


def test_failed_webhook(
    room: Room, webhooks: Webhooks, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    webhooks.status = 409
    room.update(info())
    press(room.record_button)
    wait_for(lambda: "START failed" in caplog.text)
    assert "HTTP 409 the microphone is offline" in caplog.text
    # The URL is secret
    assert webhooks.url not in caplog.text
    assert blinks(room, monkeypatch)
    # It can be tried again right away
    webhooks.status = 200
    press(room.record_button)
    wait_for(lambda: webhooks.calls == ["START", "START"])
    room.update(info(RECORDING))
    assert light(room) == (0, GREEN_RECORDING)


def test_unconfirmed_webhook(
    room: Room, webhooks: Webhooks, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(room_module, "CONFIRM_TIME", 0)
    room.update(info())
    press(room.record_button)
    wait_for(lambda: webhooks.calls == ["START"])
    room.tick()
    assert "START failed: the room didn't change" in caplog.text
    assert blinks(room, monkeypatch)
