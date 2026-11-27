# Rishit Verma

I build backends and the infrastructure they run on, and AI agents with guardrails and evals around them. I'm a computer science student at BITS Pilani, class of 2028.

[Portfolio](https://rish-kun.github.io) · [LinkedIn](https://linkedin.com/in/rish-kun) · [mail.rishit.verma@gmail.com](mailto:mail.rishit.verma@gmail.com)

## Start here

**[claude-tracker](https://github.com/rish-kun/claude-tracker)** tracks Claude Code usage for teams that share subscriptions. A Rust CLI uploads usage from session transcripts to a Go API backed by Postgres, and a React dashboard shows usage by user. The Claude Code plugin requires login. Every pull request runs tests for all four components, and each CLI release ships four macOS and Linux builds with SHA-256 checksums.

**[DealProof](https://github.com/rish-kun/contextcon)** screens acquisition targets, built for ContextCon 05. It records which seller claims outside sources support, which it can't verify, and which it skipped. Fixed rules recommend the next step, and no email reaches the seller without a named approver.

<!-- OPSPILOT: uncomment when github.com/rish-kun/opspilot is public -->
<!--
**[OpsPilot](https://github.com/rish-kun/opspilot)** is an operations agent with a safety layer and an eval pipeline, built with team SENTINALS at the Vayu AI hackathon.
-->

## Also built

- **BITS fest backend:** I built the Django registration and payment system for Oasis and Apogee, BITS Pilani's fests, which handled ₹2 Cr+ in revenue and 6,000+ participants. It ran as Docker services behind NGINX, with Prometheus, Loki and Grafana for metrics and logs. The repos are private.
- **[semantic-cache](https://github.com/rish-kun/semantic-cache)** is an in-memory semantic cache for LLM responses, in C++20. It tries an exact match, then a nearest-neighbour search over prompt embeddings with NEON and AVX2 dot-product kernels. Eviction is cost-aware under a memory cap, state persists to a checksummed binary snapshot, and the eval set has 190 labelled prompts, 50 of them hard negatives.
- **[hushnote](https://github.com/rish-kun/hushnote)** is a local-first meeting notebook for Apple Silicon Macs, in Swift. It records system audio, transcribes and labels speakers on-device, and rejects any summary claim it cannot cite to a transcript segment.
- **[amux](https://github.com/rish-kun/amux)** is a Tauri desktop prototype in Rust and React. Support for several CLI coding agents through the Agent Client Protocol is planned.

## Commit timeline

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/timeline-dark.svg">
  <img alt="Stacked bar chart of monthly default-branch commits by repository or project theme" src="assets/timeline-light.svg" width="830">
</picture>

Monthly default-branch commits from GitHub's contributor stats, including private and organisation repos grouped by theme instead of named. A GitHub Action refreshes it weekly.
