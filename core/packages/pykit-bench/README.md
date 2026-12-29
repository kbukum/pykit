# pykit-bench

Generic accuracy benchmarking framework for ML model evaluation with pluggable metrics, dataset loading, reporting, and visualization.

## Installation

See [Install](../../../README.md#install).

## Quick Start

```python
import io
from pathlib import Path

from pykit_bench import BenchRunner, EvaluatorFunc, GenericDatasetLoader, Prediction, RunOptions
from pykit_bench.metric import MetricSuite, binary_classification
from pykit_bench.report_gen import MarkdownReporter


async def classify(data: bytes) -> Prediction[str]:
    return Prediction(label="positive", score=0.9)  # call your model here


# tests/dataset/manifest.json lists the labeled samples
loader = GenericDatasetLoader(Path("tests/dataset"), mapper=str)

runner = (
    BenchRunner[str]()
    .register("model_v1", EvaluatorFunc("model_v1", classify), tier=1)
    .with_metrics(MetricSuite([binary_classification("positive")]))
)
result = await runner.run(loader, RunOptions(tag="nightly"))

report = io.StringIO()
MarkdownReporter().generate(report, result)
print(report.getvalue())
```

## Key Components

- **BenchRunner** — Runs registered evaluator branches against a labeled dataset with bounded concurrency
- **GenericDatasetLoader / DatasetManifest / Sample** — Load and validate datasets from `manifest.json` and files on disk
- **pykit_bench.metric** — Classification, probability, regression, matching, and ranking metrics behind the `Metric[L]` protocol
- **pykit_bench.report_gen** — Markdown, JSON, CSV, JUnit, table, and Vega-Lite reporters
- **FileRunStorage / BenchRunComparator** — Persist and compare runs over time

## Dependencies

- `pydantic` — Data validation and serialization

## See Also

- [Main pykit README](../../../README.md)
- [tests/](tests/) — additional usage examples
