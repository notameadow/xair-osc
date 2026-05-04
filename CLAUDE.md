# xair-osc — Claude Session Context

Read this file and `memory/MEMORY.md` before doing anything.

---

## What this is

A Python package: an OSC client for the Behringer X-Air (X18 / XR18 / XR16 / XR12) and X32 / M32 family of digital mixers.

Generic protocol layer. Project-specific orchestration (onset detection for `rpi-lighting`, channel-strip plumbing for `rpi-mixer`) lives in those projects, not here.

---

## Why it exists

Lifted from `02-roles/dev/rpi-lighting/app/audio_osc.py` — that file mashed transport (subscribe / discover / parse) together with lighting-specific orchestration (onset detection, AudioMonitor-shaped surface). The transport bits are useful to `rpi-mixer` too, so they got extracted into this shared package.

Consumers (current):
- `02-roles/dev/rpi-lighting/` — meters for kick → strobe trigger detection.
- `02-roles/dev/rpi-mixer/` — meters for the operator UI; later, fader / mute / scene control.

---

## Repo

- GitHub: `notameadow/xair-osc` — **public**, MIT licence.
- Identity: Meadow Ellis / github@meadow.ws.
- SSH remote.
- The vault folder IS the git working tree (mirrors the `rpi-lighting` pattern).

---

## Package shape

```
xair_osc/
├── __init__.py     # re-exports public API
├── protocol.py     # pure packet building/parsing — no I/O, unit-testable
├── client.py       # XAirClient: UDP socket, send/recv, discovery, dispatch
└── meters.py       # MeterSubscriber: peak hold + history for one stream
```

Public API (re-exported from `xair_osc`):
- `XAirClient` — UDP transport.
- `MeterSubscriber` — meter stream subscriber.
- `XAIR_DEFAULT_PORT` (10024), `X32_DEFAULT_PORT` (10023).
- `xair_osc.protocol` — pure builder/parser submodule.

---

## Constraints

- **No `Co-Authored-By: Claude` trailers** in commits.
- **Don't author OSC paths from training-data guesses.** The project rule "research, don't reason" applies here especially. The canonical reference is Patrick-Gilles Maillot's *X32-OSC.pdf*. For new typed builders (fader / mute / scene / USB-Sends), verify the path against that doc and the live X18 before merging.
- **Public package, public licence (MIT).** Don't import or hard-code anything Ashley-specific (her IPs, her venue names, her config). The two example IPs in `README.md` are illustrative and standard X-Air defaults.
- **Backward-compat on the public API.** Once `v0.1.0` is published, `XAirClient` and `MeterSubscriber` keep their public method signatures across `v0.x.y` patch releases. Add new methods rather than changing existing ones.
- **No async / asyncio yet.** Threaded model matches `rpi-lighting`'s existing code shape. Adding an async surface later is fine but it needs an explicit ratification step.

---

## Versioning

- `v0.1.0` — meters only, lifted from `rpi-lighting` and verified live.
- `v0.2.0` (planned) — typed builders for fader / mute / scene / USB-Sends. Each builder's path verified against `X32-OSC.pdf` AND live X18 before merge.
- `v1.0.0` — when both `rpi-lighting` and `rpi-mixer` are running on it in production and the public API has stabilised.

---

## Handover Protocol

This project is in `02-roles/dev/`, so vault-level handover rules apply.

**Every turn that made changes**:

1. Update `memory/MEMORY.md` following the In Flight / Settled model.
2. Write `.handover-context.<hostname>` in vault root. Two lines:
   - `dev/xair-osc`
   - `02-roles/dev/xair-osc/memory/MEMORY.md`

**Session start:**

1. `bash .claude/hooks/pull-handover.sh dev/xair-osc` from vault root.
2. Reconcile with local `memory/MEMORY.md`.
3. Read `memory/MEMORY.md` in full.
