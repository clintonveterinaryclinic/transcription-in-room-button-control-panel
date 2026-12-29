"""These use a real client and server, connected through localhost"""

import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from queue import Queue

import grpc
import pytest

from cvc.transcription.room.v1 import room_pb2, room_pb2_grpc, types_pb2
from transcription_in_room_button_control_panel import __main__ as main_module
from transcription_in_room_button_control_panel import server as server_module
from transcription_in_room_button_control_panel.config import ServerConfig
from transcription_in_room_button_control_panel.server import watch_forever

ROOMS = [types_pb2.Room(uuid="1", name="Exam 1"), types_pb2.Room(uuid="2", name="Exam 2")]


class RoomService(room_pb2_grpc.RoomServiceServicer):
    """Every stream sends the next item of answers. An error ends it, and None keeps it open."""

    def __init__(self, answers: list) -> None:
        self.answers = answers
        self.stopping = threading.Event()

    def WatchRooms(self, request: room_pb2.WatchRoomsRequest, context: grpc.ServicerContext) -> Iterator:
        if dict(context.invocation_metadata()).get("x-api-key") != "key":
            context.abort(grpc.StatusCode.UNAUTHENTICATED, "wrong key")
        while self.answers:
            answer = self.answers.pop(0)
            if isinstance(answer, grpc.StatusCode):
                context.abort(answer, "an error")
            if answer is None:
                break
            yield room_pb2.WatchRoomsResponse(rooms=answer)
        self.stopping.wait(10)


@contextmanager
def serve(answers: list) -> Iterator[ServerConfig]:
    service = RoomService(answers)
    server = grpc.server(ThreadPoolExecutor())
    room_pb2_grpc.add_RoomServiceServicer_to_server(service, server)
    port = server.add_insecure_port("127.0.0.1:0")
    server.start()
    try:
        yield ServerConfig(f"http://127.0.0.1:{port}", "key")
    finally:
        service.stopping.set()
        server.stop(grace=None).wait()


class FakeRoom:
    def __init__(self, uuid: str) -> None:
        self.uuid = uuid
        self.events: Queue[str] = Queue()

    def update(self, info: types_pb2.Room | None) -> None:
        self.events.put(info.name if info else "missing")

    def disconnected(self) -> None:
        self.events.put("disconnected")

    def next(self) -> str:
        return self.events.get(timeout=10)


@pytest.fixture
def start(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[ServerConfig, list[FakeRoom]], None]]:
    # So stopping doesn't have to wait for the stream
    monkeypatch.setattr(server_module, "WATCH_TIME", 0.5)
    monkeypatch.setattr(server_module, "RETRY_DELAY", 0.01)
    stopping = threading.Event()
    threads = []

    def start(config: ServerConfig, rooms: list[FakeRoom]) -> None:
        threads.append(threading.Thread(target=watch_forever, args=(config, rooms, stopping)))
        threads[-1].start()

    yield start
    stopping.set()
    for thread in threads:
        thread.join(10)
        assert not thread.is_alive()


def test_updates(start: Callable) -> None:
    second, other = FakeRoom("2"), FakeRoom("3")
    with serve([ROOMS, [ROOMS[0]], None]) as config:
        start(config, [second, other])
        assert [second.next(), second.next()] == ["Exam 2", "missing"]
        assert [other.next(), other.next()] == ["missing", "missing"]


def test_reconnects(start: Callable) -> None:
    room = FakeRoom("1")
    with serve([ROOMS, grpc.StatusCode.UNAVAILABLE, ROOMS, None]) as config:
        start(config, [room])
        assert [room.next() for _ in range(3)] == ["Exam 1", "disconnected", "Exam 1"]


def test_reopening_the_stream_is_not_a_problem(start: Callable, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(server_module, "WATCH_TIME", 0.2)
    room = FakeRoom("1")
    with serve([ROOMS, None, ROOMS, None]) as config:
        start(config, [room])
        assert [room.next(), room.next()] == ["Exam 1", "Exam 1"]


def test_wrong_key(start: Callable, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    monkeypatch.setattr(server_module, "RETRY_DELAY_AUTH", 0.02)
    room = FakeRoom("1")
    with serve([ROOMS]) as config:
        start(ServerConfig(config.url, "secret"), [room])
        assert room.next() == "disconnected"
        # Logged after the rooms know about it, so wait for the next one
        assert room.next() == "disconnected"
    assert "UNAUTHENTICATED: wrong key), trying again in 0.02 seconds" in caplog.text
    assert "secret" not in caplog.text


def test_list_rooms(capsys: pytest.CaptureFixture[str]) -> None:
    with serve([ROOMS]) as config:
        main_module.list_rooms(config)
    assert capsys.readouterr().out == "1  Exam 1\n2  Exam 2\n"
