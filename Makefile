# Run "make help" to see what it can do

# The virtual environment, if there is one
PYTHON ?= $(if $(wildcard .venv/bin/python),.venv/bin/python,python3)

# For run. Only a Raspberry Pi has the pins, so they are simulated on other computers.
RUN_ENV :=
ifeq ($(wildcard /proc/device-tree/model),)
RUN_ENV := GPIOZERO_PIN_FACTORY=mock GPIOZERO_MOCK_PIN_CLASS=mockpwmpin
endif
RUN := set -a; . ./.env; set +a; $(RUN_ENV) PYTHONPATH=src $(PYTHON) -m transcription_in_room_button_control_panel

NAME := transcription-in-room-button-control-panel
# The service looks for its settings here
ENV_FILE := $(DESTDIR)/etc/transcription/$(NAME).env

.PHONY: build install uninstall proto copy-protos run list-rooms test help

build: | local-dev/proto ## Build dist/transcription-in-room-button-control-panel, for this kind of computer. Only needs Docker.
	docker build --target binary --output dist .
	@echo "Built dist/transcription-in-room-button-control-panel"

install: | dist/transcription-in-room-button-control-panel ## Install or update the service, after make build. Needs sudo.
	install -D -m 755 dist/$(NAME) $(DESTDIR)/usr/local/bin/$(NAME)
	install -D -m 644 deploy/$(NAME).service $(DESTDIR)/etc/systemd/system/$(NAME).service
	install -d -m 755 $(dir $(ENV_FILE))
# Only root can read it, because it has secrets
	[ -e $(ENV_FILE) ] || install -m 600 deploy/$(NAME).env $(ENV_FILE)
# With DESTDIR, the files only go in that directory and the service isn't touched
ifndef DESTDIR
	systemctl daemon-reload
	systemctl enable $(NAME)
	systemctl try-restart $(NAME)
	@systemctl is-active --quiet $(NAME) || echo "Check $(ENV_FILE), then run: sudo systemctl start $(NAME)"
endif

uninstall: ## Remove the service, but keep the settings. Needs sudo.
ifndef DESTDIR
	-systemctl disable --now $(NAME)
endif
	rm -f $(DESTDIR)/usr/local/bin/$(NAME) $(DESTDIR)/etc/systemd/system/$(NAME).service
ifndef DESTDIR
	systemctl daemon-reload
endif
	@echo "Kept $(ENV_FILE)"

proto: | local-dev/proto ## Generate the Python code for the protos
	$(PYTHON) tool/apply_proto.py

copy-protos: | local-dev/proto ## Copy the protos for the build on GitHub, after updating local-dev
	$(PYTHON) tool/copy_protos.py

run: | .env ## Start the control panel with the settings in .env
	@$(RUN)

list-rooms: | .env ## Show the UUID of every room, for the settings
	@$(RUN) --list-rooms

test: ## Run the tests
	$(PYTHON) -m pytest

help: ## Show this list
	@awk -F ':.*## ' '/^[a-z-]+:.*## / { printf "  make %-15s %s\n", $$1, $$2 }' $(MAKEFILE_LIST)

local-dev/proto:
	@echo "There are no protos. Run: git submodule update --init" >&2; exit 1

dist/transcription-in-room-button-control-panel:
	@echo "It isn't built yet. Run: make build" >&2; exit 1

.env:
	@echo "There are no settings. Run: install -m 600 deploy/$(NAME).env .env" >&2; exit 1
