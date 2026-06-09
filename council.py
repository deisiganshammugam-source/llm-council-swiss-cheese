#!/usr/bin/env python3
"""
LLM Council, Claude Code edition - subscription-backed CLI transport.

Convene a "council" of frontier models to review a document or answer a
question. Instead of metered pay-per-use HTTP APIs (the old OpenRouter build,
kept as council_openrouter.py.bak), each council member is an OFFICIAL vendor
CLI that authenticates with a subscription you already pay for:

  - codex   -> GPT, via your ChatGPT Plus/Pro subscription (OAuth login)
  - claude  -> Claude, via the Claude plan running on this machine
  - gemini  -> Gemini, via a Google account (generous free tier)  [optional]

These CLIs are designed to be scripted, so this is sanctioned (no ToS-violating
browser scraping) and costs nothing beyond your existing subscriptions / free
tiers. Members that are not installed are skipped automatically.

Three stages, unchanged from the original design:
  1. Independent take   - every available member responds on its own (parallel).
  2. Cross-examination  - each member sees the others' takes (anonymized),
                          flags errors/agreements, and ranks them.
  3. Chairman synthesis - one member writes the single consolidated result.

Standard library only. No third-party packages, nothing to install.

Usage:
  python3 council.py review --input draft.md [--focus "check the data claims"]
  python3 council.py review --text "...inline text..."
  cat draft.md | python3 council.py review            # reads stdin
  python3 council.py ask --question "Does this fiscal argument hold up?"
  python3 council.py check                              # which members are online

Options:
  --no-rank        Skip stage 2 (faster: just independent takes + synthesis).
  --json           Emit a machine-readable JSON blob instead of Markdown.
  --members a,b    Override the council lineup (comma-separated member names).
  --chairman m     Override the chairman member.
"""

import argparse
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

# ----------------------------------------------------------------------------
# Configuration  (edit this block to change the council)
# ----------------------------------------------------------------------------

# Per-member subprocess timeout (seconds). Subscription CLIs can be slow.
REQUEST_TIMEOUT = 420

# Prepended internally to every member prompt so the agentic CLIs stay in
# "just answer the text I gave you" mode and do not wander off running tools.
NO_TOOLS_PREFIX = (
    "You are acting purely as a text reviewer/answerer. Answer using ONLY the "
    "content in this message. Do NOT run shell commands, search the web, or "
    "read files. Return only your written response.\n\n"
)

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))


# ----------------------------------------------------------------------------
# Member runners (one per vendor CLI)
# ----------------------------------------------------------------------------

def log(message):
    """Progress/diagnostics go to stderr so stdout stays clean for the report."""
    print(message, file=sys.stderr, flush=True)


# --- HTTP transport (for members that join via an API key, e.g. DeepSeek) ---

def load_key(name):
    """Return an API key from the environment or the skill's local .env file."""
    val = os.environ.get(name)
    if val:
        return val.strip()
    env_path = os.path.join(SCRIPT_DIR, ".env")
    if os.path.exists(env_path):
        with open(env_path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, _, v = line.partition("=")
                if k.strip() == name:
                    return v.strip().strip("'\"")
    return None


def _build_ssl_context():
    """SSL context with a working CA bundle (certifi if present, else system)."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:  # noqa: BLE001
        return ssl.create_default_context()


SSL_CONTEXT = _build_ssl_context()


def http_chat(url, api_key, model, prompt, timeout, member="http"):
    """Call an OpenAI-compatible chat endpoint. Return text, or None on failure."""
    payload = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
    }).encode("utf-8")
    req = urllib.request.Request(url, data=payload, method="POST")
    req.add_header("Authorization", f"Bearer {api_key}")
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=SSL_CONTEXT) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        content = data["choices"][0]["message"].get("content")
        return content.strip() if content else None
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:300]
        log(f"[warn] {member}: HTTP {exc.code} {body}")
    except Exception as exc:  # noqa: BLE001
        log(f"[warn] {member}: {exc}")
    return None


def run_codex(prompt, model=None, timeout=REQUEST_TIMEOUT):
    """GPT via the ChatGPT-subscription-authenticated Codex CLI."""
    tmpdir = tempfile.mkdtemp(prefix="council_codex_")
    out_path = os.path.join(tmpdir, "final.txt")
    cmd = [
        "codex", "exec",
        "--skip-git-repo-check",   # we are not in a repo
        "--ephemeral",             # do not persist session files
        "-s", "read-only",         # no writes, no command execution side effects
        "--color", "never",
        "-C", tmpdir,              # isolated empty working dir (nothing to explore)
        "-o", out_path,            # write final message here, cleanly
        "-",                       # read the prompt from stdin
    ]
    if model:
        cmd[2:2] = ["-m", model]
    try:
        subprocess.run(
            cmd, input=NO_TOOLS_PREFIX + prompt, text=True,
            capture_output=True, timeout=timeout, check=False,
        )
        if os.path.exists(out_path):
            with open(out_path, "r", encoding="utf-8") as fh:
                text = fh.read().strip()
            return text or None
        log("[warn] codex: produced no final message")
    except subprocess.TimeoutExpired:
        log(f"[warn] codex: timed out after {timeout}s")
    except Exception as exc:  # noqa: BLE001
        log(f"[warn] codex: {exc}")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    return None


def run_claude(prompt, model=None, timeout=REQUEST_TIMEOUT):
    """Claude via the local Claude Code CLI (headless), on your Claude plan."""
    cmd = ["claude", "-p"]
    if model:
        cmd += ["--model", model]
    try:
        result = subprocess.run(
            cmd, input=NO_TOOLS_PREFIX + prompt, text=True,
            capture_output=True, timeout=timeout, check=False,
        )
        text = (result.stdout or "").strip()
        if text:
            return text
        err = (result.stderr or "").strip()[:300]
        log(f"[warn] claude: empty output{(' - ' + err) if err else ''}")
    except subprocess.TimeoutExpired:
        log(f"[warn] claude: timed out after {timeout}s")
    except Exception as exc:  # noqa: BLE001
        log(f"[warn] claude: {exc}")
    return None


def run_gemini(prompt, model="gemini-2.5-flash", timeout=REQUEST_TIMEOUT):
    """Gemini via Google's OpenAI-compatible API (free-tier GEMINI_API_KEY)."""
    key = load_key("GEMINI_API_KEY")
    if not key:
        log("[warn] gemini: no GEMINI_API_KEY (add a free AI Studio key to the skill .env)")
        return None
    return http_chat(
        "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        key, model or "gemini-2.5-flash", NO_TOOLS_PREFIX + prompt, timeout,
        member="gemini",
    )


def run_deepseek(prompt, model="deepseek-chat", timeout=REQUEST_TIMEOUT):
    """DeepSeek via its OpenAI-compatible API (key from DEEPSEEK_API_KEY)."""
    key = load_key("DEEPSEEK_API_KEY")
    if not key:
        log("[warn] deepseek: no DEEPSEEK_API_KEY (add it to the skill .env)")
        return None
    return http_chat(
        "https://api.deepseek.com/chat/completions",
        key, model or "deepseek-chat", NO_TOOLS_PREFIX + prompt, timeout,
        member="deepseek",
    )


# Member registry. `kind` is "cli" (needs `cli` on PATH) or "http" (needs the
# API key named by `key_env`). `run` is its runner; `model` optionally pins one.
MEMBERS = {
    "codex":    {"label": "codex (GPT / ChatGPT sub)", "kind": "cli",  "cli": "codex",  "run": run_codex,    "model": None},
    "claude":   {"label": "claude (Claude plan)",       "kind": "cli",  "cli": "claude", "run": run_claude,   "model": None},
    "deepseek": {"label": "deepseek (V3 API)",          "kind": "http", "key_env": "DEEPSEEK_API_KEY", "run": run_deepseek, "model": "deepseek-chat"},
    "gemini":   {"label": "gemini (Google free tier)",  "kind": "http", "key_env": "GEMINI_API_KEY", "run": run_gemini, "model": "gemini-2.5-flash"},
}

# Lineup, in preference order. Any member whose CLI/key is unavailable is dropped.
DEFAULT_COUNCIL = ["codex", "claude", "deepseek", "gemini"]

# Member that writes the final consolidated result.
DEFAULT_CHAIRMAN = "claude"


def display(member):
    m = MEMBERS.get(member)
    return m["label"] if m else member


def available(member):
    """True if the member can run: its CLI is on PATH, or its API key is set."""
    m = MEMBERS.get(member)
    if not m:
        return False
    if m.get("kind") == "http":
        return bool(load_key(m["key_env"]))
    return shutil.which(m["cli"]) is not None


def call_member(member, prompt, timeout=REQUEST_TIMEOUT):
    """Run one member on a prompt string. Return its text, or None on failure."""
    m = MEMBERS.get(member)
    if not m:
        log(f"[warn] unknown member: {member}")
        return None
    if not available(member):
        need = f"key {m['key_env']}" if m.get("kind") == "http" else f"CLI '{m['cli']}'"
        log(f"[warn] {member}: {need} not available")
        return None
    return m["run"](prompt, model=m.get("model"), timeout=timeout)


def call_parallel(jobs):
    """Run jobs = [(key, member, prompt), ...] concurrently. Return {key: text}."""
    results = {}
    if not jobs:
        return results
    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        futures = {
            pool.submit(call_member, member, prompt): key
            for key, member, prompt in jobs
        }
        for future in as_completed(futures):
            results[futures[future]] = future.result()
    return results


# ----------------------------------------------------------------------------
# Prompts
# ----------------------------------------------------------------------------

def stage1_prompt(mode, content, focus):
    focus_line = f"\n\nReviewer focus requested: {focus}" if focus else ""
    if mode == "review":
        return (
            "You are an expert reviewer on a council of independent reviewers. "
            "Review the document below rigorously and honestly. Assess accuracy "
            "and factual correctness, clarity and structure, gaps or missing "
            "considerations, the strength of any argument or evidence, and "
            "anything misleading. Give specific, actionable feedback and quote "
            "the passages you refer to. Be candid about weaknesses; flattery is "
            f"not useful.{focus_line}\n\n"
            "=== DOCUMENT START ===\n"
            f"{content}\n"
            "=== DOCUMENT END ==="
        )
    # answer mode
    return (
        "You are a member of a council of independent experts. Answer the "
        "question below as accurately and insightfully as you can, showing your "
        f"reasoning where it matters.{focus_line}\n\n"
        f"Question: {content}"
    )


def stage2_prompt(mode, content, labelled_others):
    noun = "reviews" if mode == "review" else "answers"
    subject = "document" if mode == "review" else "question"
    body = "\n\n".join(
        f"--- {label} ---\n{text}" for label, text in labelled_others
    )
    return (
        f"You are on a council. Below are other members' {noun} to the same "
        f"{subject} (anonymized). Identify where they agree and disagree, point "
        "out any factual errors or weak reasoning in them, and note anything "
        "important they all missed. Then rank them by usefulness.\n\n"
        f"The original {subject} and the other members' {noun} follow.\n\n"
        f"=== ORIGINAL {subject.upper()} ===\n{content}\n\n"
        f"=== OTHER MEMBERS' {noun.upper()} ===\n{body}\n\n"
        "First write your evaluation. Then, at the very end, output your ranking "
        "EXACTLY in this format:\n"
        'Start with a line "FINAL RANKING:" (all caps, with the colon), then a '
        "numbered list from best to worst, each line being a number, a period, a "
        'space, and ONLY the label (e.g. "1. Response A"). No extra text after '
        "the list.\n\n"
        "Now write your evaluation and ranking:"
    )


def stage3_prompt(mode, content, stage1, stage2):
    s1 = "\n\n".join(
        f"### {display(r['model'])}\n{r['text']}" for r in stage1
    )
    s2 = "\n\n".join(
        f"### {display(r['model'])}\n{r['text']}" for r in stage2
    ) if stage2 else "(cross-examination stage was skipped)"

    if mode == "review":
        task = (
            "Synthesize one consolidated review the author can act on. Structure it as:\n"
            "1. **Overall assessment** (a few sentences).\n"
            "2. **Agreed strengths** (points most reviewers shared).\n"
            "3. **Priority fixes** (the most important problems, ordered by importance; "
            "include any factual errors the council caught).\n"
            "4. **Points of disagreement** (where reviewers diverged, so the author can judge).\n"
            "5. **Concrete suggested edits** (specific, actionable)."
        )
        intro = "Multiple expert models reviewed a document and then cross-examined each other's reviews."
        origin = f"=== ORIGINAL DOCUMENT ===\n{content}"
    else:
        task = (
            "Synthesize one clear, accurate final answer that represents the "
            "council's collective judgment. Note briefly where members disagreed "
            "if it matters to the answer."
        )
        intro = "Multiple expert models answered a question and then ranked each other's answers."
        origin = f"=== ORIGINAL QUESTION ===\n{content}"

    return (
        f"You are the Chairman of an LLM Council. {intro}\n\n"
        f"{origin}\n\n"
        f"=== STAGE 1: INDIVIDUAL {'REVIEWS' if mode == 'review' else 'ANSWERS'} ===\n{s1}\n\n"
        f"=== STAGE 2: CROSS-EXAMINATION ===\n{s2}\n\n"
        f"Your task as Chairman: {task}\n\n"
        "Weigh the points on their merits, not by how many members raised them. "
        "Write the final result now:"
    )


# ----------------------------------------------------------------------------
# Ranking parsing / aggregation
# ----------------------------------------------------------------------------

def parse_ranking(text):
    """Extract ['Response A', 'Response B', ...] from a FINAL RANKING block."""
    if "FINAL RANKING:" in text:
        section = text.split("FINAL RANKING:")[-1]
        numbered = re.findall(r"\d+\.\s*Response [A-Z]", section)
        if numbered:
            return [re.search(r"Response [A-Z]", m).group() for m in numbered]
        found = re.findall(r"Response [A-Z]", section)
        if found:
            return found
    return re.findall(r"Response [A-Z]", text)


def aggregate_rankings(stage2, label_to_member):
    """Average rank position per member across all cross-examinations."""
    positions = {}
    for item in stage2:
        for pos, label in enumerate(parse_ranking(item["text"]), start=1):
            member = label_to_member.get(label)
            if member:
                positions.setdefault(member, []).append(pos)
    agg = [
        {
            "model": member,
            "average_rank": round(sum(p) / len(p), 2),
            "votes": len(p),
        }
        for member, p in positions.items()
    ]
    agg.sort(key=lambda x: x["average_rank"])
    return agg


# ----------------------------------------------------------------------------
# The council pipeline
# ----------------------------------------------------------------------------

def run_council(mode, content, focus, members, chairman, do_rank):
    # Stage 1 -----------------------------------------------------------------
    log(f"Stage 1: querying {len(members)} council members in parallel ({', '.join(members)})...")
    prompt = stage1_prompt(mode, content, focus)
    jobs = [(m, m, prompt) for m in members]
    raw1 = call_parallel(jobs)
    stage1 = [{"model": m, "text": raw1[m]} for m in members if raw1.get(m)]
    dropped = [m for m in members if not raw1.get(m)]
    if dropped:
        log(f"Stage 1: no response from {', '.join(dropped)}")
    if not stage1:
        sys.exit("ERROR: every council member failed in stage 1. Run 'check' to diagnose.")
    log(f"Stage 1: got {len(stage1)} responses.")

    # Stage 2 -----------------------------------------------------------------
    stage2 = []
    label_to_member = {}
    aggregate = []
    if do_rank and len(stage1) > 1:
        labels = [f"Response {chr(65 + i)}" for i in range(len(stage1))]
        label_to_member = {labels[i]: stage1[i]["model"] for i in range(len(stage1))}
        member_to_label = {v: k for k, v in label_to_member.items()}
        log("Stage 2: cross-examination (anonymized) in parallel...")
        jobs = []
        for item in stage1:
            others = [
                (member_to_label[o["model"]], o["text"])
                for o in stage1
                if o["model"] != item["model"]
            ]
            p = stage2_prompt(mode, content, others)
            jobs.append((item["model"], item["model"], p))
        raw2 = call_parallel(jobs)
        stage2 = [
            {"model": item["model"], "text": raw2[item["model"]]}
            for item in stage1
            if raw2.get(item["model"])
        ]
        aggregate = aggregate_rankings(stage2, label_to_member)
        log(f"Stage 2: got {len(stage2)} cross-examinations.")
    elif not do_rank:
        log("Stage 2: skipped (--no-rank).")
    elif len(stage1) <= 1:
        log("Stage 2: skipped (only one member responded).")

    # Stage 3 -----------------------------------------------------------------
    if not available(chairman):
        # Chairman unavailable; fall back to the first responding member.
        log(f"Stage 3: chairman '{chairman}' unavailable; using '{stage1[0]['model']}'.")
        chairman = stage1[0]["model"]
    log(f"Stage 3: chairman ({display(chairman)}) synthesizing...")
    final = call_member(chairman, stage3_prompt(mode, content, stage1, stage2))
    if not final:
        log("Stage 3: chairman failed; falling back to the top individual response.")
        final = stage1[0]["text"]
        chairman = stage1[0]["model"] + " (fallback)"
    log("Done.")

    return {
        "mode": mode,
        "stage1": stage1,
        "stage2": stage2,
        "aggregate": aggregate,
        "label_to_member": label_to_member,
        "final": {"model": chairman, "text": final},
        "dropped": [display(m) for m in dropped],
    }


# ----------------------------------------------------------------------------
# Output rendering
# ----------------------------------------------------------------------------

def render_markdown(result):
    mode = result["mode"]
    out = []
    title = "LLM Council Review" if mode == "review" else "LLM Council Answer"
    out.append(f"# {title}")
    members = ", ".join(display(r["model"]) for r in result["stage1"])
    out.append(f"*Council: {members}*")
    if result["dropped"]:
        out.append(f"*(no response from: {', '.join(result['dropped'])})*")

    heading = "Consolidated Review" if mode == "review" else "Final Answer"
    chairman_label = result["final"]["model"]
    chairman_label = display(chairman_label.replace(" (fallback)", "")) + (
        " (fallback)" if "(fallback)" in chairman_label else ""
    )
    out.append(f"\n## {heading}  \n*Chairman: {chairman_label}*\n")
    out.append(result["final"]["text"])

    if result["aggregate"]:
        out.append("\n## Council ranking of each other's "
                   + ("reviews" if mode == "review" else "answers")
                   + "  \n*(lower average is better)*\n")
        for i, a in enumerate(result["aggregate"], start=1):
            out.append(
                f"{i}. **{display(a['model'])}** "
                f"- avg {a['average_rank']} ({a['votes']} votes)"
            )

    out.append("\n## Individual "
               + ("reviews" if mode == "review" else "answers")
               + "\n")
    for r in result["stage1"]:
        out.append(f"### {display(r['model'])}\n")
        out.append(r["text"])
        out.append("")

    if result["stage2"]:
        out.append("\n## Cross-examination (each member on the others)\n")
        for r in result["stage2"]:
            out.append(f"### {display(r['model'])}\n")
            out.append(r["text"])
            out.append("")

    return "\n".join(out)


# ----------------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------------

def read_content(args):
    if args.input:
        with open(args.input, "r", encoding="utf-8") as fh:
            return fh.read()
    if args.text:
        return args.text
    if args.question:
        return args.question
    if not sys.stdin.isatty():
        data = sys.stdin.read()
        if data.strip():
            return data
    sys.exit("ERROR: no content. Use --input FILE, --text/-t, --question, or pipe via stdin.")


def resolve_members(requested):
    """Filter the requested lineup to members whose CLI/key is available."""
    usable = [m for m in requested if available(m)]
    skipped = [m for m in requested if not available(m)]
    if skipped:
        log(f"Skipping unavailable members (no CLI/key): {', '.join(skipped)}")
    return usable


def cmd_check():
    log("Checking which council members are online...")
    any_ok = False
    for name in DEFAULT_COUNCIL:
        m = MEMBERS[name]
        if not available(name):
            missing = (f"no {m['key_env']}" if m.get("kind") == "http"
                       else f"CLI '{m['cli']}' missing")
            print(f"  {name:9s} - not available ({missing})")
            continue
        reply = call_member(name, "Reply with exactly: online.", timeout=120)
        if reply:
            any_ok = True
            print(f"  {name:9s} - OK ({display(name)}): {reply.strip()[:60]}")
        else:
            print(f"  {name:9s} - available but no reply (check login/auth/key)")
    if not any_ok:
        sys.exit("\nFAILED - no member responded. Log in to at least one CLI "
                 "(e.g. `codex login`, `claude`, or install `gemini`).")
    print("\nReady. The council will use the members marked OK above.")


def main():
    parser = argparse.ArgumentParser(description="LLM Council via subscription-backed CLIs.")
    parser.add_argument("mode", choices=["review", "ask", "answer", "check"],
                        help="review a document, ask/answer a question, or check which members are online")
    parser.add_argument("--input", "-i", help="path to a file to review")
    parser.add_argument("--text", "-t", help="inline text to review")
    parser.add_argument("--question", "-q", help="question to ask the council")
    parser.add_argument("--focus", "-f", help="optional reviewer focus")
    parser.add_argument("--no-rank", action="store_true",
                        help="skip stage 2 cross-examination (faster)")
    parser.add_argument("--json", action="store_true", help="emit JSON instead of Markdown")
    parser.add_argument("--members", help="comma-separated member override (codex,claude,gemini)")
    parser.add_argument("--chairman", help="chairman member override")
    args = parser.parse_args()

    if args.mode == "check":
        cmd_check()
        return

    mode = "answer" if args.mode == "ask" else args.mode
    content = read_content(args)

    requested = ([m.strip() for m in args.members.split(",") if m.strip()]
                 if args.members else DEFAULT_COUNCIL)
    members = resolve_members(requested)
    if not members:
        sys.exit("ERROR: no council members available. Run 'check' to see what's installed/logged in.")

    chairman = args.chairman or DEFAULT_CHAIRMAN
    if chairman not in members and not available(chairman):
        chairman = members[0]

    result = run_council(mode, content, args.focus, members, chairman, not args.no_rank)

    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(render_markdown(result))


if __name__ == "__main__":
    main()
