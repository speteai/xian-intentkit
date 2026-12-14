.PHONY: lint format test build mcp

mcp:
	uv run scripts/sync_mcp_schemas.py

format:
	uv run ruff format
	cd server && go fmt ./...

lint:
	sh lint.sh ci
	cd server && test -z "$$(gofmt -l .)" && go vet ./...
	cd frontend-v4 && npm run lint && npm run typecheck

test:
	cd server && go test -race ./...
	cd frontend-v4 && npm test

build:
	cd server && CGO_ENABLED=0 go build -trimpath ./cmd/intentkit
	cd frontend-v4 && npm run build
