# AgentTaskManager — Agent Working Rules

> The quality constitution of this repo. Every rule here was paid for — most by
> an actual incident (see inline evidence). Read before writing any code.
> Companion docs: `docs/plan.md` (WBS + methodology), `docs/design/` (frozen
> designs). The reference codebase for structure and quality standards is
> `~/ubisoft/portal` (its `AGENTS.md` is the parent of this document's culture).

## Prime directive

**Code quality is the first constraint, not a trade-off.** Speed is achieved
*through* structure, never by trading structure for it. The 2026-12-12 incident:
a "rush to v0.1" produced a 600-line single-file service layer, skipped the
declared view layer, and left placeholder asserts — taking longer to repair
than doing it right would have taken. When schedule and quality conflict, stop
and ask the owner; never silently degrade structure.

## Structure precedent (before writing any file)

- **Look at 2-3 existing files of the same type before creating a new one.**
  Match layout, imports, naming. "It is valid Python" is never the bar —
  "it is how this repo reads" is.
- Target layout (frozen 2026-12-12, portal-derived domain-first):

```
server/src/agtm/
├── core/       # settings, db facade (pool + ONLY connection entry), errors,
│               #   ids, states (domain rules), brief
├── task/       # THE domain package (single aggregate):
│               #   models.py · schema.py (pydantic-resolve views) · loader.py
│               #   service.py (writes) · tests/
├── http/       # thin routes (parse → call → return), ONE exception handler,
│               #   static mount, app factory
└── mcp/        # thin tools (hex↔bytes + call service), process session state
```

- Domain logic lives ONLY in `task/`; `http/` and `mcp/` are adapters. If an
  adapter contains an `if` about domain semantics, move it down.

## Layer discipline

- **The declared view layer is mandatory.** View assembly = pydantic-resolve
  `resolve_*` / `post_*` in `task/schema.py` + loaders in `task/loader.py`.
  Raw-dict assembly in adapters is a violation (2026-12-12 drift incident:
  `queries.py` hand-built dicts while plan.md declared pydantic-resolve —
  the owner caught it by smell, not by reading diffs).
- **DB access only through `core/db` facade.** No ad-hoc `aiomysql.connect`
  outside it, no per-request bare connections; the facade owns the pool.
  (Portal red line, adopted verbatim.)
- **No module-level mutable state.** `_STATE` / `_CURRENT` dicts (2026-12-12)
  forced tests to reach into internals; awkward tests are the fever of a design
  disease. Context flows explicitly (parameters) or via framework mechanisms
  (FastAPI `Depends`, contextvars). If a test has to reset a module global,
  the design is wrong — fix the design, not the test.
- **One exception handler, registered once.** Route-level `try/except` around
  every call (6 copies, 2026-12-12) is boilerplate rot.

## Testing

- Real MySQL (`agenttaskmanager_test` on localmysql), schema recreated per test
  by the repo-standard `tests/conftest.py`. **Never hand-roll test
  infrastructure** (engines, session helpers, reset logic) — extend the
  conftest. (Portal incident adopted: an agent re-invented StaticPool that
  conftest already provided.)
- SQLite-as-test-DB is rejected for this repo (ruling 2026-12-12): the schema
  is MySQL dialect (ngram FULLTEXT / JSON validation / ON UPDATE), and dialect
  contract tests are meaningless elsewhere. The desired property — fresh DB
  per test, zero mental burden — is provided by the conftest, not the engine.
- Domain logic: TDD red → green → refactor. **Never commit red.** In any
  chained command (lint → test → commit), verification precedes commit —
  the 2026-12-12 `strict=True` incident shipped a failing test because a
  ruff fix was committed without re-running the suite.
- Tests cite requirements (`R-xx`) in their docstrings. Red-line tests live in
  `tests/redline/` per `docs/design/requirements.md` §追溯规则.
- No placeholder assertions (`assert x if y in z else True` shipped on
  2026-12-12). A test that asserts nothing is worse than no test.

## Docs are truth (the drift rule)

- `docs/plan.md` WBS and `docs/design/*` are binding. Implementation that
  skips a declared layer is a violation even when tests are green — green
  only proves the code does what the code says, not what the design says.
- Code changes that affect a design doc update that doc **in the same commit**.
- Discovered drift is reported to the owner, never absorbed silently.

## Dependencies

- **Frozen. Any pin/add/upgrade needs the owner's explicit approval.**
  Documented precedent (2026-12-12, same event as portal's 2026-09 incident):
  PyMySQL ≥1.2 replaced `escape_bytes_prefixed` with a trap string
  ("DO NOT IMPORT THIS!!!", gh#1274); aiomysql still imports it, so every
  bytes-valued parameter fails. Remedy in force: `pymysql>=1.1,<1.2`
  (**awaiting explicit owner ratification**, raised 2026-12-12). Never bump silently, never "modernize".

## Style

- Comments, docstrings, identifiers: English. `docs/` (design docs) may be
  Chinese — they are for the owner; code is for everyone.
- Line length 100 (ruff `E,F,I,UP,B`). A `# noqa` needs a reason in the same
  line. No dead code, no commented-out code, no TODO without an owner-approved
  ticket.
- **Read the callee before changing the caller** (portal red line, adopted):
  decorators sit above `def`, invisible to grep; batch/sed edits must re-verify
  every touched site. The 2026-12-12 `async def await _human_ctx()` breakage
  came from a scripted replace that did not re-read its own output.
- Logging: every write path logs (struct, at INFO) what changed. A system whose
  product is "see what agents did" must not itself be a black box.

## Self-review before any deliverable (methodology #11, plan.md)

Reader-perspective reread + principle self-application check. Two known
blind-spot patterns: (a) early-draft inertia (a superseded decision still
being copied forward), (b) new principles not applied retroactively to old
designs. Findings are reported by severity; new decisions are flagged ✱ for
owner confirmation, never landed silently.
