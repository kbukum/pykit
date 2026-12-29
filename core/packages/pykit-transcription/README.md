# pykit-transcription

Plan chunks, run parallel transcription, and merge results through a backend-agnostic API.

## Installation

See [Install](../../../README.md#install).

## Quick start

```python
from pykit_transcription import ChunkedTranscriber, Language, TranscriptionConfig

config = TranscriptionConfig(language=Language.ENGLISH, chunk_duration_secs=600)
transcriber = ChunkedTranscriber(backend=my_whisper_backend, config=config)
result = await transcriber.transcribe("/path/to/audio.wav", duration_secs=1800.0)
```

## Core APIs

| Module | Responsibility |
| --- | --- |
| `types` | Core types such as `TranscriptSegment`, `TranscriptResult`, `TranscriptionConfig`, and `Language` |
| `protocol` | `TranscriptionBackend` protocol for pluggable engines |
| `chunking` | `plan_chunks()` and `merge_segments()` helpers |
| `orchestrator` | `ChunkedTranscriber` for parallel execution and progress reporting |

## Notes

- Works with any backend that implements `TranscriptionBackend`; each call receives the source path and the `ChunkPlan` range to transcribe.
- `ChunkedTranscriber.transcribe()` supports optional duration, silence-point, and progress-callback inputs. Ranges that fail are listed in `TranscriptResult.failed_chunks`.
- `pykit-transcription` depends only on `pykit-errors`.

## See also

- [Main pykit README](../../../README.md)
- [tests/](tests/)
