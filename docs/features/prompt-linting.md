# Prompt linting

`pbg lint` runs a set of static checks over a prompt and flags patterns that waste tokens or confuse the model.

## CLI

```bash
pbg lint prompts/*.md
```

Sample findings:

```text
prompts/review.md:12  W001  filler phrase "I would like you to"  (−6 tok)
prompts/review.md:34  W014  duplicate sentence from line 29      (−22 tok)
prompts/review.md:48  E002  nested JSON schema > 2 000 tok       (consider --compact)
```

## Severity

| Level | Meaning                                           | Exit code |
| ----- | ------------------------------------------------- | --------: |
| E     | Error — blows context or confuses schema parsing | 2         |
| W     | Warning — wastes tokens                           | 1         |
| I     | Info — stylistic / optional                       | 0         |

## Config

Create `.pbglint.toml` in your repo root:

```toml
[rules]
W001 = "warn"   # filler phrase
W002 = "off"    # passive voice
E001 = "error"  # unterminated fence
```

## CI gate

```yaml
- name: Lint prompts
  run: pbg lint prompts/ --max-warnings 0
```

See the full rule catalog in [`core/src/prompt_budget_guard/linter/rules/`](https://github.com/FasterApiWeb/prompt-budget-guard/tree/main/core/src/prompt_budget_guard).
