# IntentKit contributor guide

- The Go module lives in `server/`. Start with `cmd/intentkit` for wiring, `api` for local and team routes, `engine` for runs, `tool` and `toolsets` for tools, `channels` for adapters and `jobs` and `autonomous` for scheduling.
- Use `models` and Goose migrations under `db/migrations` for persistence. Do not add foreign key constraints. Keep agent and template fields in sync. Preserve rolling upgrades and restrict tool access to the user's selection.
- The Next.js single-user UI has its own guide in `frontend-v4/AGENTS.md`. Keep shared APIs compatible with both modes. The Team UI is separate.
- Use English for code comments and search queries. Add or update regression tests. Run gofmt, go vet and relevant tests before committing.
- Do not use Apps integrations for this repository. Do not commit without explicit authorization.
- Do not create project documents, plans, READMEs or changelog drafts unless explicitly requested. Keep planning in chat.
- See `agent_docs/test.md`, `agent_docs/tool_development.md` and `agent_docs/ops_guide.md`.

## Shared Agent Practices
- Keep changes clean, modular, and professional. Prefer small, cohesive modules, clear naming, explicit boundaries, and tests over quick patches.
- When code behavior, public APIs, user workflows, operator workflows, or configuration semantics change, check whether `../xian-docs-web` needs corresponding documentation updates. If this repo is `xian-docs-web`, update the relevant published docs in place. Write durable user/developer documentation, not a changelog entry.
- For any non-trivial code change, update the local graph before final verification when `graphify-out/graph.json` exists. Run `graphify update .` from the repo root, or `graphify update . --force` when deletions or refactors intentionally shrink the graph.
- After updating the graph, check cross-repo impact before finishing: query the local `graphify-out/graph.json`, inspect paths with `graphify path` or `graphify explain`, and note any affected sibling repos.
- If graphify or dependency analysis shows affected sibling repos, update those repos in the same change when the impact is real and the fix is in scope.
- Treat `graphify-out/` as a generated local artifact. Do not commit it.
