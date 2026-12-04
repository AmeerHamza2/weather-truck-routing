.PHONY: setup api web offline test build docker

setup:            ## install backend + frontend deps
	python3 -m venv .venv && .venv/bin/pip install -r backend/requirements-dev.txt
	cd frontend && npm ci

api:              ## Django API on :8000 (real providers)
	cd backend && DJANGO_DEBUG=true ../.venv/bin/python manage.py runserver 8000

offline:          ## Django API on :8000 with synthetic routing/weather (no internet)
	cd backend && ../.venv/bin/python -m tests.offline_server 8000

web:              ## Vite dev server on :5173 (proxies /api to :8000)
	cd frontend && npm run dev

test:
	cd backend && ../.venv/bin/pytest

build:            ## build React into frontend/dist (served by Django at /)
	cd frontend && npm run build

docker:
	docker build -t weather-route . && docker run --rm -p 8000:8000 weather-route
