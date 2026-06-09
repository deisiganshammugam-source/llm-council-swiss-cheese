---
name: llm-council
description: >-
  Convene a council of rival frontier models (GPT via your ChatGPT subscription,
  Claude via the local Claude plan, and optionally Gemini via Google's free
  tier) to review a document or answer a question, with the models
  cross-examining each other and a chairman synthesizing one consolidated
  result. Members run as official vendor CLIs (codex/claude/gemini), so it uses
  subscriptions you already pay for instead of metered pay-per-use APIs. Use
  this when the user says things like "use the LLM council to review this",
  "have the council review <file>", "ask the council ...", "get a second opinion
  from the council", "what does the council think", or otherwise wants multiple
  top AI models to independently critique a draft, paper, paragraph, or
  argument, or to cross-check a question. Good for reviewing reports, MEM drafts,
  policy notes, book chapters, and any writing where a diverse panel of models
  catching each other's mistakes adds value.
---

# LLM Council

Run a panel of frontier models to review the user's work or answer a question,
then present one consolidated result. The heavy lifting is in `council.py` (this
folder); your job is to point it at the right content, run it, and present the
output well.

Members run as **official vendor CLIs authenticated by subscription**, not
metered HTTP APIs:

- `codex`    -> GPT, via the user's ChatGPT Plus/Pro subscription (OAuth login)
- `claude`   -> Claude, via the Claude plan on this machine
- `deepseek` -> DeepSeek V3, via its OpenAI-compatible API (DEEPSEEK_API_KEY in
                the skill `.env`; prepaid, very cheap). The one metered member.
- `gemini`   -> Gemini 2.5 Flash, via a free Google AI Studio key (GEMINI_API_KEY
                in the skill `.env`) — optional, free tier (rate-limited)

Members whose CLI/key is not available are skipped automatically. There is
no per-token bill; cost is just the user's existing subscription/free-tier quota
(which has rate limits). The old metered-API version is kept as
`council_openrouter.py.bak`.

## When to use

Trigger on phrasings such as: "use the LLM council to review this", "have the
council look at <file>", "ask the council ...", "council review", "second
opinion from the council". This is heavier than a single answer (it runs several
CLI calls and can take a few minutes), so don't use it for quick one-off
questions.

## How to run it

The script lives at `~/.claude/skills/llm-council/council.py`. Always invoke it
with the system `python3` (no venv, no dependencies). Run it from a neutral
directory like `/tmp` so the agentic CLIs don't scan the current project.

1. **Pick the mode.**
   - Reviewing a document, draft, paragraph, or argument -> `review`.
   - Answering an open question not tied to a file -> `ask`.

2. **Locate the content.**
   - A named file: pass `--input <path>` (resolve relative paths against the
     current working directory).
   - The user's current editor selection or "this" referring to a snippet:
     write it to a temp file or pass it via `--text "..."` (quote-safe) or pipe
     it on stdin.
   - A question: pass `--question "..."`.
   - If it is genuinely unclear what "this" refers to, ask one short clarifying
     question first.

3. **Optional focus.** If the user asked for a specific angle ("check the data",
   "stress-test the policy logic", "is the Malay phrasing natural"), pass it via
   `--focus "..."`.

4. **Run it** (it can take 1-4 minutes; use a generous Bash timeout, e.g. 480s):

   ```bash
   python3 ~/.claude/skills/llm-council/council.py review --input <file> --focus "<optional>"
   python3 ~/.claude/skills/llm-council/council.py ask --question "<question>"
   ```

   For a faster run that skips the cross-examination stage, add `--no-rank`.

## Presenting the result

The script prints Markdown to stdout with these sections: the **Consolidated
Review / Final Answer** (chairman), the **council ranking**, the **individual
reviews/answers**, and the **cross-examination**.

- Lead with the **Consolidated Review / Final Answer** verbatim (or lightly
  formatted). That is the main thing the user wants.
- Then briefly mention the **council ranking** if present (which member the panel
  rated most useful), and note any members that dropped out.
- Do **not** dump all the individual reviews by default. Offer them: "I can show
  you each model's full review if you want the detail." Show them on request.
- If the user is working on a draft, offer to apply the priority fixes.

## Notes

- **Cost / limits:** no metered charges; runs draw on the user's ChatGPT and
  Claude subscription quotas (and Gemini free tier), which have rate limits. For
  long documents, suggest running one section/chapter at a time.
- **Lineup:** the council members and chairman are configured in the `MEMBERS` /
  `DEFAULT_COUNCIL` / `DEFAULT_CHAIRMAN` block near the top of `council.py`.
  Override per-run with `--members codex,claude,gemini` and `--chairman <name>`.
- **Adding Gemini (free):** create a free API key at aistudio.google.com/apikey
  (no billing) and put it in the skill `.env` as `GEMINI_API_KEY=...`; it then
  joins the council automatically. Until then the council runs without it.
- **Auth:** members authenticate through each CLI's own login (`codex login`,
  the Claude plan already active here, `gemini` login). No API keys in this
  folder are used anymore; the old `.env` `OPENROUTER_API_KEY` is obsolete and
  can be deleted.
- **Health check:** `python3 ~/.claude/skills/llm-council/council.py check`
  reports which members are installed and responding.
