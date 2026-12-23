# FreeAgent development agreement

FreeAgent is our downstream distribution of Microsoft's FreeHand. These are the conventions for **FreeAgent**.
`git show reference:AGENTS.md` and `CONTRIBUTING.md` describe upstream expectations. Consult them for compatibility
and contributions to Microsoft; their product restrictions are not design rules for this fork.

## Decisions and boundaries

- The owner decides when and what to integrate. **Do not merge into or otherwise advance `main` without an
  explicit request.** A successful test, a finished feature or an upstream update is not approval to integrate.
- A local commit is not permission to publish. Ask before pushes, tags, releases, pull requests, destructive
  operations or rewriting shared history. Preserve unrelated work; commit only your own intended changes.
- Use the smallest maintainable solution at the appropriate layer. Prefer an existing extension point when it fits;
  change native code when that is simpler. Planning, task tools, subagents, messaging, approval flows and context
  management are legitimate FreeAgent features. Evaluate each on its merits, not on upstream acceptance.
- Keep existing behavior by default where practical. Scope changes to model-visible prompts, tools, context or
  automation deliberately. Do not silently add them to an unrelated task. Document new controls and side effects.
- Never log credentials, tokens or personal session data. Use isolated test profiles, fake providers and offline
  fixtures. Never call a real model API from a test.

## Working on a change

1. Confirm the worktree, branch, status and remotes. `upstream` is Microsoft/FreeHand; `origin` is MilkeJ/FreeAgent.
2. `reference` contains only upstream commits; update it by reviewed fast-forward from `upstream/main` only.
   `project/conventions` carries only the shared FreeAgent instructions and development guide over that baseline.
3. Use a separate worktree for each `feature/<name>`. Start from the reviewed reference plus the conventions commit,
   never the combined `main`. Do not merge `main` back into features. Document real feature dependencies explicitly.
4. `feature/utility` collects small, general fixes and reusable primitives. Keep each patch independently testable.
   Share only the patch a consumer needs, not the whole utility branch. Keep feature-specific behavior with its owner.
5. Keep implementation, tests, configuration and documentation together in small, focused commits. Test behavior
   changes, including the old/default path. Keep integration-only adaptations separate. Commit after verification.

See [the development guide](docs/freeagent-development.md) for worktrees, utility patches, updates and integration.

## Local checks

```bash
uv sync --locked --extra dev                              # set up this worktree
uv run --no-sync pyflakes src tests .github/scripts       # lint; must print nothing
uv run --no-sync pytest -q tests/test_runtime.py -k versions_match  # example of a targeted check
uv run --no-sync pytest -q tests/test_web_e2e.py --require-browser  # real browser
# Broad local core check (3 parallel shards, ~1.5-2 min); avoid single-threaded `pytest -q` (~15 min with Chrome):
uv run --no-sync python .github/scripts/ci.py parallel --shards 3 -- uv run --no-sync pytest -q --suite=core
```

Run lint and affected tests as you iterate. Exercise the combined behavior before integration. Do not assume
GitHub CI will run on this fork. Record the checks you ran and anything you could not verify.

When changing `src/freehand/runtime/`, verify stdlib-only Python 3.9 imports:

```bash
uv run --no-project --python 3.9 python -I -c \
  "import sys; sys.path.insert(0, 'src/freehand/runtime'); import agent, providers, auth, shellenv, wsclient, calltrace"
```

When changing `desktop/`, run `python3 ../.github/scripts/npm_audit.py`, `npm run test:build-deps`, and
`npm run test:updates` inside `desktop/`.

## Layout

- `src/freehand/runtime/`: the agent loop and providers. Standard library only, and it must import on Python 3.9,
  because it is copied into benchmark containers. Do not add a dependency or 3.10+ syntax here
  (`from __future__ import annotations` is what makes the type hints work).
- `src/freehand/`: the command line and the interactive interface (prompt_toolkit, rich), Python 3.10+.
- `src/freehand/control.py`, `server.py`, `web/`: the browser interface (`freehand web`). Standard library and plain
  JavaScript, no build step and no dependency. `desktop/` is an Electron shell around it and holds no agent code.
- `src/freehand/mcp.py`: the MCP client behind `freehand mcp`. Servers are reached from bash; they are never turned
  into tools of the model.
- `src/freehand/prompt.md`: the system prompt.
- `tests/`: offline tests. `fakes.py` and `fake_providers.py` script the model APIs; `repl_driver.py` drives the
  interactive interface in a pseudo-terminal.

## Compatibility and releases

- Lines are at most 120 characters. Comments explain why. Do not commit temporary debugging or reproduction files.
- The product name is FreeAgent. Keep the existing `freehand` package, executable and data paths unless a migration
  is explicitly in scope. Keep upstream license and attribution notices intact.
- Do not change `CHANGELOG.md` or versions as part of ordinary features. For a release, keep `__version__` in
  `src/freehand/__init__.py`, `VERSION` in `src/freehand/runtime/agent.py`, `desktop/package.json` and
  `desktop/package-lock.json` in sync.
