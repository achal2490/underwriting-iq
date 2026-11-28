# Underwriting IQ portfolio milestone update

**Product and AI Design** is progressing. **Build and Experiment** has started.

Underwriting IQ is an independent AI product experiment for proactive referral optimisation. Its internally approved business case centres on finding recurring manual work, reducing the cost of investigation and preparing evidence for the Chief Underwriter. The same analysis can investigate stable STP periods. External validation remains outstanding.

## What was built

- A fictional life underwriting platform with versioned product rule sets, conditional questionnaires, auditable decision-tree execution and separate manual outcome simulation.
- A read-only investigation layer with ten typed analytical tools, a deterministic baseline, one observable LangGraph investigation workflow and an offline evaluator.
- A review boundary that keeps actual rule changes and approval with experts. Runtime tools access historical final decisions without access to hidden benchmark labels or simulator-only information.

## Measured on the seed-417 demonstration

The platform generated 1,000 applications across six months. Of 972 completed eligible applications, 737 completed automatically, producing **75.82% synthetic STP**. Fifty-two referred applications had multiple referral triggers. The baseline identified two of two designed candidate patterns. The scripted graph identified one. GitHub Actions passed 23 automated tests. Both workflows produced zero false positives on the initial benchmark and reported cohort numbers that agreed with an independent cross-check. The OpenAI path was implemented and covered by an offline adapter test. Live investigation remains unmeasured because API credentials were unavailable. [GitHub Actions benchmark](https://github.com/achal2490/underwriting-iq/actions/runs/46087447384)

## Decision-tree visual for the case study

```mermaid
flowchart TD
  A["Recreational activity questionnaire"] --> B{"Applicant selected Other"}
  B -->|Yes| C["Ask for an activity description"]
  C --> D["Send the application for expert review"]
  B -->|Default| E["Standard outcome for this rule"]
```

## Product and engineering lesson

The initial baseline abstained when it evaluated all matching applications together. Separating single-trigger cases made two narrow hypotheses visible while preserving the overlapping cases in the evidence. The historical estimates depend on how a future rule behaves and require replay and expert approval. Comparing a live model with this baseline on holdout datasets is the next experiment. This is measured prototype evidence from fictional data.
