# Transcription In-Room Button Control Panel
The buttons and the light in an exam room, for recording without the app. Runs on a Raspberry Pi with the 64-bit OS, for one or two rooms. Written in Python.

The buttons call the [webhooks](https://github.com/clintonveterinaryclinic/transcription-server#webhooks) of the transcription server. The light shows what the server says about the room, so it's also right when someone uses the app. No audio is recorded here.

## Getting started
```
git clone --recurse-submodules https://github.com/clintonveterinaryclinic/transcription-in-room-button-control-panel.git
```
Make the settings, and fill them in. They are explained in [Configuration](#configuration).
```
install -m 600 deploy/transcription-in-room-button-control-panel.env .env
```
Open it in its dev container, then press F5. The pins are simulated there, so nobody can press a button, but the log shows what happens in the room.

Shared protos, env files, Bruno requests and the compose stack are in the `local-dev` submodule. See its README for ports and how to change them.

### Without the dev container
It needs Python 3.13 or newer, which Raspberry Pi OS trixie has:
```
python3 -m venv --system-site-packages .venv
. .venv/bin/activate
pip install -e '.[dev]'
make proto
make run
```
On Debian and Ubuntu, `python3 -m venv` needs `sudo apt install python3-venv`. On a Raspberry Pi, using the pins needs `sudo apt install python3-lgpio`, and `--system-site-packages` so it can be found. On other computers, `make run` simulates the pins.

Stop the service first if it's installed, because only one program can use the pins.

## Protobuf
The Python code for the protos is generated into `src/cvc`. Generate it after cloning, and again whenever a `.proto` file changes, by running `apply` in a dev container terminal or `make proto` anywhere else. Pressing F5 does it too. You don't need `protoc`, it comes with `grpcio-tools`.

## Project layout
| Path | Purpose |
| --- | --- |
| `src/transcription_in_room_button_control_panel/__main__.py` | Starts the control panel |
| `src/transcription_in_room_button_control_panel/config.py` | Loads the environment variables, and has the numbers of the pins |
| `src/transcription_in_room_button_control_panel/room.py` | The buttons and the light of a room |
| `src/transcription_in_room_button_control_panel/server.py` | Reads the rooms from the transcription server |
| `src/transcription_in_room_button_control_panel/log.py` | Logging |
| `src/cvc` | Generated from the protos. Not committed, don't edit it. |

## Libraries
Every library has to install on `x86_64` and `aarch64` (64-bit Raspberry Pi OS) without compiling anything. Before adding one, look under "Download files" on PyPI. It needs either a wheel for both, or one that ends with `none-any`. Check the libraries that it needs too.

- **Pins:** [gpiozero](https://gpiozero.readthedocs.io), which uses [lgpio](https://abyz.me.uk/lg/py_lgpio.html).
- **lgpio:** The exception. PyPI doesn't have a wheel of it for Python 3.13, so it isn't in `pyproject.toml`. Raspberry Pi OS has it as `python3-lgpio`, and `make build` compiles it.

## Configuration
| Variable | Purpose |
| --- | --- |
| `SCRIBE_SERVER_URL` | Where the transcription server listens for gRPC, like `http://10.0.0.5:50051` or `https://transcription.example.com`. `https` uses TLS. Without a port, it's 80 or 443. Required. |
| `SCRIBE_API_KEY` | An [API key](https://github.com/clintonveterinaryclinic/transcription-server#api-keys) of a user with `STAFF` privileges or higher. Required. |
| `SCRIBE_ROOM1_UUID` | The room. Find it with `make list-rooms`, which only needs the two above. |
| `SCRIBE_ROOM1_START_WEBHOOK` | The full URL of a webhook that starts recording in this room |
| `SCRIBE_ROOM1_PAUSE_WEBHOOK` | The same, for pausing |
| `SCRIBE_ROOM1_STOP_WEBHOOK` | The same, for stopping |
| `SCRIBE_ROOM2_...` | The same four for the second room |

A room without a UUID is off, but there has to be at least one. A room with a UUID needs all three webhooks. An admin makes them with `AddWebhook`.

The API key and the URLs of the webhooks are secret, and never in the log. `.env` isn't committed.

## Buttons
| Button | Not recording | Recording | Paused |
| --- | --- | --- | --- |
| Record | Starts | Pauses | Goes on |
| End | Nothing | Stops | Stops |

- **Confirming:** The server has to report the change within 8 seconds, or the press didn't work. Until then, the record button does nothing. The end button always works, and is sent after what was pressed before it.
- **Without a connection:** The record button does nothing, because it could be to start or to pause. The end button is still sent, because stopping is always safe.
- **Turning off the panel:** Recordings go on, they belong to the server.

## Light
| Light | Meaning |
| --- | --- |
| Dim red | Ready |
| Green | Recording |
| Amber | Paused |
| Blinking red | Something is wrong |

It blinks for 3 seconds after a press that didn't work. It keeps blinking while there is no connection to the server, the room doesn't exist, or the server can't transcribe what is being recorded. The log says which one it is.

## Wiring
BCM GPIO numbers, from `PINS` in `src/transcription_in_room_button_control_panel/config.py`:
| Room | Record | End | Red | Green |
| --- | --- | --- | --- | --- |
| 1 | 17 | 23 | 27 | 22 |
| 2 | 5 | 12 | 6 | 13 |

- **Buttons:** Between the pin and ground. The Raspberry Pi pulls the pin up.
- **Light:** A common-anode LED, so a color is on when its pin is low.

`scribe_test.py` uses the same pins, so don't run it at the same time.

## Building
### On GitHub
The **Build** workflow makes the file for x86 and for ARM (64-bit Raspberry Pi OS), after every push to `main` and for every pull request. Changes to only `.md` files don't start it. It also runs the tests, and checks that the finished file starts and connects. To start it by hand, open **Actions** → **Build** → **Run workflow**.

To get a file, open the run and download `transcription-in-room-button-control-panel-aarch64` under **Artifacts**. The zip also has the `deploy` directory and the `Makefile`. GitHub deletes them after 90 days. Then see [Installing it as a service](#installing-it-as-a-service).

The workflow doesn't download `local-dev`. It uses a copy of the few protos that the control panel needs, in `.github/local-dev`. After updating `local-dev`, run `make copy-protos` and commit the changes together. If you forget it, the workflow fails and says so. Everything else still uses `local-dev`.

### On your own computer
```
make build
```
This only needs Docker and `make`. `make help` shows what else there is. It makes one file that has Python and every library in it, so the computer it runs on doesn't need them. It also checks that the file starts and connects, with simulated pins. The result is `dist/transcription-in-room-button-control-panel`. It isn't committed.

It only runs on the same kind of processor as the one it was built on, so build it on a Raspberry Pi for a Raspberry Pi. The operating system has to be the same version or newer. To build without Docker, on Raspberry Pi OS trixie:
```
sudo apt install git python3-venv python3-lgpio libpython3.13 binutils
git clone --recurse-submodules https://github.com/clintonveterinaryclinic/transcription-in-room-button-control-panel.git
cd transcription-in-room-button-control-panel
python3 -m venv --system-site-packages .venv
. .venv/bin/activate
pip install -e '.[build]'
python tool/build.py
python tool/check_build.py
```

## Installing it as a service
If it was built somewhere else, copy the `dist` and `deploy` directories and the `Makefile` to the Raspberry Pi. If the zip from GitHub was used, also run `chmod +x dist/*`. Then run this from the directory that has them:
```
sudo apt install make
sudo make install
```
The settings are in `/etc/transcription/transcription-in-room-button-control-panel.env`, see [Configuration](#configuration). Only root can read them. Fill in the URL and the API key, then find the UUID of the room:
```
sudo sh -c 'set -a; . /etc/transcription/transcription-in-room-button-control-panel.env; transcription-in-room-button-control-panel --list-rooms'
```
Fill in the rest, then start it:
```
sudo systemctl start transcription-in-room-button-control-panel
```
From now on it starts with the computer, and again after 5 seconds if it stops.

| To | Run |
| --- | --- |
| Check that it's running | `systemctl status transcription-in-room-button-control-panel` |
| Read the log | `journalctl -u transcription-in-room-button-control-panel -f` |
| Use changes to the settings | `sudo systemctl restart transcription-in-room-button-control-panel` |
| Update it | `sudo make install` with the new version. It keeps your settings, and restarts the service if it's running. |
| Remove it | `sudo make uninstall`. It keeps the settings, delete them if you don't need them anymore. |

It runs as a temporary user that can only use the pins. If you change what the control panel needs, also change `deploy/transcription-in-room-button-control-panel.service`.

## Tests
```
make test
```
They use simulated pins, and a fake server on your own computer. They never use the settings in `.env`.
