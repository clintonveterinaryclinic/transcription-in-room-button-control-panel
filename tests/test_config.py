import pytest

from transcription_in_room_button_control_panel.config import PINS, Config, ConfigError, ServerConfig, Verb

SERVER = {"SCRIBE_SERVER_URL": "http://10.0.0.5:50051", "SCRIBE_API_KEY": "secret-key"}
ROOM1 = {
    "SCRIBE_ROOM1_UUID": "ABC-1",
    "SCRIBE_ROOM1_START_WEBHOOK": "https://a.example/webhook/secret-start",
    "SCRIBE_ROOM1_PAUSE_WEBHOOK": "https://a.example/webhook/secret-pause",
    "SCRIBE_ROOM1_STOP_WEBHOOK": "https://a.example/webhook/secret-stop",
}
ROOM2 = {name.replace("ROOM1", "ROOM2"): value for name, value in ROOM1.items()}


def test_rooms() -> None:
    (room,) = Config.from_env(SERVER | ROOM1).rooms
    assert room.name == "room1"
    # The server has them in lowercase
    assert room.uuid == "abc-1"
    assert room.pins == PINS["ROOM1"]
    assert room.webhooks[Verb.PAUSE] == ROOM1["SCRIBE_ROOM1_PAUSE_WEBHOOK"]

    assert [room.name for room in Config.from_env(SERVER | ROOM1 | ROOM2).rooms] == ["room1", "room2"]
    # Set but empty is the same as not set
    assert [room.name for room in Config.from_env(SERVER | ROOM2 | {"SCRIBE_ROOM1_UUID": ""}).rooms] == ["room2"]


@pytest.mark.parametrize(
    ("url", "target", "tls"),
    [
        ("http://10.0.0.5:50051", "10.0.0.5:50051", False),
        ("http://scribe.local", "scribe.local:80", False),
        ("https://scribe.local", "scribe.local:443", True),
        ("https://[::1]:8443/", "[::1]:8443", True),
    ],
)
def test_target(url: str, target: str, tls: bool) -> None:
    config = ServerConfig.from_env(SERVER | {"SCRIBE_SERVER_URL": url})
    assert (config.target, config.tls) == (target, tls)


@pytest.mark.parametrize("name", [*SERVER, *ROOM1])
def test_missing(name: str) -> None:
    with pytest.raises(ConfigError, match=name):
        Config.from_env(SERVER | ROOM1 | {name: " "})


@pytest.mark.parametrize("name", ["SCRIBE_SERVER_URL", "SCRIBE_ROOM1_STOP_WEBHOOK"])
@pytest.mark.parametrize("url", ["secret", "secret:50051", "ftp://secret", "http://", "http://secret:port", "http://[secret"])
def test_bad_url(name: str, url: str) -> None:
    with pytest.raises(ConfigError, match=name) as error:
        Config.from_env(SERVER | ROOM1 | {name: url})
    assert "secret" not in str(error.value)


def test_secrets_are_not_logged() -> None:
    config = Config.from_env(SERVER | ROOM1)
    assert "abc-1" in str(config)
    assert "secret" not in str(config)
