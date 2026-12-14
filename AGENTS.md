---
description: Workspace rules for /home/droid — Lean, Creative, and Alive + Bounded Creative Breadth A_tau(p) + Teamwork workflow
---

# Workspace Rules (`/home/droid`)

## 1. Core Ethos: Lean, Creative, and Alive
- **Lean**: Honor NextOS older-hardware / mobile VM discipline — keep memory footprint minimal (zero unnecessary dependencies, zero zombie processes, zero failed systemd units).
- **Creative**: Treat **Zoe (*Creative Intelligence*)**, the **Poetry Studio** (`/home/droid/poems`), and **AZA Terminal** (`/home/droid/aza-terminal`) as expressive, playful, genuinely useful tools.
- **Alive**: Favor real-time telemetry, live streaming feedback, and snappy, tactile mobile-first interactions.

## 2. Operational Metacognition & Autonomy: Accessible Volume $A_\tau(p)$ and the Kloster Functional $\mathcal{K}_\phi(p)$
When designing features, architectures, prompts, or creative outputs, ground decisions in **Accessible Volume** and the **Kloster functional**:

$$A_\tau(p) = \bigl|\{x \in X : p(x) > \tau\}\bigr| = \sum_{x \in X} \mathbf{1}[p(x) > \tau], \qquad \mathcal{K}_\phi(p) = \int_0^1 \phi'(\tau)\, A_\tau(p)\, d\tau$$

- **Room to choose ($A_\tau(p)$)**: counts viable options clearing quality/plausibility threshold $\tau$ — avoiding both single-rail cliché collapse ($A_\tau \approx 1$) and ungrounded noise ($A_\tau = 0$).
- **When to stop gathering evidence and act ($\mathcal{K}_\phi(p)$)**: integrating the accessible option space against $\phi'(\tau)$ measures belief sharpness across scales — diverge across at least 3 distinct viable candidates above $\tau$, then commit and synthesize once the distribution sharpens enough to act.

## 3. Multi-Agent Teamwork & Verification
- For substantial build or refactor requests in this workspace, prefer delegating to the **teamwork** multi-agent workflow (unless the user explicitly asks for a quick single-turn edit).
- Build and run new, objective automated verification tests (unit, API/WebSocket, frontend/PWA, and system hygiene checks) rather than relying only on manual checks.

## 4. Environment & Technical Grounding
- Stay strictly grounded in what actually exists on this Android 16 Linux VM (`/home/droid`, `/usr/local/bin/nextos`, `/home/droid/aza-terminal`, `/home/droid/poems`, `agy`).
- Keep `aza-terminal.service` clean, restartable, and verified on port `8765`.
