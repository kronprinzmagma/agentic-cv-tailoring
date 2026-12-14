# Agentic CV Tailoring

![Status](https://img.shields.io/badge/status-production--grade-2ea44f?style=flat)
![Tests](https://img.shields.io/badge/tests-670%2B%20pytest-informational?style=flat)
![License](https://img.shields.io/badge/license-MIT-lightgrey?style=flat)

A pipeline that presents documented, verifiable experience in the framing that fits a specific role, without adding or embellishing anything.

> **For anyone reading this while reviewing an application:** every claim in
> any CV produced with this system is grounded in pre-indexed source
> documents (employer references, certificates, work samples). A dedicated
> factcheck step vetoes any claim it cannot trace to these documents. See
> [Factual fidelity](#factual-fidelity-what-the-pipeline-cannot-do) below.

![Staged cv-tailor UI: synthetic job posting, CV draft, pipeline stages and illustrative cost tracking](docs/screenshot-web-ui.png)

*Staged UI demo with synthetic data and mocked run results. Cost, call and cache figures are illustrative, not a benchmark. [Visual provenance](docs/hero-visual.md).*

---

## The problem this solves

A strong candidate has years of varied, documented experience. Any given job
posting activates a different subset of that experience. Rewriting a CV by hand for every application, in a consistent voice, at the right level of detail and without drifting away from what is actually documented, takes hours and invites mistakes.

This pipeline automates the *presentation* layer: which experiences to
emphasise, how to frame them for the role, how to maintain consistent
phrasing. It does not automate the *substance* layer: the experience itself, the proof documents and the strategic decisions remain the candidate's own work.

---

## Factual fidelity: what the pipeline cannot do

Before any CV section is written, a bootstrap phase indexes all source
documents into an evidence store:

```
data/standard_cv.md          ← comprehensive base CV, authored by hand
data/zeugnisse/               ← employer references, certificates, PDFs
data/beleg_index.json         ← generated evidence index (one entry per claim,
                                 each with: text snippet, source file, position)
```

Every claim the Writer agent produces is checked against this index by a
dedicated Factcheck agent. Claims that cannot be traced to a source document
trigger a veto and block the output. Experience that is not in the indexed source documents has no way into the CV.

---

## What you have to bring

The pipeline is only as good as what goes into it. Running it requires
substantial preparation that cannot be automated:

**1. A complete, honest standard CV**
The base CV must document all relevant experience in full: concrete
achievements, specific numbers, team sizes, technologies, timelines. Vague
entries produce vague output. The standard CV is the full record every application draws from. Preparing it is significant work.

**2. Supporting reference documents**
Employer references (Arbeitszeugnisse), certificates, and other proof
documents are indexed at bootstrap time. The more complete this document
set, the more evidence is available for the factcheck layer to verify claims
against.

**3. Research on the company and the people who will read the CV**
Next to the posting sit two short research files: one on the company, one
on the hiring manager and the future peers (background, discipline, years
of product experience). Only a marked block from each file reaches the
pipeline. It shapes register and framing; it is never a requirement and
never evidence for the candidate. Who already sits in the team decides what
the role actually has to bring, so a run does not start while supervisor or
peer profiles are still marked as not researched. Starting without them is
an explicit opt-out (`--ohne-personen`), recorded in the run log.

**4. Answers to clarification questions**
After the Analyst reviews the job posting, it may pause the pipeline to ask
specific questions: "The posting mentions X. Can you confirm whether this applies to your experience at Y?" These require explicit written answers
before the pipeline continues. There is no shortcut around this step.

**5. A profile-fit decision**
If the Analyst identifies a genuine mismatch between the posting's
requirements and the documented experience, the pipeline first turns the
gaps into clarification questions, because documented evidence is a lossy compression of a career and many "gaps" can be answered. Whatever remains
unanswered stays in a structured gap report, and the pipeline asks whether
to continue. This gate exists to
prevent the pipeline from producing a CV that overstretches the candidate's
documented profile. The decision to continue or stop is the candidate's.

**6. A review pass**
The output is a starting point for the final version, not a finished
document. The candidate reviews the result, edits the Markdown directly,
and the PDF is regenerated from the edited version. The pipeline produces a
draft; the candidate owns the submission.

---

## What the pipeline actually does

Given the source documents, the job posting, and the candidate's answers to
any clarification questions, the pipeline:

1. Analyses the posting and maps it against the evidence index
2. Checks that the candidate's profile is a credible match (or surfaces gaps)
3. Drafts each CV section (Management Summary → Key Competencies →
   Work History), grounded strictly in the indexed evidence
4. Has two independent reviewers critique each draft (one simulating a
   Hiring Manager perspective, one a career coach perspective)
5. Checks every draft for factual drift, verbatim header consistency, bullet
   length, and summary word count, and rewrites if any check fails
6. Scans the assembled CV for verbatim repetition between sections and
   reports it for human review (no silent rewrite)
7. Produces a diff table showing every change from the base CV with a
   one-line reason
8. Optionally translates the result if the posting is in English
9. Checks the delivered PDF the way an applicant tracking system reads it
   (reading order, section headings, contact data, terms from the posting)
   and reports findings without touching the CV

At no step does the pipeline introduce claims that aren't in the source
documents. The output is a *selection and phrasing* of existing evidence,
not a generation of new content.

---

## Process and human touchpoints

```mermaid
flowchart TD
    YOU1["① You: prepare standard CV\n+ reference documents"]
    Bootstrap["Bootstrap: build evidence index\nfrom your real documents"]
    YOU1 --> Bootstrap

    Posting["② You: provide job posting"]
    Bootstrap --> Analyst
    Posting --> Analyst["Analyst: maps posting to\nyour evidence index"]

    Analyst --> ProfileFit{"Profile Fit Gate:\ngenuine match?"}
    ProfileFit -- "gaps found" --> YOU2["③ You: answer gap questions,\ndecide whether to continue"]
    YOU2 -- continue --> Factcheck1
    ProfileFit -- pass --> Factcheck1["Factcheck v1: scan for\nclarification needs"]

    Factcheck1 --> Clarify{"Open questions?"}
    Clarify -- yes --> YOU3["④ You: answer\nclarification questions"]
    YOU3 --> WriterLoop
    Clarify -- no --> WriterLoop

    subgraph WriterLoop["Writer loop: per section, grounded in evidence"]
        Writer["Writer: drafts section\nusing only indexed evidence"]
        Writer --> Reviewers["Dual review:\nHiring Manager + Career Coach"]
        Reviewers --> Gates["Deterministic gates:\nconsistency · length · factcheck\nfact limits · substance · style"]
        Gates -- "veto" --> Writer
        Gates -- "clean" --> Next["Next section"]
    end

    WriterLoop --> Trim["Writer Trim: fit to page\n+ redundancy report"]
    Trim --> Diff["Diff table: what changed\nand why"]
    Diff --> Post["Keyword Marker · Translator\n(EN postings)"]
    Post --> PDF["PDF draft"]
    PDF --> Verify["ATS check · ordered verify\n(report-only, stamps for manual steps)"]
    Verify --> YOU4["⑤ You: review and edit\nin the web UI"]
    YOU4 --> PDF2["PDF re-rendered from\nyour edited version"]
    PDF2 --> Submit["Final CV ready for submission"]
```

---

## Engineering notes

For readers interested in the implementation:

- **Multi-agent orchestration via LiteLLM.** Ten specialised agents
  (Analyst, Writer, Writer Trim, Hiring Manager Reviewer, Coach Reviewer,
  Factcheck, Diff, Keyword Marker, Translator, Naturalisation) are routed
  through LiteLLM, which abstracts provider differences behind a uniform
  API. Switching a model is a one-line change in `config.yaml`.

- **Cross-provider review as anti-confirmation-bias.** The Hiring Manager
  Reviewer and Translator run on OpenAI (`gpt-6-luna`), as
  does the eval judge; Analyst, Writer, Coach, Factcheck, Diff, Keyword
  Marker and Naturalisation run on Anthropic (`claude-sonnet-5-5`,
  `claude-haiku-5-5`). One provider cannot echo the other into agreement.

- **Prompt caching for cost efficiency.** Static context per agent call
  (standard CV, evidence index, analysis output) is sent
  as an Anthropic `cache_control: ephemeral` prefix. The dynamic part
  (current section draft, reviewer feedback) is the uncached suffix.
  The web UI shows the resulting cache hit rate per run.

- **Parallel reviewers with threading locks.** Hiring Manager Reviewer and
  Coach Reviewer run concurrently in a `ThreadPoolExecutor`. Shared
  mutable state (JSONL log files, run-log appends, clarification store) is
  protected by per-resource threading locks with atomic `tmp + os.replace`
  writes.

- **Deterministic quality gates for structural rules.**
  Profile-fit check, consistency check (verbatim job-history headers),
  length check (22-word bullets, summary band 100–140 words around a
  110–130 target, max 6 competency entries within 130 words), cross-section redundancy check (shared 8-word n-grams between
  Summary and other sections, report-only), and factcheck parse structured
  validator results. LLM reviewer signals only trigger a
  rewrite round if a named veto marker is present in the output; generic "could be improved" commentary is advisory only.

- **Topic-gated clarification memory against cross-claim fusion.** Saved
  answers are persisted with a 12-topic keyword taxonomy (e.g. `ml_ai`,
  `domain_health`, `subscription_saas`) and replayed into prompts only
  when the current posting activates the same topics. Prevents a
  healthcare-specific answer from leaking into an unrelated role's framing.
  The whole store is ranked against the posting under a size budget, so a
  settled answer from months ago is not crowded out by recent ones.

- **Fact limits that outrank the base CV.** Facts the candidate has settled
  once (leadership type, what was a rollout and what was personal practice,
  years of experience) live in a private `data/fact_limits.yaml`. They go to
  analyst, writer, coach and factcheck as a binding block, and optional
  regex checks run in the writer loop, on the final CV and via
  `cv-tailor check-claims` after hand edits. Without the file, nothing changes.
  A German style check (`style_check.py`) runs in the same loop as a soft
  veto: meta sentences and self-positioning about the candidate's own fit
  («Meine Stärke», «bringe ich mit»), the degree as a selling point in the
  summary, contrast formulas, telegram-style summary paragraphs without a
  first-person sentence, semicolon lists across stations, nominal-style
  bullets, and a summary without at least two figures.

- **ATS check on the delivered PDF (report-only).** `ats_check.py` reads
  the PDF text layer with three parsers (pypdf, pdfplumber, Poppler) and checks section
  headings, contact data, text volume and *reading order*: each station's
  role must sit between the first bullets of its neighbours, otherwise a
  parser that follows the PDF's internal order attaches bullets to the wrong
  employer. Terms come from the analyst's own vocabulary table
  («natürlich integrierbar» / «vorsichtig» / «nicht verwenden»): a missing
  term the evidence supports is a hint, never an insertion. The check found a
  real template defect (list items were `position: relative`, which Chromium
  paints after all other content, so every bullet followed every station
  header in the text layer); the fix and a regression test that renders the
  template are in the repo. A second finding, hyphenated words that Poppler fuses at a line break, is fixed the same way and fails the check if it returns.

- **One ordered verification and freshness stamps.** `cv-tailor verify <run>`
  runs the deterministic checks in a fixed precedence (facts and consistency
  first, then length and page count, style, ATS terms, redundancy) and exits
  non-zero on a failure. Steps no code can do (the style-skill pass, the
  source comparison, naturalisation, an external review) are recorded with
  `cv-tailor stamp`, which stores a hash of the final text; `verify` then
  reports when the text changed after a step that has to describe the text
  that goes out. It also warns when the analysis rated a requirement strong on
  evidence with a team size ("led a team of eight") and the final text dropped
  that size. PDFs are rendered with `cv-tailor render-pdf <run>`, which refuses
  while factcheck points are open.

- **Station budgets that follow the posting.** Station word budgets protect
  the three-page limit, but a fixed budget starves the evidence station of an
  AI role. `fact_limits.is_ki_posting()` detects AI-heavy postings (term
  density, or an AI term in the title plus a minimum of hits; calibrated on
  101 historical postings) and switches those stations to their larger
  budget, with the page count as the real limit.

- **Goal before rules.** The Writer prompt opens with what the CV must
  achieve (convince the reader to invite the candidate, by answering the
  role's core question with two or three linked proofs) and leaves
  correctness to the deterministic gates. Style exemplars are optional and
  off by default (`writer_style_exemplars: 0`): fixed example CVs carried
  outdated claims and self-positioning into every run.

- **Measuring rework, not just cost.** At handover the pipeline's raw
  output is frozen and later compared with the CV that actually goes out:
  how much text survived unchanged, how many words were added, and how many
  fact-limit hits the raw draft had versus the final one
  (`cv-tailor rework`, run automatically when the PDF is rendered). The
  share of surviving text is the number that says whether the pipeline
  saves work; `quality-trend` shows it per run and flags drops.

- **Eval suite for regression testing across runs.** `evals/run.py` runs
  deterministic checks on saved run artefacts: forbidden phrases in the final CV, vocabulary coverage, length drift and diff granularity. An optional LLM-as-judge with a skeptical rubric adds
  a qualitative second perspective. Eval cases are versioned YAML files in
  `evals/cases/`; `cv-tailor quality-trend` surfaces regressions by
  comparing the latest run snapshot against the trailing-5 median across
  metrics like writer-round-2 count, factcheck veto rate, cache hit rate,
  and cliché density (substring-matched against a curated word list;
  structural section-header terms are explicitly excluded to keep the
  baseline stable across roles).

- **Observability.** Every LLM call is logged to `logs/YYYY-MM/llm_calls.jsonl`
  with timestamp, agent, provider, model, phase, token counts (including
  `cache_read_input_tokens`), cost, duration, and status. Errors land in a
  separate `errors.jsonl` with stack traces. The web UI exposes a per-run
  cost breakdown and cache hit rate in real time.

- **Daily cost guardrail.** Before every LLM call, `call_llm()` sums today's
  spend (UTC) from the same JSONL logs. Once `cost_limits.daily_usd` in
  `config.yaml` is reached (default 25 USD), the call raises
  `DailyCostLimitExceeded` before anything is sent to the provider, so a
  runaway writer/reviewer loop or retry storm stops instead of billing on.
  `CV_TAILOR_DAILY_COST_LIMIT_USD` overrides the limit; `0` disables it.

- **Outbound guard before every LLM call.** `call_llm()` is the only path to
  a model provider, and a test fails if any other module imports a provider
  SDK. Before each call, `ausgangssperre.py` scans every message for Swiss
  social security (AHV) numbers, IBANs with a valid check digit, Luhn-valid
  card numbers, labelled dates of birth, API keys and a local denylist
  (template: `data/ausgangssperre.example.yaml`). A hit aborts the call before
  anything is sent; the error and the log name only the kind of finding,
  never the value. Data minimisation at the source keeps normal runs clean:
  the contact block of the base CV is no longer passed to the agents that
  do not need it.

- **Prompts as versioned code.** All agent prompts live in `prompts/*.md`,
  tracked in git. Prompt changes are visible as diffs; regressions can be
  bisected by commit. A `CV_TAILOR_DEV_RELOAD=1` flag hot-reloads prompt
  files on each call without restarting the server, enabling rapid
  iteration in the web UI.

- **Test suite for the deterministic layer.** 820+ pytest tests in the private
  working repo, 560+ of them shipped here, cover language
  detection, topic classifier, consistency checker, length checker, fact
  limits, style check, rework measurement, cost tracking, factcheck parser,
  keyword marker, PDF helpers, profile-fit parser, prompt-cache layout, ATS
  check, verification stamps, and quality snapshot (including bold
  distribution). A socket guard in `tests/conftest.py` blocks every
  connection except to the local machine, so no test can reach an LLM API.

Full architecture decisions are documented in [`ARCHITECTURE.md`](./ARCHITECTURE.md).

---

## Running the demo

The repo ships with a fictional demo persona ("Alex Müller") so the pipeline
can be run end-to-end without any real personal data.

```bash
uv sync
python scripts/init_persona.py --overwrite-real   # generate demo CV files
cp .env.example .env                              # add API keys
uv run cv-tailor bootstrap                        # build evidence index
uv run cv-tailor run stellenanzeigen/demo/posting_de.md
```

If a run stops mid-pipeline (e.g. a model call fails after the Writer loop
has completed), resume the post-processing steps without re-running the
Writer:

```bash
uv run cv-tailor post-process <run_id>   # diff → keyword marker → translator → PDF
```

If the English CV was edited by hand after the first translation, `post-process`
stops instead of overwriting it; `--en-ueberschreiben` re-translates on purpose.

> **Note:** For PDF output set `CV_TAILOR_TEMPLATE=data/demo_template.html`;
> the author's own template is not included. `CV_TAILOR_SKIP_PDF=1` skips
> PDF rendering.

---

## Repository layout

```
src/cv_tailor/         — Python source (orchestrator + 10 agents)
prompts/               — Versioned Markdown prompts per agent
data/                  — Persona, demo CV, evidence inputs, demo template
stellenanzeigen/demo/  — Demo job postings (DE + EN)
evals/                 — Eval cases + deterministic quality runner
tests/                 — Pytest suite for the deterministic layer (670+ tests in this version)
```

---

## License

MIT. Personal data shown in this repo is fictional. "Alex Müller" is not a
real person; the demo employers are not real companies.
