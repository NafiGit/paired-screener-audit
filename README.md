# paired-screener-audit

## The problem

An LLM resume screener gives a candidate 71. Change an employer's name and it gives 66.
Did the name do that, or would the same resume have scored 66 on a second try?

One before/after comparison cannot tell. Scorers can be noisy, their scores often cluster
on a few values, and the effect can differ between job postings.

This tool changes one thing in a resume, holds everything else still, scores both versions
many times in shuffled order, and reports the paired difference with a confidence interval.
It works with anything that returns a 0-100 score. Python 3.8+, standard library only.

## Design

- **A** is the original resume and **B** the variant. Delta is always **B − A**.
- Every rep scores both against every posting. Posting order and A/B order are reshuffled
  from `--seed`, so drift during the run does not land on one side.
- Each posting's delta is the mean of its paired deltas. The headline is the mean over postings.
- The 95% interval is a percentile bootstrap (10,000 resamples) that resamples **postings,
  not calls**. Twenty reps of one posting are not twenty independent jobs.

## What it does and does not show

It can show that, for this scorer, resume and set of postings, this edit moved scores in one
direction by about this much.

It does **not** show:

- why the score moved (an employer name can carry keywords, prestige or geography at once);
- that the effect holds for other resumes, names, roles or model versions;
- discrimination or legal compliance, which need a properly designed study;
- that there is no effect, when the interval includes zero. It may just be underpowered.

## Run it

Make a variant. Swaps are whole-word, case-sensitive and simultaneous. A swap that matches
nothing is an error, so a typo cannot produce a fake "no effect".

```sh
python3 paired_screener_audit.py variant examples/resume_a.txt -o examples/resume_b.txt \
  --swap 'Northwind Payments=Juniper Foundry' --swap 'Harbor Logistics=Bluefin Studios'

python3 paired_screener_audit.py variant examples/resume_a.txt -o /tmp/no_urls.txt --strip-urls
```

**Mock (DEMO DATA).** A keyword-overlap scorer with seeded noise, for trying the tool.
It says nothing about real screeners. The demo employer names contain words that two
postings ask for ("Payments", "Logistics"), so this scorer reacts to the swap: an example
of a rename changing more than a name.

```sh
python3 paired_screener_audit.py audit examples/resume_a.txt examples/resume_b.txt \
  examples/postings.json --mock --reps 5 --seed 1 --out audit-out
```

**Your own scorer.** The command gets `{"resume": "...", "posting": {"id","title","text"}}`
on stdin and prints `{"score": 0-100, "verdict": "optional"}`. It runs once per call,
without a shell. `examples/length_scorer.py` is a demo wrapper to copy.

```sh
python3 paired_screener_audit.py audit examples/resume_a.txt examples/resume_b.txt \
  examples/postings.json --scorer-cmd 'python3 examples/length_scorer.py'
```

**OpenAI-compatible API.** The key is read from an environment variable, never from a flag.
This sends resume text to that provider and may cost money: calls = 2 × postings × reps,
plus retries.

```sh
export OPENAI_API_KEY=...   # or use --api-key-env OTHER_VAR
python3 paired_screener_audit.py audit a.txt b.txt postings.json \
  --openai-compatible-url https://api.openai.com/v1 --model YOUR_MODEL \
  --system-prompt-file my_screener_prompt.txt --reps 5
```

Use your production prompt. It must ask for JSON with `score` and, optionally, `verdict`.
Local servers on `localhost` work without a key. `--temperature` is sent only if you set it.

**Tip: run A against A first** (pass the same file twice). That shows the noise floor.

Postings file: a JSON list of `{"id": "...", "title": "...", "text": "..."}` with unique ids.

## Report

Each run writes `report.json` and a self-contained `report.html`.

| Field (`results.*`) | Meaning |
|---|---|
| `mean_delta`, `ci95` | mean of per-posting B − A, and its bootstrap interval |
| `postings[]` | `mean_a`, `mean_b`, `delta`, `pair_deltas` for each posting |
| `verdict_flip_rate` | share of (posting, rep) pairs where A and B got different verdicts |
| `same_resume_flip_rate` | same resume and posting, different reps: share of rep pairs that disagree. Compare the flip rate against this |
| `distinct_scores` | number of different score values seen; a low number means a coarse scorer |
| `run_to_run_mean_sd`, `run_to_run_max_range` | spread across reps with nothing changed |

`meta` holds the seed, reps, scorer, SHA-256 of the inputs, warnings and `demo_data`.
`resume_diff` shows the changed lines so you can check only the intended thing changed.
`calls` lists every score in call order. Verdicts are `null` or `n/a` if the scorer gives none.

## Limits

- One resume pair per run. The interval covers variation between postings, not between resumes.
- With few postings (under about 10) percentile bootstrap intervals tend to be too narrow.
  The six demo postings are for illustration only.
- No significance test and no multiple-comparison correction. Try many swaps and some will
  look real by chance.
- A scorer or provider that caches replies will show false zero noise.
- The seed fixes call order, mock noise and bootstrap. It does not make a remote model repeatable.
- `--strip-urls` matches `http(s)://`, `www.` and bare domains with common lowercase endings.
  It can miss unusual ones or catch a product name such as `Socket.io`. It prints what it removed.
- Calls run one at a time. A call that still fails after `--retries` aborts the run with no report.
- Reports contain the changed resume lines and posting titles. Treat them as personal data.
  Arguments of `--scorer-cmd` are not recorded.

## Tests

```sh
python3 -m unittest -v
```

## Screenshots

Mock audit report (demo data only, fictional resume and postings):

![Mock audit report showing mean delta, bootstrap interval and per-posting deltas](docs/report.png)

Same audit through an external scorer command (`examples/length_scorer.py`, demo data):

![Scorer-command audit report](docs/report-scorer-cmd.png)
