"""Loads the environment variables"""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum
from typing import Self
from urllib.parse import urlsplit


class ConfigError(Exception):
    """An environment variable is missing or isn't allowed"""


class Verb(Enum):
    """What a webhook does"""

    START = "START"
    PAUSE = "PAUSE"
    STOP = "STOP"


@dataclass(frozen=True)
class Pins:
    """What a room is connected to, as BCM GPIO numbers"""

    record: int
    end: int
    red: int
    green: int


# How the panel is wired. scribe_test.py uses the same pins.
PINS = {
    "ROOM1": Pins(record=17, end=23, red=27, green=22),
    "ROOM2": Pins(record=5, end=12, red=6, green=13),
}


def _required(env: Mapping[str, str], name: str) -> str:
    value = env.get(name, "").strip()
    if not value:
        raise ConfigError(f"{name} is not set")
    return value


def _url(env: Mapping[str, str], name: str) -> str:
    value = _required(env, name)
    try:
        url = urlsplit(value)
        allowed = url.scheme in ("http", "https") and url.hostname and url.port != 0
    except ValueError:
        allowed = False
    if not allowed:
        # Doesn't have the value, because the URL of a webhook is secret
        raise ConfigError(f"{name} has to be a URL that starts with http:// or https://")
    return value


@dataclass(frozen=True)
class ServerConfig:
    # Where the gRPC requests of the transcription server are. https uses TLS.
    url: str

    # Not in the log
    api_key: str = field(repr=False)

    @property
    def tls(self) -> bool:
        return urlsplit(self.url).scheme == "https"

    @property
    def target(self) -> str:
        """What to connect to, the way grpc wants it"""
        url = urlsplit(self.url)
        host = f"[{url.hostname}]" if ":" in url.hostname else url.hostname
        return f"{host}:{url.port or (443 if self.tls else 80)}"

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> Self:
        return cls(url=_url(env, "SCRIBE_SERVER_URL"), api_key=_required(env, "SCRIBE_API_KEY"))


@dataclass(frozen=True)
class RoomConfig:
    # Only for the log
    name: str

    uuid: str
    pins: Pins

    # The URL of each one. Not in the log, because everyone who knows them can use them.
    webhooks: Mapping[Verb, str] = field(repr=False)


@dataclass(frozen=True)
class Config:
    server: ServerConfig
    rooms: tuple[RoomConfig, ...]

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> Self:
        server = ServerConfig.from_env(env)
        rooms = []
        for name, pins in PINS.items():
            # A room without a UUID is off
            if uuid := env.get(f"SCRIBE_{name}_UUID", "").strip():
                webhooks = {verb: _url(env, f"SCRIBE_{name}_{verb.value}_WEBHOOK") for verb in Verb}
                rooms.append(RoomConfig(name.lower(), uuid.lower(), pins, webhooks))
        if not rooms:
            raise ConfigError("SCRIBE_ROOM1_UUID is not set. Find it with --list-rooms.")
        return cls(server=server, rooms=tuple(rooms))
