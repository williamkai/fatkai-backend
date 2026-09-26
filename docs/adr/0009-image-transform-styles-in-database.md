# Image Transform Styles Live in the Database and Jobs Snapshot Their Generation Params

Supersedes the "fixed styles in `workers/image_toon/presets.toml` plus the `ImageTransformStyle` enum" decision recorded in `docs/planning/image-transform-engine.md` (2026-09-25). ADR-0008 (separate worker, Redis Streams, shared `uploads`) still holds.

## Decision

A **Style** is a database row (`image_transform_styles`) managed by admins at runtime: a code, display name, description, active flag, sort order, and a JSONB **Generation Params** object (base model filename, LoRAs with scales, prompt, negative prompt, strength, steps, guidance scale, size, seed, clip skip, scheduler). Adding or tuning a Style needs no code change, migration, or deploy.

When a Job is created, the API resolves the full Generation Params — the Style's params, overridden by the User's allowed adjustments, with a concrete seed — and stores that snapshot on the Job (`image_transform_jobs.params`). The job message (contract v2) carries the snapshot, so the worker executes exactly what it receives and has no Style configuration of its own. Editing or deleting a Style never changes past Jobs.

Users may adjust `strength`, `steps`, `guidance_scale`, and `seed` within global bounds (API constants, exposed to clients through `GET /image-transforms/options`). `size`, models, prompts, clip skip, and scheduler stay admin-only: size and model choice dominate CPU time and memory on the shared single worker, and free-text prompts would bypass content control (the safety checker is off).

An admin **Trial Run** is an ordinary Job owned by the admin, flagged `is_trial`, with no Style and arbitrary valid Generation Params. It replaces SSH-plus-`make tune-image-toon` for tuning on the server.

The worker publishes a **Model Inventory** (the `.safetensors` files in its models directory, classified as checkpoint or LoRA and as SD 1.5 or not, with suggested trigger tags from LoRA training metadata) to a Redis key with a TTL. Admin Style and Trial Run writes require every referenced file to be present in the inventory as a compatible SD 1.5 file of the right kind; a missing inventory (worker off) blocks those writes. Model files are still placed on the server manually; worker-side download remains planned work.

Generation Params are ML hyperparameters passed through to the worker, not business quantities, so they are JSON floats rather than the Decimal path used for accounting and nutrition.

## Consequences

- `ImageTransformStyle` enum, `presets.toml` as the production source, and the enum-vs-presets consistency test are removed. Existing `cartoon` and `illustration` become seeded Style rows; existing Jobs are linked by code.
- Job message contract moves to v2; the worker no longer accepts v1. Jobs queued in v1 during the deploy go to the dead-letter stream and end as timeout failures.
- A Style referencing a file later removed from the server fails at job time with a readable error.
- Larger user-chosen `steps` and `strength` lengthen jobs, so user limits stay narrow (steps ≤ 30, strength ≤ 0.6) and the timeout counts processing from the worker's `started` report (1 hour) separately from queueing (24 hours); a creation-based timeout let long jobs cascade into failures for everything queued behind them.

Reconsider if Users need free prompts, if multiple worker types need different parameter schemas (then version Generation Params per engine), or if model files must be managed from the UI.
