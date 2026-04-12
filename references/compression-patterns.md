# Compression Patterns

Filler phrases stripped by `scripts/compress.py` (Rule 1).
Format: bullet lines with **quoted** phrases are parsed directly.
Unquoted bullets with multiple words are also parsed as phrases.

---

## Filler Phrases

Phrases that add verbosity without semantic content. Removed entirely.

### Politeness / Preamble Openers

- "I would like you to"
- "I would be happy to"
- "I'd be happy to"
- "I'm going to"
- "I just wanted to"
- "I want to make sure that"
- "I want to ensure that"
- "Please note that"
- "Feel free to"
- "Feel free to ask any questions"
- "Let me explain"

### Emphasis / Attention Markers

- "It is important to"
- "It is important that"
- "It should be noted that"
- "It is worth noting that"
- "You should note that"
- "Please be aware that"
- "Please be advised that"
- "Please keep in mind that"
- "Keep in mind that"

### Reference / Repetition Markers

- "As mentioned above"
- "As I mentioned"
- "As noted above"
- "As described above"
- "As previously stated"
- "As you can see"
- "As stated earlier"

### Transition Filler

- "In order to"
- "In order for"
- "For the purpose of"
- "With the goal of"

### Closing Pleasantries

- "I hope this helps"
- "I hope that helps"
- "Does that make sense"
- "Let me know if you have any questions"
- "Please let me know if you have any questions"
- "Don't hesitate to ask"

### Filler Adverbs / Openers

- "Basically"
- "Essentially"
- "Simply put"
- "To be honest"
- "Honestly"
- "Frankly"
- "To put it simply"

---

## Notes

- Patterns are matched **case-insensitively**.
- Longest patterns are tried first to avoid partial-phrase collisions.
- Code blocks, URLs, and numbers are **never** modified.
- Hedging replacements (Rule 4) are hardcoded in the script:
  `"could potentially"` → `"can"`, `"might want to consider"` → `"should"`, etc.
