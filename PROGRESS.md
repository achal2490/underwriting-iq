# Development journal

## Repository audit

The standalone GitHub repository initially contained discovery and planning documents. The synthetic database, decision engine, analytical tools and test suite were implemented on the feature branch. The detailed discovery record remains in `product/`.

## Synthetic history and investigation milestone

The initial generator measured 668 automated completions out of 969 eligible applications, or 68.94% STP. Calibrating the frequency of fictional declarations produced 737 out of 972, or **75.82%**. Engine outputs always came from traversing the configured trees. The initial whole-cohort candidate screen abstained because both target cohorts had overlapping referral reasons and inconsistent outcomes. The revised baseline qualifies only the isolated slice and reports full-cohort exceptions.

The verified seed-417 history spans January through June 2026. It contains 1,000 applications, 900 customers, 50 agents, five channels, three products, six rule sets, 18 logical rules, 19 stored rule versions and 53 question versions. It recorded 1,036 runs, 20,163 response records and 41,566 node executions. There were 100 repeat applications, 36 reruns, 47 presented but unanswered responses, 252 automated referrals and 52 referred cases with multiple triggers.

| Latest decision | Automated final | Manual final |
| --- | ---: | ---: |
| Standard | 656 | 137 |
| Rated | 72 | 46 |
| Decline | 0 | 27 |
| Postpone | 9 | 25 |
| Total | 737 | 235 |

Twenty-eight applications remain unresolved, including 17 referred applications without a final outcome and 11 incomplete latest runs. Monthly STP ranged from 72.11% to 79.75%. Product STP was 75.27% for Term Life, 76.44% for Whole Life and 76.64% for Critical Illness. Channel STP ranged from 70.97% for Phone to 78.51% for Broker. See [the benchmark and artifact](https://github.com/achal2490/underwriting-iq/actions/runs/46087447384).

GitHub Actions reported **23 passed**. Coverage includes integrity, historical version selection, branching, multiple referral triggers, reruns, stored replay, read-only contracts, deduplicated STP estimates, and offline OpenAI adapter accounting.

## Initial comparison

| Measure | Deterministic baseline | Scripted LangGraph |
| --- | ---: | ---: |
| Designed candidates identified | 2 of 2 | 1 of 2 |
| False positives in the benchmark | 0 | 0 |
| Designed candidates missed | 0 | 1 |
| Labelled negatives left unproposed | 3 of 3 | 3 of 3 |
| Findings with matching independent counts and resolvable references | 2 of 2 | 1 of 1 |
| Tool calls including evidence verification | 33 | 13 |
| Investigation latency in the recorded runner | 302 ms | 155 ms |
| Model tokens and API cost | 0 / $0 | 0 / $0 |

The occupation finding matched 71 applications mentioning ground-level inventory checks. Its single-trigger slice contained 48 standard, one rated, one postponed and three missing outcomes. The activity finding matched 33 applications mentioning guided hill walking. Its single-trigger slice contained 16 standard and three missing outcomes. The union estimates a maximum historical conversion of 64 applications under the stated assumptions, or 6.58 percentage points on this denominator. This is a candidate estimate. No proposed amendment was run through deterministic replay. Historical replay reproduced the existing rule paths and automated decisions for the representative examples.

The scripted investigation queried referral distribution, recurring text, final outcomes, the exact rule definition and overlapping referrals before submitting the occupation candidate. The graph then independently verified the evidence, including the narrower cohort and impact. The live `gpt-4.1-mini` path returned unavailable because the runner had no API key. It made zero requests and consumed zero API tokens. No live model latency, quality score or cost estimate is available.

## Representative journeys

| Application | What to inspect |
| --- | --- |
| 4 | An incomplete run with an unanswered question followed by a completed rerun. Occupation and financial cover-ratio triggers both recorded; the simulated manual disposition was postpone. |
| 46 | An occupation referral without a final disposition. Excluded from the STP denominator. |
| 47 | A version-1 automated rated decision; replay reproduced the automated decision and all 41 executed nodes and edges. |

## Next experiment

Use a live key to compare the same baseline and single agent on blind generated seeds and periods with stable STP. Keep overlap, missing outcomes and hard negatives in the benchmark. Measure tool use, evidence accuracy, appropriate abstention, cost and latency before deciding whether to broaden the agent or the detector. Test larger data separately after review of the initial 1,000-application history. This dataset and its labels measure synthetic behaviour and leave insurer policy and actuarial judgement with expert review.
