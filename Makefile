# Smart Home Demo — orchestration shortcuts.
#
# Containers (mosquitto + HA) live in docker-compose; the MCP server,
# simulator, and GUI run natively. The targets below assume you've
# created a python venv at .venv/ and installed tools/smart_home_mcp.

VENV := .venv
PY := $(VENV)/bin/python

.PHONY: help up down restart logs ps wait-ha bootstrap seed-light \
        venv install run-mcp run-sim wipe-sim normalize-entities \
        test-light test-mcp clean-ha

help:
	@echo "Smart Home Demo targets:"
	@echo "  make up                 Start mosquitto + HA"
	@echo "  make down               Stop containers (keeps volumes)"
	@echo "  make wait-ha            Block until HA's HTTP API is responsive"
	@echo "  make bootstrap          Onboard HA + create long-lived token (writes .env)"
	@echo "  make seed-light         Publish one MQTT discovery msg (debug aid)"
	@echo "  make venv               Create .venv and install MCP server + simulator"
	@echo "  make run-mcp            Run the smart-home MCP server (foreground)"
	@echo "  make run-sim            Run the device simulator + GUI (foreground)"
	@echo "                          GUI at http://localhost:8766"
	@echo "  make wipe-sim           Clear retained sim_* MQTT discovery messages"
	@echo "  make normalize-entities Force HA entity_ids to contract slugs (defensive)"
	@echo "  make test-mcp           Smoke-test discovery tools end-to-end"
	@echo "  make test-light         Acceptance test for milestone 4 (control round-trip)"
	@echo "  make logs               Tail container logs"
	@echo "  make clean-ha           WIPE HA config (use when onboarding state is bad)"

up:
	docker compose up -d

down:
	docker compose down

restart:
	docker compose restart

logs:
	docker compose logs -f --tail=200

ps:
	docker compose ps

# Block up to 180s waiting for HA's API to come online. First boot is
# slow because HA generates secrets, sets up SQLite, etc.
wait-ha:
	@echo "Waiting for HA on http://localhost:8123 ..."
	@for i in $$(seq 1 60); do \
	  code=$$(curl -s -o /dev/null -w '%{http_code}' http://localhost:8123/manifest.json); \
	  if [ "$$code" = "200" ]; then \
	    echo "HA up after $${i}*3s (HTTP $$code)"; exit 0; \
	  fi; \
	  sleep 3; \
	done; \
	echo "HA didn't come up in 180s — check 'make logs'"; exit 1

bootstrap: wait-ha
	$(PY) scripts/bootstrap_ha.py

# Publish a single retained MQTT discovery message via the broker
# container (mosquitto image bundles mosquitto_pub).
seed-light:
	docker compose exec -T mosquitto mosquitto_pub \
	  -h localhost -p 1883 -r \
	  -t 'homeassistant/light/test_kitchen/config' \
	  -m '{"name":"Test Kitchen Light","unique_id":"test_kitchen_main","schema":"json","command_topic":"homeassistant/light/test_kitchen/set","state_topic":"homeassistant/light/test_kitchen/state","brightness":true,"supported_color_modes":["brightness"]}'
	docker compose exec -T mosquitto mosquitto_pub \
	  -h localhost -p 1883 -r \
	  -t 'homeassistant/light/test_kitchen/state' \
	  -m '{"state":"OFF"}'
	@echo "Seeded light.test_kitchen — give HA ~2s to register, then check the entity registry."

venv:
	test -d $(VENV) || python3 -m venv $(VENV)
	$(VENV)/bin/pip install --upgrade pip
	$(VENV)/bin/pip install -e tools/smart_home_mcp -e simulator

install: venv

run-mcp:
	set -a && . ./.env && set +a && $(PY) -m smart_home_mcp.server

run-sim:
	$(PY) -m smart_home_simulator.main

wipe-sim:
	@docker compose exec -T mosquitto mosquitto_sub -h localhost -p 1883 -t '#' -W 3 -F "%t" 2>/dev/null \
	  | grep -E '/sim_' | sort -u > /tmp/sim_topics.txt || true
	@COUNT=$$(wc -l < /tmp/sim_topics.txt); echo "wiping $$COUNT retained sim_ topics..."; \
	while read -r t; do [ -n "$$t" ] && \
	  docker compose exec -T mosquitto mosquitto_pub -h localhost -p 1883 -r -t "$$t" -m '' 2>/dev/null; \
	done < /tmp/sim_topics.txt
	@echo "done"

normalize-entities:
	set -a && . ./.env && set +a && $(PY) scripts/normalize_entity_ids.py

test-mcp:
	$(PY) scripts/smoketest_mcp.py

test-light:
	$(PY) scripts/test_light_control.py

clean-ha:
	docker compose down
	rm -rf ha-config/.storage ha-config/.cloud ha-config/home-assistant.log* \
	       ha-config/home-assistant_v2.db* ha-config/secrets.yaml \
	       ha-config/automations.yaml ha-config/scripts.yaml \
	       ha-config/scenes.yaml ha-config/.HA_VERSION ha-config/blueprints \
	       ha-config/tts ha-config/deps ha-config/custom_components 2>/dev/null || true
	@echo "HA config wiped (kept configuration.yaml). Run 'make up && make bootstrap' to redo."
