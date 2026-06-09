# LLM Council — The Swiss Cheese Model to Catch Errors and Hallucinations

Convene a council of rival frontier models (GPT, Claude, DeepSeek, Gemini) to review your work or answer a question. Each model answers independently, then they cross-examine each other, and finally a "chairman" model synthesizes one consolidated result.

**▶ [Open the visual schematic](https://deisiganshammugam-source.github.io/llm-council-swiss-cheese/)** — a clickable diagram of the whole pipeline.

---

## Why this works: the Swiss cheese model

Picture a single slice of Swiss cheese. It has holes. Any one model, no matter how good, has holes too: blind spots, weak reasoning, the occasional confident hallucination. Ask it once and an error can pass straight through a hole.

Now stack several slices. The holes rarely line up. For a mistake to reach you, it has to pass through a hole in *every* slice at once, and the more slices you add, the less likely that is. Each model is one slice; stacking them, and having each one inspect the others, is what makes a wrong answer struggle to survive to the final output.

That is the whole idea. Diversity of models is the point, not redundancy: different training data, different failure modes, different holes.

## The lineup, and the cost philosophy

The council deliberately mixes what you already pay for with what is free or cheap:

- **GPT** runs on your **ChatGPT subscription** (via the Codex CLI).
- **Claude** runs on your **Claude plan** (via the Claude Code CLI). Claude is also the default chairman.
- **Gemini** runs on the **free tier** (a free Google AI Studio key). It is a smaller, faster model, and that is fine. A smaller slice still catches holes the bigger slices miss, and free diversity is still diversity.
- **DeepSeek** runs on a **cheap prepaid API** (a few dollars goes a long way). The one metered member.

So GPT and Claude bring the more sophisticated reasoning, while Gemini adds a free independent perspective and DeepSeek adds a cheap fourth one. You can add your own as well — another subscription you hold (MiniMax, etc.) or any OpenAI-compatible API. The more slices you stack, the better. This particular lineup is just what works for me; swap freely.

Any member whose CLI or key is not present is skipped automatically, so the council still runs with whatever you have.

## How it runs (three stages)

1. **Independent answers** — every available member responds to the same prompt, in parallel, blind to the others.
2. **Cross-examination** — each member receives the others' answers (anonymized as "Response A/B/C/D"), flags agreements, disagreements, factual errors, and weak reasoning, then ranks them. Rankings are averaged into a leaderboard.
3. **Chairman synthesis** — one member weighs everything on its merits and writes a single consolidated result.

See it laid out visually in the **[schematic](https://deisiganshammugam-source.github.io/llm-council-swiss-cheese/)**.

---

## Setup, step by step

### Prerequisites

- **Python 3** (standard library only — nothing to `pip install`).
- A terminal on macOS or Linux.

### Step 1 — Get the code

```bash
git clone https://github.com/deisiganshammugam-source/llm-council-swiss-cheese.git
cd llm-council-swiss-cheese
```

### Step 2 — Set up the CLI members (your subscriptions)

These two authenticate through their own login, not through any key file.

**GPT (Codex CLI, via your ChatGPT subscription):**
```bash
npm install -g @openai/codex     # or: brew install codex
codex login                      # opens a browser; sign in with your ChatGPT account
```

**Claude (Claude Code CLI, via your Claude plan):**
```bash
npm install -g @anthropic-ai/claude-code
claude                           # run once and sign in with your Claude plan
```

If you only have one of the two subscriptions, that is fine — the council runs with whichever members are available.

### Step 3 — Set up the API members (keys in a `.env` file)

Copy the template and fill in your own keys:

```bash
cp .env.example .env
```

Then open `.env` and add:

**Gemini (free):**
1. Go to **https://aistudio.google.com/apikey**
2. Sign in with a Google account (no billing required).
3. Click **Create API key**, copy it (starts with `AIza`).
4. Paste it as `GEMINI_API_KEY=...` in your `.env`.

**DeepSeek (cheap, paid):**
1. Go to **https://platform.deepseek.com/api_keys**
2. Create a key and top up a few dollars of prepaid credit.
3. Paste it as `DEEPSEEK_API_KEY=...` in your `.env`.

Your `.env` is gitignored and never leaves your machine.

### Step 4 — Check who is online

```bash
python3 council.py check
```

You should see `OK` next to each member you set up. Anything missing is simply skipped. (Gemini's free tier occasionally returns a transient `503 high demand` — just run the check again.)

---

## Using it

Run from any neutral folder (e.g. `/tmp`) so the CLI members don't scan your current project.

**Review a document:**
```bash
python3 council.py review --input draft.md
python3 council.py review --input report.md --focus "check the data claims"
```

**Review inline text or piped input:**
```bash
python3 council.py review --text "the paragraph to critique..."
cat draft.md | python3 council.py review
```

**Ask an open question:**
```bash
python3 council.py ask --question "Does this fiscal argument hold up?"
```

**Handy flags:**
- `--no-rank` — skip cross-examination (faster: independent answers + synthesis only).
- `--members codex,claude,gemini` — override the lineup for one run.
- `--chairman claude` — choose who writes the final synthesis.
- `--json` — machine-readable output instead of Markdown.

A full run takes roughly 1–4 minutes. For long documents, run one section or chapter at a time.

## Output

The result is Markdown with four parts: the **consolidated review/answer** (the headline, from the chairman), the **council ranking**, each member's **individual answer**, and the **cross-examination**.

---

## Using it inside Claude Code (optional)

If you use Claude Code, this repo includes a `SKILL.md` so the council works as a slash-style skill. Drop the folder into `~/.claude/skills/llm-council/` and you can just say *"have the council review this draft"* and Claude Code runs it for you.

## Adding your own model

Every member is one entry in the `MEMBERS` registry near the top of `council.py`. To add an OpenAI-compatible API (MiniMax, a local model, another subscription), copy the `deepseek` entry, point it at the new endpoint, give it a key in `.env`, and add its name to `DEFAULT_COUNCIL`. More slices, fewer holes.

## Notes

- **No browser scraping.** Members use each vendor's official, scriptable CLI or API. Nothing here automates a chat web UI.
- **Privacy.** Whatever you submit is sent to the model providers you enabled, under their respective terms. Don't submit anything you wouldn't send those providers directly.
- **Credit.** Inspired by Andrej Karpathy's [llm-council](https://github.com/karpathy/llm-council); reworked here to run on subscription CLIs and a free/cheap key mix instead of a metered API.
