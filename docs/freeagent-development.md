# Developing FreeAgent

The working repository is `~/Projects/FreeAgent`, not the earlier Additions submodule. One repository provides
several independent checkouts. `upstream` is `microsoft/FreeHand`; `origin` is `MilkeJ/FreeAgent`. The default GitHub
branch is `main`. The installed `freehand` executable is separate from these checkouts.

## Where to work

| Branch | Purpose |
| --- | --- |
| `reference` | A chosen, unmodified upstream checkpoint. No local commits. |
| `project/conventions` | That checkpoint plus FreeAgent's `AGENTS.md` and this guide. No application changes. |
| `feature/utility` | Small, reusable changes and fixes that are not specific to a product feature. |
| `feature/inter-communications` | Inner-session communications. No implicit dependency on a status display. |
| `main` | The owner-approved combination of upstream, conventions and selected changes. No direct development. |

The primary checkout holds `project/conventions` during setup. Use `git worktree list` to locate a branch;
run commands from the corresponding directory. Do not infer the selected branch from a directory name.

```text
~/Projects/FreeAgent/
    AGENTS.md
    docs/freeagent-development.md
    .worktrees/
        utility/                 feature/utility
        inter-communications/    feature/inter-communications
```

`.worktrees/` is excluded locally using `/.worktrees/` in the common Git `info/exclude`, not a change to upstream.
On another clone, add that exclusion before creating linked worktrees. Do not copy, stage or manually delete them.
Each has its own files, index, HEAD and local environment. Branch history is shared. Open a trusted FreeHand session
in the intended worktree for its project instructions, file completion and undo. Run `uv sync --locked --extra dev`
there when needed, then `uv run --no-sync freehand --version` to check that checkout instead of the installed tool.

### Starting an independent feature

Confirm `project/conventions` contains the chosen `reference` and only the two policy files differ. From the primary
checkout, for a **new** feature (replace `example`):

```bash
git merge-base --is-ancestor reference project/conventions
git diff --name-only reference project/conventions
git worktree add --no-track -b feature/example .worktrees/example project/conventions
```

The shared policy commit keeps the fork's rules active in each checkout. It is not a runtime dependency.
Review a feature with `git diff project/conventions...feature/example`. For an upstream contribution, use a clean
branch from `reference` and select only the relevant implementation and test commits, excluding our policy files.
Do not publish without approval.

## What belongs in utility?

A change belongs in utility if it makes sense without naming the feature that prompted it. Keep each fix or
primitive in its own commit, with a standalone test and any needed documentation. A small feature-specific fix
still belongs on that feature's branch.

- **Shared primitive:** For `pre_turn`, utility owns the firing point, payload and failure behavior. The hook must
  work without messaging. Choosing what messages to read or deliver belongs to `feature/inter-communications`.
  See [Hooks](config.md#commands-trust-and-hooks) for the events available in the current checkout.
- **Selective reuse:** When another branch will need a patch, make it on a short `utility/<topic>` branch from
  `project/conventions`. Bring that same commit into `feature/utility` and the consumer. This shares history without
  importing unrelated fixes. For an already isolated commit on the collection branch, `git cherry-pick -x <sha>`
  is an alternative; record the source and check for duplicate changes during integration.
- **Independent features:** A status line and communications should work separately. Use an optional event or a
  separate adapter for their combined behavior. Test with either feature absent and with both present.
- **True feature dependency:** If B cannot work without A, branch B from the required A checkpoint. Record the
  prerequisite and integration order in B's documentation. Do not describe the whole utility collection as a dependency.

## Synchronizing and integrating

1. At the start of a feature and periodically during long work, fetch `upstream` and inspect
   `git log --oneline reference..upstream/main` and `git diff --stat reference upstream/main`. Check for equivalent
   upstream features. Record the previous and selected commit IDs. Fetching is not adoption.
2. With a clean checkout, fast-forward `reference` to the reviewed upstream commit only. Stop if histories diverge.
   Merging a remote into `reference` must never create a merge commit. Updating `origin/reference` is a separate push.
3. Bring the new `reference` into `project/conventions`. Reconcile useful upstream engineering guidance while
   retaining FreeAgent product decisions. Verify the two-file difference again. Merge the updated conventions base
   into each active branch in its own worktree, prerequisites first. Resolve and test each branch independently.
4. When features interact, rehearse the proposed combination on a disposable integration branch from `main`.
   Reuse a common utility change only once. Report the exact branches, revisions, checks and conflicts to the owner.
5. **Stop before advancing `main`.** Only on explicit direction, integrate the selected changes in dependency order,
   verify the result, and report the new tip. Permission to merge does not authorize a push. No scheduled job updates
   branches or publishes changes.
