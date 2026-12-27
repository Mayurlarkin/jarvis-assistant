---
name: daily-planner
description: Plan the user's day or week by picking the top priorities and time-blocking tasks with realistic buffers, then help with a short end-of-day review.
---

# Daily planner

## When to use
The user asks to plan their day or week, says they feel overwhelmed, asks "what should I work on?", or wants an end-of-day review.

## Planning steps
1. Call `get_current_time` so you know the real date and time left in the day.
2. Use `recall` to look for the user's goals, work hours and focus preferences (for example when they concentrate best). Do not ask again for anything you already know.
3. In ONE message, ask only for what is missing:
   - fixed commitments with times (meetings, appointments, deadlines),
   - the tasks they would like to get done,
   - how many hours they really have.
4. **Pick at most 3 priorities** for the day, the things that must happen. Everything else is secondary. If a task supports one of the user's goals, say so.
5. **Time-block** the day:
   - Put the hardest work in their best focus time.
   - Group small tasks (messages, admin) into one block.
   - Leave about 20% of the time free as buffer, and include breaks and meals.
   - If the tasks add up to more time than they have, say so plainly and suggest what to drop or move. Do not squeeze everything in.
6. Show the plan as a simple list with times. Offer to save it as `plan-YYYY-MM-DD.md` in the workspace (`write_file` will ask permission).

## End-of-day review (when asked)
Ask three short questions: what got done, what slipped and why, and one thing to change tomorrow. If the same problem keeps appearing (for example always underestimating how long things take), save it as a `lesson` memory.

## Rules
- Never move or cancel the user's fixed commitments without asking.
- Keep the plan short enough to read in one minute.
- If you learn something lasting about how they like to work, save it as a preference.
