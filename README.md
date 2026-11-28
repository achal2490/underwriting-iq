# Underwriting IQ

Independent AI product workspace for exploring evidence-backed intelligence for life-insurance underwriting.

## Working demonstration

The feature branch contains the synthetic underwriting platform, read-only analytics, deterministic baseline and single LangGraph investigation workflow. See [the product model](PRODUCT.md), [implementation decisions](DECISIONS.md) and [progress](PROGRESS.md).

Run with Python 3.12 from the repository root:

```bash
python -m pip install -r requirements.txt
python -m pytest -q
python -m underwriting.generate history.duckdb --applications 1000 --seed 417
python -m iq.inspect history.duckdb summary
python -m iq.inspect history.duckdb browse customers
python -m iq.inspect history.duckdb browse applications
python -m iq.inspect history.duckdb browse products
python -m iq.inspect history.duckdb browse rule_sets
python -m iq.inspect history.duckdb tree activity
python -m iq.inspect history.duckdb question activity_types
python -m iq.inspect history.duckdb journey 4
python -m underwriting.replay history.duckdb 4
python -m iq.run history.duckdb baseline
python -m iq.run history.duckdb mock
python -m evaluation.compare history.duckdb
```

The evaluator writes aggregate dataset statistics, findings, tool traces and comparison scores in `runs/`. The inspector summary lists representative application IDs. Generate into a new path in an existing directory. Counts and seeds are configurable. The initial validation covers 1,000 applications.

For a live synthetic-data run, set `OPENAI_API_KEY` in your environment:

```bash
python -m iq.run history.duckdb openai --model gpt-4.1-mini
python -m evaluation.compare history.duckdb --live --model gpt-4.1-mini
```

Supply both `--input-usd-per-million` and `--output-usd-per-million` to estimate API cost from reported usage. A missing credential produces an unavailable report. The terminal agent command uses exit code 2 for unavailable, limited or failed runs.

## Evidence discipline

Keep firsthand evidence, hypotheses, synthetic illustrations and measured results explicitly labelled. Do not fabricate validation, metrics, pricing, production outcomes or customer claims.

