SHELL := /bin/bash
COMPOSE := docker compose

.PHONY: help up down logs build reset test e2e demo provision ha-restore

help:
	@echo "Targets:"
	@echo "  up         start the stack"
	@echo "  down       stop the stack"
	@echo "  logs       follow logs"
	@echo "  build      rebuild images"
	@echo "  reset      stop and remove generated state (keeps tracked files)"
	@echo "  test       run simulator tests"
	@echo "  e2e        run end-to-end tests against a running stack"
	@echo "  demo       load demo-basic (HeatpumpsN scene) and print URLs"
	@echo "  provision  provision HA owner/token/bridge"
	@echo "  ha-restore restore an HA profile (SNAPSHOT=...)"

up:
	$(COMPOSE) up -d --build

down:
	$(COMPOSE) down

logs:
	$(COMPOSE) logs -f --tail=200

build:
	$(COMPOSE) build

reset:
	./scripts/reset.sh

test:
	cd simulator && python -m pytest -q

e2e:
	./scripts/e2e.sh

demo:
	./scripts/demo.sh

provision:
	./scripts/provision.sh

ha-restore:
	@test -n "$(SNAPSHOT)" || (echo "usage: make ha-restore SNAPSHOT=<id>" && exit 1)
	./scripts/ha_restore.sh "$(SNAPSHOT)"
