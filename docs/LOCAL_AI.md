# Local AI (Ollama) on the owner's laptop

_Measured 2026-12-16 on the owner's laptop. Every number here comes from a run that actually happened; raw results are in `~/yieldflow-data/benchmarks/`._

## Hardware (inspected, not assumed)

| Part | What is there |
|---|---|
| CPU | Intel Core i7-1255U (2 performance + 8 efficiency cores, 12 threads, 15 W laptop chip) |
| RAM | 16 GB (15.3 GiB usable), **no swap**. About 7 GB is normally in use by the desktop and apps. |
| Disk | 468 GB, 223 GB free |
| GPU | Intel Iris Xe (built in) + **NVIDIA GeForce MX550** (Turing TU117M, 2 GB video memory, CUDA compute 7.5) |
| NVIDIA driver | **None installed.** The open-source `nouveau` driver is loaded, which Ollama cannot use. Ubuntu offers `nvidia-driver-595` (recommended), `-595-open`, `-470`. Secure Boot is off, so no key enrolment is needed. |
| OS | Zorin OS 18.2, kernel 7.0.0-44 |

## What was found with Ollama

Two copies of Ollama were installed and fighting:

1. **Snap package** (`ollama` snap by a community publisher, v0.40.21, the current release). Starts at boot as root, listens on `127.0.0.1:11434`, holds the models.
2. **Official install** (`/usr/local/bin/ollama`, v0.40.5) with a systemd service and an override setting `OLLAMA_HOST=0.0.0.0:11434`. Because the snap already held the port, this service had crashed and restarted **over 2,000 times** since boot (every 3 seconds). Its own model folder `/usr/share/ollama/.ollama` (from August) is not readable without admin rights and was left untouched.

Fixing this needs the admin password, which only the owner can type, so it is one command in `SETUP_CHECKLIST.md`: `sudo ./deploy/setup-local-ai.sh`. It:

- backs up the current settings to `/var/backups/yieldflow-ollama-<time>/`;
- stops the snap copy from starting (does **not** uninstall it or delete its models);
- installs/updates Ollama with the official installer from ollama.com (on Zorin the installer does not touch graphics drivers);
- copies every snap model into the official model folder without overwriting anything;
- sets: listen on `127.0.0.1` only, `OLLAMA_NO_CLOUD=1` (Ollama's hosted cloud models disabled), one model and one request at a time, keep the model loaded 10 minutes, flash attention and 8-bit context cache to save memory, 8k context;
- enables the systemd service so Ollama starts at every boot, and checks it answers;
- installs the NVIDIA driver Ubuntu recommends (`ubuntu-drivers install`, the same driver Zorin's "Additional Drivers" app offers), unless run with `--skip-nvidia`. One restart is then needed.

Until it is run, YieldFlow works with the snap copy, which already starts at boot and listens on this laptop only.

## Model choice

Candidates were chosen for: licence that permits commercial use without conditions, current (2026) quality, and a size that fits a 16 GB laptop with no swap while the owner keeps using it. Licences were read from each model's own licence file as served by Ollama (`/api/show`) and checked against the publisher's announcement.

| Model | Licence | Download | Notes |
|---|---|---|---|
| **Qwen 3.5 4B** (`qwen3.5:4b`) ✅ chosen | **Apache 2.0** (Alibaba Qwen; [model card](https://huggingface.co/Qwen/Qwen3.5-9B) family) | 3.3 GB | Fastest, first-try valid products, correct ranking |
| Gemma 4 E4B (`gemma4:e4b`) | Apache 2.0 (Google switched Gemma 4 to Apache 2.0, [announcement](https://opensource.googleblog.com/2026/03/gemma-4-expanding-the-gemmaverse-with-apache-20.html)) | 6.6 GB | Best-behaved analysis, but half the speed and left only 0.7 GB free RAM |
| Qwen 3.5 9B (`qwen3.5:9b`) | Apache 2.0 | 6.6 GB | Good quality, but left only 0.3 GB free RAM: too risky with no swap |
| Qwen 2.5 7B Instruct (`qwen2.5:7b-instruct`, previous default) | Apache 2.0 | 4.7 GB | Needed 3 tries for a valid product and ranked topics wrongly (see below) |

Apache 2.0 allows commercial use, modification and selling what the model writes. Obligations apply only if the model *weights* are redistributed (keep the licence and notices); YieldFlow does not redistribute them. Recorded in `docs/licenses/THIRD_PARTY.md`.

### Benchmark (CPU only, 2026-12-16)

`yieldflow llm-bench` runs YieldFlow's five AI jobs once per model, with real inputs (the 8 Wikipedia page-view measurements in the database, and the price YieldFlow's rules actually chose). "Passed" means valid output, no placeholder text, no unsupported claims (guarantees, "bestseller", invented percentages) and no numbers that were not in the input.

| Model | Tasks passed | Writing speed (tokens/s) | Cold load (s) | Time for all 5 jobs (s) | CPU use while working | Ollama memory | Lowest free RAM | GPU used |
|---|---|---|---|---|---|---|---|---|
| **qwen3.5:4b** | 4/5 | **9.0** | 7.4 | **299** | 88% | **4.5 GB** | **3.5 GB** | no |
| gemma4:e4b | 5/5 | 4.3 | 13.3 | 458 | 92% | 7.2 GB | 0.7 GB | no |
| qwen3.5:9b | 5/5 | 4.8 | 15.4 | 489 | 88% | 7.6 GB | 0.3 GB | no |
| qwen2.5:7b-instruct | 5/5 | 5.8 | n/a* | 523 | 89% | 5.6 GB | 2.1 GB | no |

\* qwen2.5 was already loaded from an earlier check, so its cold load was not measured.

Reading speed for qwen3.5:4b was 36 tokens/s. A full checklist product (about 900 tokens) took 2 minutes on qwen3.5:4b, 3.5 minutes on qwen3.5:9b, 4.7 minutes on gemma4:e4b and 5 minutes on qwen2.5 (three tries). All while the owner's desktop apps were open.

**GPU utilisation: 0% for every model**, because no NVIDIA driver is installed (Ollama reported 0 MB in video memory). GPU speed could not be measured yet. After the driver is installed, run `yieldflow llm-bench` again to measure it. Expectation, not measurement: with 2 GB of video memory only part of a 3.3 GB model fits, so the gain is likely modest.

**Quality, read by a person (not just the automatic checks):**

- *Market research analysis.* Qwen 3.5 4B, Qwen 3.5 9B and Gemma 4 all correctly ranked "Road trip" first (81 views/day, seasonality 1.19). **Qwen 2.5 7B ranked "Spring cleaning" first, calling it "highest traffic and no seasonality"**, although it had 28 views/day and the highest seasonality (5.18). It passed the automatic checks only because it quoted no numbers. This is the main reason to drop it.
- *Opportunity evaluation.* Qwen 3.5 4B wrote "approx. 25k/year": an invented number. The grounding check caught it. YieldFlow now re-asks once and rejects the answer if it still invents numbers (`ai_tasks.grounded_call`), so such text never reaches a decision.
- *Products, descriptions, ad copy.* All four produced usable, plain checklists. None made banned claims.

**Decision:** Qwen 3.5 4B is the default (`config.DEFAULT_MODEL`). It is twice as fast as the others, leaves 3.5 GB of RAM free so the laptop stays usable, and its analysis was correct. Its one fault is caught mechanically. Gemma 4 E4B is the documented alternative if the laptop gets more RAM. Change the model in `~/yieldflow-data/config.toml` (`[llm] model = ...`); YieldFlow downloads it automatically.

## How the model is tuned for each job

In `src/yieldflow/llm.py` (`TASK_PROFILES`) and `src/yieldflow/ai_tasks.py`:

| Job | Settings | Guard rails |
|---|---|---|
| Product writing, product descriptions (`generator.py`) | temperature 0.6, up to 3,072 tokens | JSON schema enforced by Ollama, length checks, 2 corrective retries, QA |
| Ad copy (`ai_tasks.ad_copy`) | temperature 0.75 | schema with Bluesky / Pinterest / email; QA claim filter; numbers must come from the product |
| Market research analysis (`analyse_demand`) | temperature 0.2 | must cite real signal ids; numbers must come from the measurements |
| Opportunity evaluation (`evaluate_opportunity`) | temperature 0.2 | verdict limited to pursue / watch / skip; grounded numbers |
| Pricing analysis (`explain_price`) | temperature 0.2 | the model explains the price; it never picks it (`pricing.decide` does) |
| Structured data | temperature 0.1 | schema-constrained output |

Other settings: "thinking" mode is switched off for models that have it (it doubles CPU time here), 8k context, model kept loaded 10 minutes.

Only product writing runs in the pipeline today. The other jobs are built, tested and benchmarked so they are ready when the roadmap wires them in.

## Reliability

- **Timeouts:** 10 s for health checks, `timeout_seconds` (900) for a generation, 2 hours for a model download.
- **Connection recovery:** connection errors, timeouts and server errors are retried 3 times with growing waits (2, 4, 8 s), waiting up to 60 s for Ollama to come back between tries.
- **Model availability:** before use and on any "model not found", YieldFlow checks the installed models and downloads the configured one from the official Ollama library (free) if it is missing.
- **Ollama down:** the pipeline stops for this run without using up the product's 3 attempts and tries again on the next timer run (every 30 minutes).
- **No paid or cloud AI:** the client refuses any non-local address and any Ollama cloud model (`...-cloud` tags or models Ollama reports as remote). There is no code for any paid AI API. YieldFlow does not need, call or use Claude or any Claude subscription; it runs as plain Python from the systemd timer.

## Commands

```bash
yieldflow llm-check                 # is Ollama up, is the model there, one short test answer
yieldflow llm-bench                 # benchmark the configured model (about 5 minutes)
yieldflow llm-bench --models qwen3.5:4b,gemma4:e4b   # compare models
YIELDFLOW_OLLAMA_IT=1 pytest -q tests/test_ollama_integration.py   # real integration tests
```
