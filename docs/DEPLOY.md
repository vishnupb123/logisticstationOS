# Hosted demo

A free, public, single-container copy of StationOS for showing people. It is
the same code as local, built by the root `Dockerfile`:

- the built frontend is served by FastAPI (`STATIC_DIR`), the API under `/api`
  (same origin, so the CORS allow-list is unchanged);
- **no Postgres** — agents run without playbook learning (`main.lifespan`
  only wires the DB when it is reachable); `/health/ready` reports it as
  `not_used` when `ENV=demo`;
- **no Ollama** — the assistant answers from its deterministic analysis; the
  "AI summary" line is simply absent;
- no DuckDB analytics data — the Milestone 3 analytics/AI-investigation pages
  show their "not built" state; the live station, PDFs and assistant work;
- `gymnasium` is installed (imported at startup); torch/stable-baselines3 are
  not;
- at most `MAX_SESSIONS` (3) simulated days run at once; sessions live in
  memory and are lost when the container sleeps or restarts.

Synthetic data only — the image never contains `images/`, `V2/`,
`images_new/`, `linehaul_details_view/` or `Calculator/` (`.dockerignore`), and
a Space/host is fed from git-tracked files only.

There is no login (RBAC is a claimed role): anyone with the URL can drive the
simulation. That is acceptable for a synthetic demo, not for real data.

## Run the image locally

```bash
docker build -t stationos-demo .
docker run --rm -p 7860:7860 stationos-demo   # http://localhost:7860
```

## Hugging Face Spaces (free CPU: 2 vCPU, 16 GB, sleeps after 48 h idle)

1. Create a Space: SDK **Docker**, hardware **CPU basic (free)**.
2. Push this repo's tracked files to the Space's git remote. The Space reads
   its settings from YAML front matter at the top of the root `README.md`:

   ```yaml
   ---
   title: StationOS
   sdk: docker
   app_port: 7860
   ---
   ```

   (`scripts/deploy_hf_space.sh` builds that commit on a throwaway branch so
   the repo's own README stays as it is.)

Other Docker hosts (Render, Koyeb…) work the same way: they set `$PORT`, which
the image honours. Render's free tier (0.1 CPU, 512 MB) is too small for the
agents' counterfactual simulations.
