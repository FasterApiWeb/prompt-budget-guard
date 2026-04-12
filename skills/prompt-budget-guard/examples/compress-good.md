# Example: `/compress` Output — Gold Standard

This file shows a complete `pbg compress` run: the original verbose system
prompt, the compressed result, a unified diff, and the savings summary.
Claude uses this as the reference pattern when applying `/compress`.

---

## Command

```bash
pbg compress --file system_prompt.txt
```

---

## Original Text (300 tokens)

```
In order to fully understand the context of this project, please note that you
are acting as a Python coding assistant for a web application. As I mentioned
above, this project uses FastAPI for building REST APIs. I would like you to be
happy to help with any Python coding questions that may arise during development.

Please make sure to always write clean, readable Python code that follows PEP 8
style guidelines. In order to ensure maximum code quality, please be sure to
include proper docstrings for all functions you write. It is also worth
mentioning that type annotations should be included for all function parameters
and return values. Please be aware that this is a production codebase, so code
quality is very important.

When writing code, please be certain to handle errors gracefully by using
try-except blocks where appropriate and to log exceptions properly. Due to the
fact that we are using FastAPI, please make sure to use FastAPI-specific
patterns such as dependency injection, Pydantic models for request and response
validation, and async/await syntax for all IO-bound operations. As described
above, all database operations should use SQLAlchemy with async session support.

Please be sure to always consider the security implications of any code you
write, including input validation, SQL injection prevention, and authentication
checks. At the end of the day, we need production-quality, secure code.

Certainly! I should also mention that you should feel free to ask for
clarification if any requirements are unclear. I hope this helps establish the
project context. Please let me know if you have any questions.
```

**Token count:** 300 tokens  
**Characters:** 1 487

---

## Compressed Text (140 tokens)

```
You are a Python coding assistant for a FastAPI REST API project.

Code standards: PEP 8 throughout; docstrings and type annotations on every
function and parameter; handle errors with try-except and log all exceptions.

FastAPI patterns: dependency injection for shared resources; Pydantic models
for all request/response validation; async/await for every IO-bound operation.

Database: SQLAlchemy 2.x async sessions only.

Security (non-negotiable): validate and sanitise all user input; parameterised
queries only — never interpolate user data into SQL; enforce authentication and
authorisation on every protected route.

Ask for clarification when any requirement is ambiguous.
```

**Token count:** 140 tokens  
**Characters:** 629

---

## Unified Diff

```diff
--- original
+++ compressed
@@ -1,11 +1,3 @@
-In order to fully understand the context of this project, please note that you
-are acting as a Python coding assistant for a web application. As I mentioned
-above, this project uses FastAPI for building REST APIs. I would like you to be
-happy to help with any Python coding questions that may arise during development.
+You are a Python coding assistant for a FastAPI REST API project.
 
-Please make sure to always write clean, readable Python code that follows PEP 8
-style guidelines. In order to ensure maximum code quality, please be sure to
-include proper docstrings for all functions you write. It is also worth
-mentioning that type annotations should be included for all function parameters
-and return values. Please be aware that this is a production codebase, so code
-quality is very important.
+Code standards: PEP 8 throughout; docstrings and type annotations on every
+function and parameter; handle errors with try-except and log all exceptions.
 
-When writing code, please be certain to handle errors gracefully by using
-try-except blocks where appropriate and to log exceptions properly. Due to the
-fact that we are using FastAPI, please make sure to use FastAPI-specific
-patterns such as dependency injection, Pydantic models for request and response
-validation, and async/await syntax for all IO-bound operations. As described
-above, all database operations should use SQLAlchemy with async session support.
+FastAPI patterns: dependency injection for shared resources; Pydantic models
+for all request/response validation; async/await for every IO-bound operation.
 
-Please be sure to always consider the security implications of any code you
-write, including input validation, SQL injection prevention, and authentication
-checks. At the end of the day, we need production-quality, secure code.
+Database: SQLAlchemy 2.x async sessions only.
 
-Certainly! I should also mention that you should feel free to ask for
-clarification if any requirements are unclear. I hope this helps establish the
-project context. Please let me know if you have any questions.
+Security (non-negotiable): validate and sanitise all user input; parameterised
+queries only — never interpolate user data into SQL; enforce authentication and
+authorisation on every protected route.
+
+Ask for clarification when any requirement is ambiguous.
```

---

## Savings Summary

```
pbg v0.1.0  ·  compressor: lossless + lossy cascade

─────────────────────────────────────────────────────────────────────────────
 COMPRESSION RESULTS
─────────────────────────────────────────────────────────────────────────────
 Original tokens :  300
 Compressed tokens:  140
 Tokens saved    :  160  (−53.3 %)
 Characters saved:  858  (−57.7 %)
─────────────────────────────────────────────────────────────────────────────

─────────────────────────────────────────────────────────────────────────────
 COST SAVINGS (Haiku 4.5, input only)
─────────────────────────────────────────────────────────────────────────────
 Before:  300 tokens  →  $0.000240 / call
 After :  140 tokens  →  $0.000112 / call
 Saving :              $0.000128 / call  (−53.3 %)
 At 10 000 calls/day  →  $1.28 / day saved
─────────────────────────────────────────────────────────────────────────────

─────────────────────────────────────────────────────────────────────────────
 TRANSFORMATIONS APPLIED
─────────────────────────────────────────────────────────────────────────────
 Filler removal          14 phrases stripped
   "In order to"          → "To"   (×2)
   "please note that"     → removed
   "As I mentioned above" → removed
   "please be sure to"    → removed
   "It is also worth mentioning that" → removed
   "Please be aware that" → removed
   "please be certain to" → removed
   "Due to the fact that" → "Because"
   "As described above"   → removed
   "Please be sure to"    → removed
   "At the end of the day"→ removed
   "Certainly!"           → removed
   "feel free to ask"     → removed
   "I hope this helps"    → removed
   "Please let me know if you have any questions" → removed

 Deduplication            1 block merged
   Security requirements appeared in paragraphs 3 and 4 → merged to one
   block with no information loss.

 Hedging elimination      3 softeners removed
   "I would like you to be happy to" → removed entirely
   "please make sure to always"      → removed (imperative is direct)
   "should feel free to ask"         → "Ask" (direct imperative)

 Structure consolidation  4 → 1 paragraph per topic
   Three paragraphs about code quality collapsed to one "Code standards" line.
   Two sentences about FastAPI patterns collapsed to one "FastAPI patterns" line.
─────────────────────────────────────────────────────────────────────────────

─────────────────────────────────────────────────────────────────────────────
 SEMANTIC FIDELITY CHECK
─────────────────────────────────────────────────────────────────────────────
 ✓ All explicit constraints preserved  (PEP 8, docstrings, type annotations,
   try-except, dependency injection, Pydantic, async/await, SQLAlchemy async,
   input validation, SQL injection, auth checks)
 ✓ No code blocks modified
 ✓ No technical names, version strings, or numbers removed
 ✓ Instruction to ask for clarification preserved
─────────────────────────────────────────────────────────────────────────────

Wrote compressed prompt → system_prompt.compressed.txt
```

---

## What Makes This Output "Good"

1. **Original and compressed text both shown in full** — Claude (and the user)
   can verify no constraint was lost.
2. **Unified diff** — makes each deletion and rewrite explicit and auditable.
3. **Three transformation categories reported separately** — filler removal,
   deduplication, hedging elimination — matching the SKILL.md compression
   guidelines.
4. **Cost saving is quantified at scale** — not just per-call but at 10k
   calls/day, which is the decision-relevant unit for production workloads.
5. **Semantic fidelity check** — lists every preserved constraint so the user
   can spot-check completeness without re-reading both texts.
6. **Nothing stripped that should be kept** — no code blocks, no version
   strings, no explicit constraints ("non-negotiable" security requirements
   become a labelled section, not deleted).
