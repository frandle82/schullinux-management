# Agent routing and ownership

Sonnet medium is the coordinator and default implementer. Use a single agent for routine work; delegation must save context or provide independent expertise. No experimental agent-team mode required.

| Task | Primary | Independent check |
| --- | --- | --- |
| Small local fix | Coordinator | Targeted tests |
| API/SQLite/auth | backend-engineer | qa-engineer; security-reviewer for trust changes |
| UI/UX | frontend-engineer (REA required) | qa-engineer |
| Veyon capability | veyon-specialist | architecture-reviewer if uncertain |
| Installer/SFTP/reset/maintenance | deployment-engineer | security-reviewer + qa-engineer |
| Complex architecture/migration | architecture-reviewer then coordinator/engineer | qa-engineer |
| Bounded source lookup | focused-researcher | coordinator verifies |
| CI/release readiness | coordinator + qa-engineer | release-reviewer |

## Execution
1. Run SKILL_PREFLIGHT, verify repo/branch/HEAD/worktree and scope. Load relevant skills and Graphify when available.
2. Coordinator defines acceptance criteria, API contracts, file ownership and dependencies. For cross-layer work, agree contract before parallel edits.
3. Delegate with exact task, base SHA, worktree, owned files, non-goals, graph/source evidence, required tests and stop conditions. Never pass secrets.
4. Parallelize independent read-only reviews or disjoint work only. Parallel writers require separate authorized branches/worktrees; otherwise run sequentially. One owner per file, including tests and shared docs. No agent creates branches without approval. Coordinator integrates only reviewed diffs, never overwrites unrelated changes.
5. Engineers implement; reviewers do not edit. QA writes only assigned tests and reports commands/results. Coordinator resolves findings and reruns affected checks after integration. Security-critical findings block acceptance.
6. Coordinator alone maintains shared docs and reports results. Git writes and publication require separate explicit approval under AGENTS.md.

## Model budget
Haiku low: bounded research. Sonnet medium: coordination, backend, Veyon research, QA and release review. Sonnet high: UI and deployment complexity. Opus high: architecture and independent security review only for substantial risks. No automatic escalation for file count. Prefer one or two relevant delegates; at most three concurrent delegates, and fewer if dependencies overlap. Never repeat the same graph analysis without reason.

## Roadmap routing
- 0.4.1: backend + deployment sequentially where contracts overlap; security and QA review.
- 0.5.0: Veyon specialist verifies capabilities first; frontend/backend implement agreed contract; QA.
- 0.6.0: backend and frontend with explicit API contracts; security review for RBAC.
- 0.7.0: Veyon specialist, architecture/security review before exam or network controls; deployment/frontend as needed.
- 0.8.0: deployment and backend; least-privilege maintenance, security and QA.
- 1.0.0: QA, security, release reviewer; human practical acceptance mandatory.

Antigravity/Gemini follows the same roles and ownership rules using its available tools; Claude-specific models and agent invocation are not assumed. If delegation is unavailable, coordinator performs roles sequentially and reports lack of independent review.
