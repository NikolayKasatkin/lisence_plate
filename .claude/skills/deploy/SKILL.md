---
name: deploy
description: Deploy the latest code to the two production servers (selectel — runs specnomer + autonomera777; hip — runs everything else) via git pull + docker compose rebuild. Use when the user asks to deploy, ship, roll out, or push changes live to prod.
---

# Deploy

Production has a **live bot** already sending real Telegram/VK notifications
(see project `CLAUDE.md`). Deploying restarts real services — always confirm
with the user before running anything against selectel/hip, even if this
skill was invoked explicitly.

## Servers

| | selectel | hip |
|---|---|---|
| host | `selectel_host` in `.env` | `hip_host` in `.env` |
| runs | `specnomer` + `autonomera777` | everything **except** those two |
| remote dir | `lisence_plate` (yes, that's the real dirname on both servers — not a typo to fix) |

`autonomera777` moved to selectel because autonomera777.ru was blocking
specifically hip's IP (confirmed: same requests work fine from selectel and
from a residential IP, time out from hip). If it starts getting blocked from
selectel too, that's a site-side thing, not a deploy bug — don't "fix" it by
moving it back without checking connectivity from both IPs first
(`curl -o /dev/null -w '%{http_code} %{time_total}s\n' https://autonomera777.ru/`).

Credentials (`selectel_host/user/password`, `hip_host/user/password`) live in
the repo's `.env` (gitignored). Never print them, never copy them into a
tracked file (this skill's own files included) — always read them from
`.env` at run time, as `scripts/deploy.sh` does.

## Order of operations

1. **Check local git state.** `git status` / `git log origin/main..HEAD`. If
   there are uncommitted or unpushed changes, tell the user what they are and
   get explicit confirmation before `git add`/`git commit`/`git push` —
   deploying pulls from `origin/main` on both servers, so nothing lands until
   it's actually pushed.
2. **Check for new/changed `.env` keys.** Diff `.env.example` (or `.env`)
   against what changed since the last deploy (`git log -p -- .env.example`,
   or just ask the user). If new keys were introduced this session, they need
   to be added to the remote `.env` files by hand — this is NOT automated by
   `scripts/deploy.sh` (it only does `git pull` + `docker compose build/up`,
   nothing touches remote `.env`). Either ask the user to add them, or SSH in
   yourself and edit with a **non-interactive** append (`ssh ... "cat >>
   .env"` with a heredoc) rather than trying to drive `nano` — confirm the
   exact values with the user first, don't guess secrets.
3. **Deploy selectel first**, then **hip**:
   ```bash
   .claude/skills/deploy/scripts/deploy.sh selectel
   .claude/skills/deploy/scripts/deploy.sh hip
   ```
   (or `... deploy.sh all` to do both back to back). The script SSHes in via
   `sshpass`, does `git fetch && git pull`, rebuilds, and brings the right
   service(s) up. On hip it runs `docker compose up -d` with no service name
   — that starts *every* service in `docker-compose.yml`, `specnomer` and
   `autonomera777` included, so the script follows up with
   `docker compose stop specnomer autonomera777` there. Don't skip that step
   if you ever run the hip commands manually instead of via the script.
4. **Verify.** The script prints `docker compose ps` at the end of each
   server's run — check nothing is `Exit`/unhealthy. For anything
   non-obvious, `ssh` in and `docker compose logs --tail 50 <service>`.

## Script

`scripts/deploy.sh {selectel|hip|all}` — see the script itself for exact
commands; it mirrors the four steps above per server (fetch, pull, build,
up). Requires `sshpass` (already installed via
`brew install hudochenkov/sshpass/sshpass` on this machine).
