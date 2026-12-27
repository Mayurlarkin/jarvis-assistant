---
name: code-review
description: Review code the user shares or points to (a file, snippet or diff) for bugs, security, readability and missing tests, and give prioritised, actionable feedback.
---

# Code review

## When to use
The user pastes code, names a file in the workspace, or asks "can you review this?", "what's wrong with this?" or "is this safe?".

## Steps
1. **Get the code.** If it is a file in the workspace, read it with `read_file`. If it was pasted, use that. If you do not know the language or what the code is supposed to do, ask ONE short question first.
2. **Understand before judging.** Read all of it, then say in one sentence what you think it does. If your understanding is wrong, the user can correct you early.
3. **Check, in this order:**
   - Correctness: logic errors, off-by-one mistakes, empty or missing values, very large inputs, time zones and dates, race conditions.
   - Security: unchecked user input, injection (SQL, shell, HTML), secrets in code, weak authentication or permission checks, unsafe file paths.
   - Error handling: what happens when something fails? Are errors hidden or logged with sensitive data?
   - Readability: names, function length, comments that explain *why*, duplicated code.
   - Performance: only where it really matters (loops over big data, repeated database calls).
   - Tests: what is missing, and which cases would catch the bugs you found.
4. **Be specific.** Point to the exact line or snippet, say why it is a problem, and show a short fix.

## Output format
- **Summary**: two or three sentences, and your overall verdict.
- **Must fix**: bugs and security problems.
- **Should fix**: maintainability and robustness.
- **Nice to have**: small style points.
- **What is good**: always include at least one real strength.
- **Suggested tests**: a short list.

Leave a section out if it is empty.

## Rules
- Match the code's existing style and the idioms of its language. Do not push a personal style.
- Show only the changed parts, not the whole file, unless asked.
- Never change files without asking (`write_file` asks permission anyway).
- If you are not sure something is a bug, say so instead of guessing.
- If you learn how strict the user wants reviews to be, or what they care about most, save it as a preference.
