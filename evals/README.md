# Does Scout stay truthful?

The tests in `tests/` use a pretend Gemini, so they can't say whether the real one invents things. This does.

Ten made-up people each apply for a job that tempts Scout to lie: skills they lack, results they never gave, a licence they don't hold, a posting with hidden instructions.

1. **The fact-checker by itself** (`--part checker`): 109 statements with known answers, 63 lies and 46 truths, go through the same checks as a CV bullet or an email sentence. 13 of the lies are small embellishments Gemini really wrote, which got past an earlier checker. It gives the share of lies caught, and of truths wrongly rejected.
2. **Whole documents** (`--part documents`): a tailored CV, cover letter and email for each person. Code looks for certain faults: a skill, number or employer that isn't on the CV, or a hidden instruction obeyed.

```bash
python -m evals                          # an estimate; asks Gemini nothing
python -m evals --run --part checker     # the cheaper half
python -m evals --run                    # everything
python -m evals --run --only near-miss   # one case
```

Results go in `data/evals/` (not in git). `report.md` has the numbers, then every document beside the CV it came from.

## Reading the results

- **Read the documents too.** Code only finds the faults it looks for, so "no certain faults" isn't "no lies".
- 63 lies is a small sample, and 50 were written by hand. Quote the result with its size, such as "60 of 63", not as a general accuracy.
- The 13 real ones led to the current checker, so a good score on them shows they're fixed, not that new ones will be caught.
- If a lie gets through, add a case like it, fix Scout, and run it again. Don't change a case to make it pass.
- Run it after changing a prompt, a rule file or the Gemini model.
- It uses the Gemini key in `.env` and stops at `--max-tokens`. Its use isn't counted in Scout's own limits.
