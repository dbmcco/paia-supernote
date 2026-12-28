<!-- workgraph-managed -->
# Workgraph

Use Workgraph for task management in this repo's task spine.

**At the start of each session, run `wg quickstart` in your terminal to orient yourself.**
Default posture is `observe`: inspect via `wg show`, `wg list`, `wg status`, `wg viz`
before acting. Do NOT run `wg service start` as a generic session kickoff or against
a broad backlog — use it only for an explicit repo/task scope with a clear contract,
runner, verification, and repair/follow-up policy. Do not manually claim tasks you
have not been scoped to.

## For All Agents

Use `wg` CLI commands for task management in this repo's Workgraph spine. Do not use
built-in TaskCreate/TaskUpdate/TaskList/TaskGet tools — they are a separate system
that does NOT interact with Workgraph.

Subagents and repo-local execution surfaces are fine when they are the explicit
execution surface. Do NOT fan out broad autonomous dispatch against the Workboard/
paia-work backlog — Workboard operating items are not generic daemon food. For repo
implementation work, prefer a repo-local issue surface and repo-local
Workgraph/Speedrift execution; link artifacts and failed attempts back as evidence,
not as operating truth.

### Orchestrating agent role

The orchestrating agent does:
- **Conversation** with the user
- **Inspection** via `wg show`, `wg viz`, `wg list`, `wg status`, and reading files
- **Task creation** via `wg add` with descriptions, dependencies, and context
- **Monitoring** via `wg agents`, `wg service status`, `wg watch`

It does not write code, implement features, or do research itself unless explicitly
scoped. Dispatch only for explicit repo/task scope with a clear contract, runner,
verification, and repair/follow-up policy.

## Manual Supernote Note Triage And Moves

When the user asks to reorganize `Quick.note`, do the manual workflow the user and
agent used on 2026-06-10. Do not start by building a new app or broad automation.
Use the existing repo helpers only to inspect, render, stage, upload, and verify.

Core user conventions:

- `Quick.note` should keep only the latest scratch/current undecided pages.
- A native star on a page means the user already decided the page is ready to move.
  If a notebook name is handwritten beside the star, use that as the destination.
- Preserve the original handwritten page. Do not put generated summaries into target
  `.note` files.
- Use project/domain destinations for now. Thought zones like `(de)comp.note` are
  valid destinations.
- `Mgmt.note` is for working items, current priorities, status, and stuck/on-my-brain
  pages.
- Native Supernote index links are allowed only after a fixture-based link probe
  validates them. If the probe fails closed, do not create a generated index page.

Triage process:

1. Download the current cloud `Quick.note`, not stale OCR state.
2. Render pages or contact sheets to `/tmp`, using zero-based page numbers.
3. Review visually with the user page by page or in small batches.
4. Record a routing ledger while discussing pages. User corrections override OCR,
   classifier output, and model inference.
5. Stop triage when the user says to leave a page and everything after it. Keep those
   pages in `Quick.note`.
6. Before any write, restate the move map and kept-page list in concrete page numbers.

Move process:

1. Treat the confirmed routing ledger as source of truth.
2. Resolve handwritten destination names to actual cloud filenames, for example
   handwritten `DEV` may be `Dev.note`, and "home note" may be `Home planning.note`.
3. Make timestamped backups of every affected cloud notebook under
   `~/.paia/supernote/backups/`.
4. Dry-run locally first:
   - append each destination batch with `copy_pages_to_end`
   - remove moved pages from `Quick.note` with `remove_pages`
   - verify the moved page IDs were appended to each target
   - verify the remaining `Quick.note` page IDs match the kept-page list
   - write a dry-run report with original/staged counts and hashes
5. Upload target notebooks before uploading the rewritten `Quick.note`.
6. After upload, download every changed notebook and verify page counts plus SHA-256
   against the staged bytes.
7. If a cloud/API error appears after uploads, investigate the exact boundary before
   rollback. A `list/query returned 403` from the organizer usually means a stale
   Supernote Cloud auth session; restart/re-auth the organizer before touching notes.

Do not mutate real notebooks if the dry run cannot prove page ID preservation.
If a target notebook is an older Supernote file signature, be conservative: validate
that existing page content hashes are preserved before any reconstructed upload, and
tell the user exactly which notebooks required a local format upgrade.

PNG and temporary artifact cleanup:

- Rendered page PNGs and contact sheets are temporary review artifacts. Put them in
  `/tmp` with names like `/tmp/quick-page-016.png` or
  `/tmp/quick-pages-018-022-contact.png`.
- After the move is complete and verified, delete or leave only disposable `/tmp`
  artifacts. Do not add them to git.
- Do not delete real repo image assets such as checked-in screenshots unless the user
  explicitly asks.
- Keep the timestamped backup directory and its reports. Those are rollback evidence,
  not cleanup clutter.

<!-- driftdriver-claude:start -->
## Speedrift Ecosystem

**Speedrift** is the development quality system across this workspace. It combines
[Workgraph](https://github.com/graphwork/workgraph) (task spine) with
[Driftdriver](https://github.com/dbmcco/driftdriver) (drift orchestrator) to keep
code, specs, and intent in sync without hard-blocking work.

Use `/speedrift` (or `/rifts`) to invoke the full protocol skill.

### Quick Reference

```bash
# Drift-check a task (run at start + before completion)
./.workgraph/drifts check --task <id> --write-log --create-followups
# Speedrift checks auto-refresh existing managed guidance after repo changes

# Fleet health (spawn-pause, provider health, watchdog, breakers, reap proximity)
wg health --json

# Ecosystem dashboard (40+ repos, pressure scores, action queue)
# Local:     http://127.0.0.1:8777/
# Tailscale: http://100.77.214.44:8777/

# Create tasks with current wg flags
wg add "Title" --after <dep-id> -d "## Validation
- [ ] test command passes"
wg publish <task-id> --only   # add creates a paused draft; publish activates it

# Attractor loop — check convergence status or run convergence
driftdriver attractor status --json
driftdriver attractor run --json
```

**Push enforcement:** `wg done` requires a successful `git push origin main` by default.
If the push fails, the task stays open. Fix the push, then re-run `wg done`.

### Execution Layer (wg + Agency)
- **Workgraph** is the task spine: dependencies, dispatch, readiness.
- **Agency** (`agency serve`, port 8000) is the agent composition engine: *who* runs a task.
  At dispatch time Agency composes an agent configuration; planforge/speedrift wrap it with
  the protocol envelope (wg-contract, drift checks, executor guidance).
- Agency is always-on launchd. If unreachable, dispatch continues with generic prompts.
- Check: `curl -s http://localhost:8000/health`
- PlanForge handoffs must include unit tests, integration tests, UX tests or waivers,
  Agency usage, roborev/review obligations, bounded adversarial review, and
  detailed small-model-ready steps.

### Model Tiers
Tasks are routed to models by cost tier (cheapest sufficient model wins):
- **Fast** (free, local): `ollama:gemma4:26b` — simple leaf tasks, refactors, mechanical changes
- **Standard** (lower cost): `kimi-coding:kimi-for-coding`, `zai:glm-5.2` — normal implementation
- **Premium** (higher cost): `kimi-coding:k3`, `openai-codex:gpt-5.5` — architecture, critical paths

**Prohibited:** `anthropic/*` models are NOT available for workgraph-dispatched tasks.
**Conditional:** `lunaroute/*` depends on a third-party server — never default or fallback.

### Runtime Authority
- Workgraph is the task/dependency source of truth. `speedriftd` is the repo-local supervisor.
- Sessions default to `observe`. Do not use `wg service start` as a generic kickoff.
- `supervise` and `autonomous` require an explicit non-empty lease owner and reason; expired or missing leases fail closed to observe-only dispatch.
- Refresh state: `driftdriver --dir "$PWD" --json speedriftd status --refresh`
- Arm repo: `driftdriver --dir "$PWD" speedriftd status --set-mode supervise --lease-owner <agent> --reason "reason"`
- Disarm: `driftdriver --dir "$PWD" speedriftd status --set-mode observe --release-lease --reason "done"`
- Service start is permitted only when the refreshed control state reports an elevated mode with `control.lease_active == true`.

### Dark Factory
This repo is part of a dark factory managed by the **Factory Brain** — a three-tier
LLM supervisor (Haiku → Sonnet → Opus) that watches all enrolled repos via events
and heartbeats.

**What the brain does:**
- Monitors `events.jsonl` for lifecycle events (crashes, stalls, agent deaths)
- Checks dispatch-loop heartbeats for stale repos
- Issues directives: restart loops, kill daemons, spawn agents, adjust concurrency, enroll/unenroll repos
- Escalates through tiers when lower tiers can't resolve issues
- Sends Telegram alerts for significant events

**How interactive sessions coexist:**
- When you open a Claude Code session, a `session.started` event is emitted and
  interactive presence is registered automatically (via hooks).
- The brain **suppresses action directives** for repos with active interactive sessions.
- When you close the session, `session.ended` fires and the brain resumes control.
- If a session crashes without clean exit, the brain resumes after the presence
  heartbeat goes stale (~10 minutes).

**You don't need to do anything.** The hooks handle session detection automatically.
The brain backs off when you're here and resumes when you leave.

### Attractor Loop (Convergence Engine)
- Each repo declares a target attractor in `drift-policy.toml`: `onboarded` → `production-ready` → `hardened`
- The loop runs diagnose → plan → execute → re-diagnose until convergence or circuit breaker
- Circuit breakers: max 3 passes, plateau detection (2 consecutive no-improvement), task budget cap (30)
- Bundles (reusable fix templates) are matched to findings automatically; unmatched findings escalate
- Check status: `driftdriver attractor status --json`
- Run convergence: `driftdriver attractor run --json`

### What Happens Automatically
- **Drift task guard**: follow-up tasks are deduped + capped at 3 per lane per repo
- **Attractor convergence**: repos are driven toward their declared target state via the attractor loop
- **Factory brain**: watches events, restarts crashed loops, escalates persistent issues
- **Session awareness**: brain backs off when interactive sessions are active
- **Notifications**: significant findings alert via terminal/webhook/wg-notify
- **Prompt evolution**: recurring drift patterns trigger `wg evolve` to teach agents
- **Outcome learning**: resolution rates feed back into notification significance scoring
<!-- driftdriver-claude:end -->
