# Example: `/pack` Output — Gold Standard

This file shows a complete `pbg pack` run for a realistic 8-file Python
project packed into a 6 000-token budget. Claude uses this as the reference
pattern when producing `/pack` output or explaining packing decisions.

---

## Command

```bash
pbg pack src/**/*.py --budget 6000 --query "user authentication JWT middleware"
```

---

## Project File Tree

```
src/
├── config.py                    (global app settings)
├── auth/
│   ├── middleware.py            (request auth middleware)
│   └── jwt.py                  (JWT encode/decode helpers)
├── models/
│   └── user.py                 (SQLAlchemy User model)
├── api/
│   └── routes.py               (FastAPI route definitions)
├── utils/
│   └── validators.py           (Pydantic input validators)
├── tests/
│   └── test_auth.py            (pytest auth test suite)
└── migrations/
    └── 0001_initial.py         (Alembic migration)
```

---

## Full CLI Output

```
pbg v0.1.0  ·  ranker: BM25  ·  query: "user authentication JWT middleware"

─────────────────────────────────────────────────────────────────────────────
 RELEVANCE RANKING  (8 files scored against query)
─────────────────────────────────────────────────────────────────────────────
 Rank  File                          Tokens   Score   Decision
 ────  ────────────────────────────  ───────  ──────  ────────
   1   src/config.py                    420    0.97   INCLUDED   ✓
   2   src/auth/middleware.py          1 180    0.95   INCLUDED   ✓
   3   src/auth/jwt.py                   890    0.92   INCLUDED   ✓
   4   src/models/user.py                750    0.88   INCLUDED   ✓
   5   src/api/routes.py               1 420    0.84   INCLUDED   ✓
   6   src/utils/validators.py           680    0.71   INCLUDED   ✓
   7   src/tests/test_auth.py          2 100    0.45   DROPPED    ✗  (budget full)
   8   src/migrations/0001_initial.py  1 850    0.22   DROPPED    ✗  (budget full)
─────────────────────────────────────────────────────────────────────────────

─────────────────────────────────────────────────────────────────────────────
 PACK RESULT
─────────────────────────────────────────────────────────────────────────────
 Included :  6 / 8 files    5 340 tokens
 Dropped  :  2 / 8 files    3 950 tokens
 Budget   :  6 000 tokens
 Remaining:    660 tokens
─────────────────────────────────────────────────────────────────────────────

─────────────────────────────────────────────────────────────────────────────
 BUDGET UTILISATION
─────────────────────────────────────────────────────────────────────────────
 ████████████████████████████████████████░░░░░░░░  89 %   5 340 / 6 000
 (660 tokens headroom — fits ~1 additional page of prose)
─────────────────────────────────────────────────────────────────────────────

─────────────────────────────────────────────────────────────────────────────
 DROPPED FILES
─────────────────────────────────────────────────────────────────────────────
 src/tests/test_auth.py          2 100 tokens  [score 0.45]
   → Test suite; high token cost, moderate relevance to the query.
     Run with --include-tests to force-include.

 src/migrations/0001_initial.py  1 850 tokens  [score 0.22]
   → Migration history; low query relevance, rarely needed for code tasks.
     Run with --include-migrations to force-include.
─────────────────────────────────────────────────────────────────────────────

─────────────────────────────────────────────────────────────────────────────
 RECOMMENDATIONS
─────────────────────────────────────────────────────────────────────────────
 📌 Pin config.py to every pack run for this project.

    config.py has the highest BM25 score (0.97) of all files yet is the
    smallest file (420 tokens). It contains the JWT secret key, token TTL,
    database URL, Redis config, and CORS origins — values referenced by
    every other included file. Excluding it from a future pack would silently
    break context for auth/middleware.py, auth/jwt.py, and api/routes.py.

    Add to your pbg.toml or .pbg config:
      [pack]
      always_include = ["src/config.py"]

    Or pin it at the CLI:
      pbg pack src/**/*.py --budget 6000 --pin src/config.py \
          --query "user authentication JWT middleware"

 💡 Increase budget to 8 100 to include the test suite.
    tests/test_auth.py (2 100 tokens, score 0.45) is currently dropped.
    Adding it would give Claude access to the expected behaviour contracts
    alongside the implementation — useful for debugging or refactoring tasks.
─────────────────────────────────────────────────────────────────────────────

─────────────────────────────────────────────────────────────────────────────
 COST PREVIEW  (packed context, Haiku 4.5)
─────────────────────────────────────────────────────────────────────────────
 Input cost  :  5 340 tokens × $0.80/1M  =  $0.004272
 Window fill :  5 340 / 200 000          =     2.67 %   ✓ Normal
─────────────────────────────────────────────────────────────────────────────
```

---

## Per-File Breakdown

| File | Tokens | BM25 Score | Included | Cumulative |
|---|---|---|---|---|
| `src/config.py` | 420 | 0.97 | ✓ | 420 |
| `src/auth/middleware.py` | 1 180 | 0.95 | ✓ | 1 600 |
| `src/auth/jwt.py` | 890 | 0.92 | ✓ | 2 490 |
| `src/models/user.py` | 750 | 0.88 | ✓ | 3 240 |
| `src/api/routes.py` | 1 420 | 0.84 | ✓ | 4 660 |
| `src/utils/validators.py` | 680 | 0.71 | ✓ | 5 340 |
| `src/tests/test_auth.py` | 2 100 | 0.45 | ✗ | — |
| `src/migrations/0001_initial.py` | 1 850 | 0.22 | ✗ | — |

---

## What Makes This Output "Good"

1. **Relevance scores are shown per file** — BM25 scores (0.00–1.00) let the
   user verify the ranking and understand *why* each file was included or
   dropped; they are not hidden implementation details.

2. **Decision column is explicit** — `INCLUDED ✓` / `DROPPED ✗` on every
   row avoids ambiguity; the user sees all 8 files, not just the 6 included.

3. **Cumulative token accounting** — the running total in the breakdown table
   shows exactly where the budget was consumed, making it easy to swap files.

4. **Budget utilisation bar** — the ASCII progress bar gives instant visual
   feedback on headroom; "89 %" is more scannable than "5 340 / 6 000".

5. **Dropped-file rationale** — each dropped file gets one sentence explaining
   *why* it scored low and how to override (`--include-tests`), so the output
   is actionable, not just informational.

6. **config.py pin recommendation is specific** — it names the exact setting
   (`always_include`), the file (`src/config.py`), *why* it matters (JWT
   secret, DB URL etc.), and the consequence of omitting it (broken context
   for three other files). This is the most important recommendation in a
   pack run.

7. **Cost preview is included** — packing is a precursor to an API call, so
   the user sees the input cost for the packed context without a separate
   `pbg estimate` invocation.
