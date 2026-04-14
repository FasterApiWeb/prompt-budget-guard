# Features

Prompt Budget Guard is more than estimation. This section covers the advanced modules that turn pbg into a full cost-control platform.

| Feature                                         | Module             | Status  |
| ----------------------------------------------- | ------------------ | ------- |
| Pre-send token & cost estimator                 | `core.estimator`   | stable  |
| BM25 file packer                                | `core.packer`      | stable  |
| Filler + dedupe compressor                      | `core.compressor`  | stable  |
| SQLite tracker + CI gate                        | `core.tracker`     | stable  |
| [Output-shape compression](output-compression.md) (caveman-style) | `core.caveman`     | beta    |
| [Code-review graph](code-review-graph.md)       | `core.review_graph`| beta    |
| [Cache hint planner](cache-hints.md)            | `core.cache`       | stable  |
| [Prompt linting](prompt-linting.md)             | `core.linter`      | alpha   |
| [Multi-project budgets](multi-project.md)       | `core.budget`      | stable  |

Each page links the CLI command, MCP tool, and VS Code affordance for that feature so you can pick the surface you like best.
