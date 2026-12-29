"""The buttons and the light of a room"""

import logging
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from enum import Enum

from gpiozero import PWMLED, Button

from cvc.transcription.room.v1 import types_pb2
from cvc.transcription.transcription.v1 import types_pb2 as transcription_pb2
from transcription_in_room_button_control_panel.config import RoomConfig, Verb

logger = logging.getLogger(__name__)

# Brightness of the light, from 0 to 1. Dim on purpose.
RED_READY = 0.05
GREEN_RECORDING = 0.15
# Red and green
AMBER = (0.08, 0.08)
ERROR_BLINK = 0.30

# In seconds
WEBHOOK_TIMEOUT = 5
# The server has to report the new state within this time
CONFIRM_TIME = 8
# How long the light blinks after a press that didn't work
ERROR_TIME = 3
BOUNCE_TIME = 0.05


class State(Enum):
    IDLE = "idle"
    RECORDING = "recording"
    PAUSED = "paused"


_STATES = {
    transcription_pb2.RECORDING: State.RECORDING,
    transcription_pb2.PAUSED: State.PAUSED,
    transcription_pb2.STOPPED: State.IDLE,
}

# What the room should be in after each webhook
_EXPECTED = {Verb.START: State.RECORDING, Verb.PAUSE: State.PAUSED, Verb.STOP: State.IDLE}


class Room:
    """The buttons call the webhooks. The light shows what the server says, so it's also right
    when someone uses the app."""

    def __init__(self, config: RoomConfig) -> None:
        self.name = config.name
        self.uuid = config.uuid
        self._webhooks = config.webhooks

        # The buttons, the webhooks and the server all have their own thread
        self._lock = threading.RLock()
        # None while it isn't known
        self._state: State | None = None
        # Why the server can't transcribe
        self._problem: str | None = None
        self._missing = False
        # The webhook that isn't confirmed yet
        self._pending: Verb | None = None
        self._pending_until = 0.0
        self._error_until = 0.0
        # Only one thread, so webhooks arrive in the order of the presses
        self._sender = ThreadPoolExecutor(max_workers=1)

        # The light is common-anode: a color is on when its pin is low
        self.red = PWMLED(config.pins.red, active_high=False)
        self.green = PWMLED(config.pins.green, active_high=False)
        # The buttons connect the pin to ground, and the Raspberry Pi pulls it up
        self.record_button = Button(config.pins.record, pull_up=True, bounce_time=BOUNCE_TIME)
        self.end_button = Button(config.pins.end, pull_up=True, bounce_time=BOUNCE_TIME)
        self.record_button.when_pressed = self._on_record
        self.end_button.when_pressed = self._on_end

    @property
    def state(self) -> State | None:
        with self._lock:
            return self._state

    def update(self, info: types_pb2.Room | None) -> None:
        """Uses what the server says about this room. None if the server doesn't have it."""
        with self._lock:
            if info is None:
                if not self._missing:
                    logger.error("%s: the server has no room %s", self.name, self.uuid)
                self._missing = True
                self._state = self._problem = None
                return
            self._missing = False

            state, problem = State.IDLE, None
            if info.HasField("transcription"):
                last = info.transcription
                state = _STATES.get(last.state)
                if state == State.RECORDING and last.HasField("problem"):
                    problem = last.problem
            if state != self._state:
                logger.info("%s: %s", self.name, state.value if state else "unknown state")
            if problem and problem != self._problem:
                logger.warning("%s: not transcribing: %s", self.name, problem)
            self._state, self._problem = state, problem
            if self._pending and _EXPECTED[self._pending] == state:
                self._pending = None
                self._error_until = 0.0

    def disconnected(self) -> None:
        with self._lock:
            self._state = self._problem = None

    def _on_record(self) -> None:
        with self._lock:
            if self._pending:
                # Still busy with the last press
                return
            if self._state is None:
                # It could be to start or to pause
                logger.warning("%s: ignored the record button, because the state isn't known", self.name)
                return
            self._send(Verb.PAUSE if self._state == State.RECORDING else Verb.START)

    def _on_end(self) -> None:
        with self._lock:
            if self._pending == Verb.STOP or (self._state == State.IDLE and not self._pending):
                return
            # Also without a connection, because stopping is always safe
            self._send(Verb.STOP)

    def _send(self, verb: Verb) -> None:
        logger.info("%s: sending %s", self.name, verb.value)
        self._pending = verb
        self._pending_until = time.monotonic() + CONFIRM_TIME
        self._sender.submit(self._call_webhook, verb)

    def _call_webhook(self, verb: Verb) -> None:
        request = urllib.request.Request(self._webhooks[verb], data=b"", method="POST")
        try:
            with urllib.request.urlopen(request, timeout=WEBHOOK_TIMEOUT):
                # update() confirms that it worked
                return
        except urllib.error.HTTPError as error:
            body = error.read(200).decode(errors="replace").strip()
            reason = f"HTTP {error.code} {body}"
        except Exception as error:
            reason = str(error)
        with self._lock:
            self._failed(verb, reason)

    def _failed(self, verb: Verb, reason: str) -> None:
        logger.error("%s: %s failed: %s", self.name, verb.value, reason)
        if self._pending == verb:
            self._pending = None
        self._error_until = time.monotonic() + ERROR_TIME

    def tick(self) -> None:
        """Updates the light. Has to be called about 10 times a second."""
        with self._lock:
            now = time.monotonic()
            if self._pending and now > self._pending_until:
                self._failed(self._pending, "the room didn't change")

            if self._state is None or self._problem or now < self._error_until:
                self.red.value = ERROR_BLINK if int(now * 4) % 2 == 0 else 0
                self.green.value = 0
            elif self._state == State.RECORDING:
                self.red.value, self.green.value = 0, GREEN_RECORDING
            elif self._state == State.PAUSED:
                self.red.value, self.green.value = AMBER
            else:
                self.red.value, self.green.value = RED_READY, 0

    def close(self) -> None:
        # Let the last press get through
        self._sender.shutdown(wait=True)
        self.red.value = self.green.value = 0
