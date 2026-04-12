# Compression Patterns

Filler-phrase substitution table used by `scripts/compress.py` and by Claude
when applying the `/compress` command.

**Format:** `pattern | replacement`  — use `REMOVE` when the phrase should be
deleted with no replacement.  Patterns are matched **case-insensitively**;
longest patterns are tried first to prevent partial-phrase collisions.
Code blocks, URLs, quoted strings, and bare numbers are **never** modified.

---

## Politeness / Preamble Openers

| Pattern | Replacement |
|---|---|
| `I would like you to` | REMOVE |
| `I'd like you to` | REMOVE |
| `I would be happy to` | REMOVE |
| `I'd be happy to` | REMOVE |
| `I am going to` | REMOVE |
| `I'm going to` | REMOVE |
| `I just wanted to` | REMOVE |
| `I want to make sure that` | REMOVE |
| `I want to ensure that` | REMOVE |
| `I should mention that` | REMOVE |
| `Let me explain` | REMOVE |
| `Allow me to explain` | REMOVE |
| `Certainly!` | REMOVE |
| `Of course!` | REMOVE |
| `Sure thing!` | REMOVE |
| `Absolutely!` | REMOVE |
| `Great question!` | REMOVE |
| `That's a great question` | REMOVE |
| `Feel free to` | REMOVE |
| `Feel free to ask` | REMOVE |

---

## Emphasis / Attention Markers

| Pattern | Replacement |
|---|---|
| `It is important to note that` | `Note:` |
| `It is important to` | REMOVE |
| `It is important that` | REMOVE |
| `It should be noted that` | `Note:` |
| `It is worth noting that` | `Note:` |
| `It is worth mentioning that` | `Note:` |
| `It's worth pointing out that` | `Note:` |
| `You should note that` | `Note:` |
| `Please note that` | `Note:` |
| `Please be aware that` | REMOVE |
| `Please be advised that` | REMOVE |
| `Please keep in mind that` | REMOVE |
| `Keep in mind that` | REMOVE |
| `Bear in mind that` | REMOVE |
| `make sure to` | REMOVE |
| `be sure to` | REMOVE |

---

## Back-Reference / Repetition Markers

| Pattern | Replacement |
|---|---|
| `As mentioned above` | REMOVE |
| `As I mentioned` | REMOVE |
| `As noted above` | REMOVE |
| `As described above` | REMOVE |
| `As previously stated` | REMOVE |
| `As you can see` | REMOVE |
| `As stated earlier` | REMOVE |
| `As we discussed earlier` | REMOVE |
| `As we discussed` | REMOVE |
| `As I said` | REMOVE |
| `Referring back to` | REMOVE |

---

## Verbose Connectives

| Pattern | Replacement |
|---|---|
| `In order to` | `To` |
| `In order for` | `For` |
| `For the purpose of` | `For` |
| `With the goal of` | `To` |
| `Due to the fact that` | `Because` |
| `In the event that` | `If` |
| `In the case that` | `If` |
| `In cases where` | `When` |
| `At this point in time` | `Now` |
| `At the present time` | `Now` |
| `At this time` | `Now` |
| `On a regular basis` | `Regularly` |
| `In a timely manner` | `Promptly` |
| `Prior to` | `Before` |
| `Subsequent to` | `After` |
| `With regard to` | `Regarding` |
| `With respect to` | `Regarding` |
| `In terms of` | REMOVE |
| `In the context of` | `In` |
| `Going forward` | REMOVE |
| `At the end of the day` | REMOVE |
| `All things considered` | REMOVE |

---

## Hedging / Softeners

| Pattern | Replacement |
|---|---|
| `could potentially` | `can` |
| `might want to consider` | `should` |
| `may potentially` | `may` |
| `would potentially` | `would` |
| `it is possible that` | `possibly` |
| `there is a possibility that` | `possibly` |
| `it seems like` | REMOVE |
| `it appears that` | REMOVE |
| `needless to say` | REMOVE |
| `it goes without saying that` | REMOVE |
| `without further ado` | REMOVE |
| `for all intents and purposes` | REMOVE |

---

## Filler Adverbs / Discourse Markers

| Pattern | Replacement |
|---|---|
| `Basically` | REMOVE |
| `Essentially` | REMOVE |
| `Simply put` | REMOVE |
| `To be honest` | REMOVE |
| `Honestly` | REMOVE |
| `Frankly` | REMOVE |
| `To put it simply` | REMOVE |
| `Generally speaking` | REMOVE |
| `In general` | REMOVE |
| `In fact` | REMOVE |
| `As a matter of fact` | REMOVE |
| `To be fair` | REMOVE |
| `Interestingly enough` | REMOVE |

---

## Closing Pleasantries

| Pattern | Replacement |
|---|---|
| `I hope this helps` | REMOVE |
| `I hope that helps` | REMOVE |
| `Does that make sense` | REMOVE |
| `Does that make sense?` | REMOVE |
| `Let me know if you have any questions` | REMOVE |
| `Please let me know if you have any questions` | REMOVE |
| `Don't hesitate to ask` | REMOVE |
| `Feel free to ask any questions` | REMOVE |
| `If you have any further questions` | REMOVE |
| `Happy to help with anything else` | REMOVE |

---

## Notes

- Total patterns: 100+.  The script sorts by descending length before matching
  so that longer phrases are consumed before any overlapping shorter sub-phrase.
- Sentence-boundary cleanup runs after substitutions: double spaces are
  collapsed, orphaned punctuation (`, ,`, `. .`) is corrected, and leading/
  trailing whitespace is stripped.
- Hedging replacements in the table above supersede the hardcoded fallbacks in
  `compress.py`; the table is the authoritative source.
