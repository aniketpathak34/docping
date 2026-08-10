.PHONY: up down logs ps restart build test shell psql redis fmt clean

up:        ## build + start everything
	docker compose up -d --build
	@echo "waiting for api..." && sleep 3
	@curl -sf http://localhost:8080/healthz && echo "" || echo "not up yet — make logs"

down:      ; docker compose down
clean:     ; docker compose down -v
logs:      ; docker compose logs -f api
ps:        ; docker compose ps
restart:   ; docker compose restart api
build:     ; docker compose build
test:      ; docker compose exec api python -m pytest -q
shell:     ; docker compose exec api bash
psql:      ; docker compose exec postgres psql -U zbridge -d zbridge
redis:     ; docker compose exec redis redis-cli
seed:      ; docker compose exec api python -m app.cli seed
