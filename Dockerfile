# Only for make build. The control panel isn't used in a container, because it needs the pins.

# PyPI doesn't have lgpio for this version of Python, so compile it. PYPI=1 puts its C library in
# it too.
FROM    python:3.13-slim-trixie AS lgpio
RUN     apt-get update && \
        apt-get install -y --no-install-recommends gcc libc6-dev swig
RUN     PYPI=1 pip wheel --no-cache-dir --no-deps --no-binary=lgpio --wheel-dir /wheels lgpio==0.2.2.0

# The same as Raspberry Pi OS trixie. The file needs this version or newer.
FROM    python:3.13-slim-trixie AS build
WORKDIR /build
RUN     apt-get update && \
        apt-get install -y --no-install-recommends binutils
# First, so changing the code doesn't download them again
COPY    pyproject.toml .
RUN     mkdir src && \
        pip install --no-cache-dir --root-user-action=ignore --only-binary=:all: ".[build]" && \
        pip uninstall -y --root-user-action=ignore transcription-in-room-button-control-panel
COPY    --from=lgpio /wheels /wheels
RUN     pip install --no-cache-dir --root-user-action=ignore /wheels/*.whl
COPY    . .
RUN     python tool/build.py && \
        python tool/check_build.py

# Only the file
FROM    scratch AS binary
COPY    --from=build /build/dist/transcription-in-room-button-control-panel /
