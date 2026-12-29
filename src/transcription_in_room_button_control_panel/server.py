"""Reads the rooms from the transcription server"""

import logging
import threading
from collections.abc import Iterator, Sequence
from typing import Protocol

import grpc

from cvc.transcription.room.v1 import room_pb2, room_pb2_grpc, types_pb2
from transcription_in_room_button_control_panel.config import ServerConfig

logger = logging.getLogger(__name__)

# The stream is opened again this often, to notice a dead connection. In seconds, like the
# other ones.
WATCH_TIME = 30
RETRY_DELAY = 2
# When the API key isn't allowed to do it
RETRY_DELAY_AUTH = 30


class Watcher(Protocol):
    """Gets told how its room is doing. Room is one."""

    uuid: str

    def update(self, info: types_pb2.Room | None) -> None:
        """Called for every change, with None if the server doesn't have the room"""

    def disconnected(self) -> None: ...


def watch(config: ServerConfig, timeout: float) -> Iterator[Sequence[types_pb2.Room]]:
    """Yields every room right away, and all of them again each time one changes"""
    if config.tls:
        channel = grpc.secure_channel(config.target, grpc.ssl_channel_credentials())
    else:
        channel = grpc.insecure_channel(config.target)
    with channel:
        service = room_pb2_grpc.RoomServiceStub(channel)
        metadata = (("x-api-key", config.api_key),)
        for response in service.WatchRooms(room_pb2.WatchRoomsRequest(), metadata=metadata, timeout=timeout):
            yield response.rooms


def watch_forever(config: ServerConfig, rooms: Sequence[Watcher], stopping: threading.Event) -> None:
    """Keeps the rooms up to date. Whatever happens, it tries again."""
    connected = False
    while not stopping.is_set():
        got_any = False
        delay = RETRY_DELAY
        try:
            for infos in watch(config, WATCH_TIME):
                got_any = True
                if not connected:
                    connected = True
                    logger.info("Connected to %s (%s)", config.target, "TLS" if config.tls else "no TLS")
                by_uuid = {info.uuid: info for info in infos}
                for room in rooms:
                    room.update(by_uuid.get(room.uuid))
            reason = "the server ended the stream"
        except grpc.RpcError as error:
            if error.code() == grpc.StatusCode.DEADLINE_EXCEEDED and got_any:
                # WATCH_TIME is over, nothing is wrong
                continue
            reason = f"{error.code().name}: {error.details()}"
            if error.code() in (grpc.StatusCode.UNAUTHENTICATED, grpc.StatusCode.PERMISSION_DENIED):
                delay = RETRY_DELAY_AUTH
        except Exception as error:
            reason = repr(error)
        connected = False
        for room in rooms:
            room.disconnected()
        logger.warning("Not connected to %s (%s), trying again in %s seconds", config.target, reason, delay)
        stopping.wait(delay)
