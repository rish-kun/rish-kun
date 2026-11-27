# Rishit Verma

I build backends and the infrastructure they run on, and AI agents with guardrails and evals around them. I'm a computer science student at BITS Pilani, class of 2028. Right now I'm exploring agentic engineering and MLOps.

[Portfolio](https://rish-kun.github.io) · [LinkedIn](https://linkedin.com/in/rish-kun) · [mail.rishit.verma@gmail.com](mailto:mail.rishit.verma@gmail.com)

## Start here

**[claude-tracker](https://github.com/rish-kun/claude-tracker)** tracks Claude Code usage for teams sharing subscriptions. A Rust CLI parses session transcripts and uploads usage to a Go API backed by Postgres, with a React dashboard and a Claude Code plugin that gates work on login. Every pull request runs tests for all four components, and each CLI release ships four macOS and Linux builds with SHA-256 checksums.

**[semantic-cache](https://github.com/rish-kun/semantic-cache)** is an in-memory semantic cache for LLM responses, in C++20. It checks an exact-match index, then scans a contiguous flat vector store using NEON and AVX2 dot-product kernels (100,000 768-d vectors in about 11 ms on Apple Silicon, 2.99× faster than scalar). Greedy-Dual-Size eviction enforces a memory cap using generation latency and token count, and state persists via atomic, CRC-32 checksummed binary snapshots. The offline eval harness tests 190 labelled prompts across 25 clusters, including 50 hard negatives.

<!-- OPSPILOT: uncomment when github.com/rish-kun/opspilot is public -->
<!--
**[OpsPilot](https://github.com/rish-kun/opspilot)** is an operations agent with a safety layer and an eval pipeline, built with team SENTINALS at the Vayu AI hackathon.
-->

## Also built

- **BITS fest backend:** I built the Django registration and payment system for Oasis and Apogee, BITS Pilani's fests, which handled ₹2 Cr+ in revenue and 6,000+ participants. It ran as Docker services behind NGINX, with Prometheus, Loki and Grafana for metrics and logs. The repos are private.
- **BITS campus and admin systems:** I also work on internal university systems at BITS Pilani, including the student services ERP, a complaints workflow, a React and Go redesign of the student welfare portal, and the official hostel allocation portal for 5,000+ students (Express.js and MongoDB, modelled as a multiple-knapsack problem). The repos are private.
- **[hushnote](https://github.com/rish-kun/hushnote)** is a local-first meeting notebook for Apple Silicon Macs, in Swift. It records system audio, transcribes and labels speakers on-device, and rejects any summary claim it cannot cite to a transcript segment.
- **[DealProof](https://github.com/rish-kun/contextcon)** screens acquisition targets, built for ContextCon 05 (FastAPI, Next.js, Postgres). It verifies seller claims against outside records in a sourced claim ledger, decides the next step with fixed rules, and requires a named approver before any email goes to the seller.
- **Self-evolving agent harness:** a Python agent loop where a proposer suggests one plugin change at a time and a gate keeps it only if it beats measured noise on paired tasks, with validation and test splits hidden from the proposer. Sandboxed per-task workers route model and tool calls through a host broker over JSON lines with allow-listed egress. The repo is private.
- **Openlane:** a solo, eligibility-aware job and internship finder backed by live employer inventories. The repo is private.

## Commit timeline

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/timeline-dark.svg">
  <img alt="Stacked bar chart of monthly default-branch commits over the last 8 months, by repository or project theme" src="assets/timeline-light.svg" width="830">
</picture>

Monthly default-branch commits over the last 8 months, from GitHub's contributor stats, including private and organisation repos grouped by theme instead of named. A GitHub Action refreshes it weekly.
