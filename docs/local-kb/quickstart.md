<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: MIT
-->

# Quick Start — Deploy the Local RAG Database

The fastest way to stand up the Local RAG documentation database on a
**connected machine** (internet available) — three steps. If you need a
fully air-gapped install using a transfer bundle, use
[RAG Database Setup](README.md) instead.

> **What you'll end up with**
>
> A local `amd-embedded-doc-search` stack (vector database + embedding model + MCP
> server) running in Docker, exposing a `vivado_doc_search` tool your AI
> assistant can call — with no documentation queries leaving your machine.

## a. Install Docker

Install Docker Desktop (Windows) or Docker Engine + Compose plugin
(Linux): <https://docs.docker.com/get-started/get-docker/>

Verify it's working:

```bash
docker ps
docker compose version
```

## b. Download and extract the package

Download **one** variant of the AMD Embedded Local Knowledge Base package
supplied for your entitlement. Variants are named after their embedding
model, for example `embeddinggemma-*` or `qwen3-embedding-0.6b`, and differ
only by that model and the documentation snapshot built for it. The archive
name changes from build to build, and the archive has no wrapping folder, so
extract the file you downloaded into a new, empty directory:

```bash
mkdir doc-search
tar xzf <package>.tar.gz -C doc-search
```

## c. Follow the package's README

`doc-search/README.md` is written for that package. It explains how to
configure and start the stack, check that it works, connect your AI
assistant, and troubleshoot it.

## Where to go next

- **Fully air-gapped install** (transfer bundle, two phases) → [RAG Database Setup](README.md)
- **Use it with a cloud model** (no GPU needed) → [Frontier Model (Cloud)](frontier-model.md)
- **Use it with a local, offline LLM** → [Local LLM (Air-Gapped)](local-llm.md)

---

<p class="sphinxhide" align="center"><sub>Copyright © 2026 Advanced Micro Devices, Inc</sub></p>
<p class="sphinxhide" align="center"><sup><a href="https://www.amd.com/en/corporate/copyright">Terms and Conditions</a></sup></p>
