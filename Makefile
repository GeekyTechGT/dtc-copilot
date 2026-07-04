.PHONY: up down deploy seed dashboard test lint format build run ingest-local \
	compose-up compose-down compose-seed compose-logs

IMAGE ?= ghcr.io/ctesconi/dtc-copilot:local
NAMESPACE ?= dtc-copilot
CLUSTER ?= dtc-copilot

## --- Local dev (no cluster) ---

run: ## Run the API locally with uvicorn (auto-reload)
	uv run uvicorn app.main:app --reload --port 8000

ingest-local: ## Ingest the KB into a local Qdrant (docker run -p 6333:6333 qdrant/qdrant)
	uv run python -m app.rag --ingest

test:
	uv run pytest -v

lint:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy app

format:
	uv run ruff check --fix .
	uv run ruff format .

build:
	docker build -t $(IMAGE) .

## --- Containerized stack, no Kubernetes (app + Qdrant + Prometheus + Grafana) ---

COMPOSE_FILE := deploy/docker-compose/docker-compose.yml

compose-up: ## Build + start app, Qdrant, Prometheus and Grafana via docker compose
	docker compose -f $(COMPOSE_FILE) up -d --build
	@echo "App: http://localhost:8000  Prometheus: http://localhost:9090  Grafana: http://localhost:3000 (admin/admin)"

compose-seed: ## Run the KB ingest against the compose Qdrant (idempotent, safe to re-run)
	docker compose -f $(COMPOSE_FILE) run --rm seed

compose-logs: ## Tail the app's logs
	docker compose -f $(COMPOSE_FILE) logs -f dtc-copilot

compose-down: ## Stop and remove the compose stack (add ARGS=-v to also wipe Qdrant's data)
	docker compose -f $(COMPOSE_FILE) down $(ARGS)

## --- Kubernetes (k3d) ---

up: ## Create the local k3d cluster
	k3d cluster create --config deploy/k3d-cluster.yaml
	kubectl get nodes

down: ## Destroy the local k3d cluster
	k3d cluster delete $(CLUSTER)

deploy: ## Install observability stack + qdrant + dtc-copilot
	kubectl create namespace $(NAMESPACE) --dry-run=client -o yaml | kubectl apply -f -
	helm repo add prometheus-community https://prometheus-community.github.io/helm-charts --force-update
	helm repo add qdrant https://qdrant.github.io/qdrant-helm --force-update
	helm repo update
	helm upgrade --install kube-prometheus-stack prometheus-community/kube-prometheus-stack \
		-n $(NAMESPACE) -f deploy/observability/kube-prometheus-stack-values.yaml
	helm upgrade --install qdrant qdrant/qdrant -n $(NAMESPACE) -f deploy/observability/qdrant-values.yaml
	kubectl -n $(NAMESPACE) create configmap dtc-copilot-grafana-dashboard \
		--from-file=deploy/dashboards/llmops-overview.json --dry-run=client -o yaml | kubectl apply -f -
	kubectl -n $(NAMESPACE) label configmap dtc-copilot-grafana-dashboard grafana_dashboard=1 --overwrite
	helm upgrade --install dtc-copilot ./helm/dtc-copilot -n $(NAMESPACE) \
		--set image.repository=$(shell echo $(IMAGE) | cut -d: -f1) \
		--set image.tag=$(shell echo $(IMAGE) | cut -d: -f2)
	@echo "KB ingest runs automatically as a Helm post-install/post-upgrade hook Job."

seed: ## Manually re-trigger the ingest Job against the in-cluster Qdrant (idempotent)
	kubectl -n $(NAMESPACE) create job dtc-copilot-seed-$(shell date +%s) --from=job/dtc-copilot-seed

dashboard: ## Port-forward Grafana to http://localhost:3000 (admin / random password, see README)
	kubectl -n $(NAMESPACE) port-forward svc/kube-prometheus-stack-grafana 3000:80
