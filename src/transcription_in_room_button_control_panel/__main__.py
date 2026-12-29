import argparse
import logging
import signal
import sys
import threading

import grpc

# Not relative, because the binary runs this file as a script
from transcription_in_room_button_control_panel import log
from transcription_in_room_button_control_panel.config import Config, ConfigError, ServerConfig
from transcription_in_room_button_control_panel.room import Room
from transcription_in_room_button_control_panel.server import watch, watch_forever

logger = logging.getLogger(__name__)

# How often the lights are updated, in seconds
TICK = 0.1


def list_rooms(config: ServerConfig) -> None:
    """Prints the UUID and name of every room"""
    # Only the first answer, it has all of them
    for room in next(watch(config, timeout=10), ()):
        print(f"{room.uuid}  {room.name}")


def run(config: Config) -> None:
    """Runs the panel until the process is told to stop"""
    try:
        rooms = [Room(room) for room in config.rooms]
    except Exception as error:
        # This isn't a Raspberry Pi, or something else uses the pins. Every library for them
        # has its own errors.
        logger.error("Unable to use the pins: %s", error)
        sys.exit(1)

    stopping = threading.Event()
    for number in (signal.SIGINT, signal.SIGTERM):
        signal.signal(number, lambda *_: stopping.set())
    threading.Thread(target=watch_forever, args=(config.server, rooms, stopping), daemon=True).start()

    while not stopping.wait(TICK):
        for room in rooms:
            room.tick()

    # Recordings go on, they belong to the server
    logger.info("Stopping")
    for room in rooms:
        room.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="The buttons and lights in the exam rooms")
    parser.add_argument("--list-rooms", action="store_true", help="print the UUID and name of every room, and stop")
    arguments = parser.parse_args()

    log.setup()
    try:
        config = ServerConfig.from_env() if arguments.list_rooms else Config.from_env()
    except ConfigError as error:
        logger.error("Unable to load the config from the environment: %s", error)
        sys.exit(1)

    if arguments.list_rooms:
        try:
            list_rooms(config)
        except grpc.RpcError as error:
            logger.error("Unable to list the rooms of %s: %s: %s", config.target, error.code().name, error.details())
            sys.exit(1)
        return

    logger.info("Config: %s", config)
    run(config)


if __name__ == "__main__":
    main()
