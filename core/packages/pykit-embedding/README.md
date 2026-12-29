# pykit-embedding

Canonical embedding abstractions with multimodal inputs, model echo, usage accounting, distance metrics, and a deterministic in-memory adapter for tests.

## Installation

See [Install](../../../README.md#install).

## Quick start

```python
import asyncio
from pykit_ai import Model
from pykit_embedding import EmbedRequest, InMemoryProvider, Text

async def main():
    provider = InMemoryProvider(dimensions=4)
    response = await provider.embed(
        EmbedRequest(model=Model(name="test-embedding"), inputs=[Text(text="hello")])
    )
    vector = response.embeddings[0].vector
    print(f"Embedding ({len(vector)}d): {vector}")

asyncio.run(main())
```

## Provider placement

`pykit-embedding` owns only the abstraction and the lean deterministic in-memory adapter. Vendor backends live in split packages such as `pykit-llm-openai`, `pykit-llm-anthropic`, and `pykit-llm-gemini`, and opt in through explicit caller wiring. Self-hosted model-serving integration should bridge `pykit_embedding.Provider` to `pykit_inference.Inference` instead of duplicating Triton, vLLM, or TGI adapter code.

## Key components

- `Provider` — protocol with `embed(EmbedRequest)` and `embed_batch(list[EmbedRequest])`.
- `EmbedRequest` — `model`, multimodal `inputs`, and provider-specific `options`.
- `EmbedResponse` — `embeddings`, served `model`, and `pykit_ai.Usage`.
- `Embedding` — vector, dimensions, and zero-based input index.
- `Text`, `Image`, `Audio`, `Video` — discriminated input variants.
- `InMemoryProvider` — deterministic in-memory adapter for unit tests.

## Architecture

```mermaid
flowchart TD
  EMB[pykit-embedding]
  TYP[types]
  PROV[provider protocol]
  AI[imports pykit-ai]
  MEM[in-memory provider]
  LPROV[vendor adapters in split pykit-llm-* packages]
  INF[optional bridge via pykit-inference]

  EMB --> TYP
  EMB --> PROV
  EMB --> AI
  MEM --> PROV
  LPROV --> PROV
  INF --> PROV
```
