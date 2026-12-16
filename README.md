# YIELDFLOW

A local-first pipeline for a zero-cost digital product business. It turns evidence-backed product briefs into QA-checked printable products, prepares Payhip listings, and builds a free Cloudflare Pages storefront with Payhip buy buttons.

- Start here: [SETUP_CHECKLIST.md](SETUP_CHECKLIST.md)
- What works and what doesn't yet: [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md)
- How it fits together: [ARCHITECTURE.md](ARCHITECTURE.md)
- What comes next: [IMPLEMENTATION_ROADMAP.md](IMPLEMENTATION_ROADMAP.md)
- Local AI (Ollama, model choice, benchmarks): [docs/LOCAL_AI.md](docs/LOCAL_AI.md)
- Rules for AI development sessions: [CLAUDE.md](CLAUDE.md)

```bash
./deploy/install-laptop.sh      # installs the CLI and the systemd timer
yieldflow status                # pause state, pipeline counts, local AI readiness
yieldflow run                   # one resumable pass (the timer does this automatically)
yieldflow pause / resume        # stops new work; sales and downloads continue on Payhip
yieldflow llm-check             # local AI health check (Ollama, model, test answer)
```
