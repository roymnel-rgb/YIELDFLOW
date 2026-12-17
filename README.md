# YIELDFLOW

A local-first pipeline for a zero-cost digital product business. It researches demand, turns evidence-backed briefs into QA-checked printable products, and sells them from its own always-on store on Cloudflare's free plan, with PayPal checkout and secure instant downloads. Payhip listings are prepared too, for EU and UK buyers.

- Start here: [SETUP_CHECKLIST.md](SETUP_CHECKLIST.md)
- What works and what doesn't yet: [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md)
- How it fits together: [ARCHITECTURE.md](ARCHITECTURE.md)
- What comes next: [IMPLEMENTATION_ROADMAP.md](IMPLEMENTATION_ROADMAP.md)
- How market research works and its limits: [docs/RESEARCH.md](docs/RESEARCH.md)
- Store, PayPal payments, delivery and security: [docs/PAYMENTS.md](docs/PAYMENTS.md)
- Payhip upload helper: [docs/PAYHIP_HELPER.md](docs/PAYHIP_HELPER.md)
- Free marketing: [docs/MARKETING.md](docs/MARKETING.md)
- Local AI (Ollama, model choice, benchmarks): [docs/LOCAL_AI.md](docs/LOCAL_AI.md)
- Rules for AI development sessions: [CLAUDE.md](CLAUDE.md)

```bash
./deploy/install-laptop.sh      # installs the CLI and the systemd timer
yieldflow status                # pause state, pipeline counts, local AI readiness
yieldflow run                   # one resumable pass (the timer does this automatically)
yieldflow store status          # what your own store still needs, in plain English
yieldflow sales --sync          # real sales, fees, refunds and disputes
yieldflow pause / resume        # stops new work; sales and downloads continue
yieldflow llm-check             # local AI health check (Ollama, model, test answer)
```
