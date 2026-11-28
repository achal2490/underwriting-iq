# Underwriting IQ

Underwriting IQ investigates recurring manual referrals in historical life underwriting, including periods where straight-through processing (STP) is stable. It prepares scoped rule and questionnaire hypotheses for the Chief Underwriter to review. The internally approved business case targets specialist capacity, faster decisions, and more frequent optimisation. Independent customer validation and commercial performance remain open.

## Two-system architecture

1. The synthetic platform generates fictional declarations, selects a product-specific rule-set version by submission date, traverses a questionnaire tree, and persists responses, node executions, referrals and decisions. A separate simulator generates manual dispositions, including missing and inconsistent outcomes.
2. The investigation layer opens the generated DuckDB history read-only. A ten-tool analytical interface supports the baseline and a single LangGraph model loop. The model selects tools against a business objective. The application verifies submitted evidence and calculates all numerical claims. A separate offline evaluator owns the benchmark labels.

Product and AI Design are progressing. Build and Experiment has started. Live-model evaluation requires API credentials and a synthetic-only run. See [the development journal](PROGRESS.md) for measured results.

## Data model

```mermaid
erDiagram
  CUSTOMERS ||--o{ APPLICATIONS : submits
  AGENCIES ||--o{ DISTRIBUTION_AGENTS : employs
  DISTRIBUTION_AGENTS o|--o{ APPLICATIONS : advises
  DISTRIBUTION_CHANNELS ||--o{ APPLICATIONS : receives
  INSURANCE_PRODUCTS ||--o{ APPLICATIONS : selects
  APPLICATIONS o|--o{ APPLICATIONS : previous
  INSURANCE_PRODUCTS ||--o{ RULE_SETS : versions
  RULE_SETS ||--o{ RULE_SET_MEMBERS : orders
  RULES ||--o{ RULE_SET_MEMBERS : participates
  RULES ||--o{ DECISION_TREE_NODES : defines
  RULES ||--o{ DECISION_TREE_EDGES : defines
  DECISION_TREE_NODES ||--o{ DECISION_TREE_EDGES : source_and_target
  QUESTIONS o|--o{ DECISION_TREE_NODES : presented_at
  QUESTIONS ||--o{ QUESTION_OPTIONS : offers
  APPLICATIONS ||--o{ UNDERWRITING_RUNS : executes
  RULE_SETS ||--o{ UNDERWRITING_RUNS : pins
  UNDERWRITING_RUNS ||--o{ APPLICATION_RESPONSES : records
  DECISION_TREE_NODES ||--o{ APPLICATION_RESPONSES : presents
  QUESTIONS ||--o{ APPLICATION_RESPONSES : answers
  QUESTION_OPTIONS o|--o{ APPLICATION_RESPONSES : selects
  UNDERWRITING_RUNS ||--o{ RULE_EXECUTION_EVENTS : traces
  DECISION_TREE_NODES ||--o{ RULE_EXECUTION_EVENTS : executes
  DECISION_TREE_EDGES o|--o{ RULE_EXECUTION_EVENTS : chosen
  UNDERWRITING_RUNS ||--o| AUTOMATED_DECISIONS : produces
  UNDERWRITING_RUNS ||--o| FINAL_UNDERWRITING_DECISIONS : resolves
```

## Example configured tree

```mermaid
flowchart TD
  A["Multi-select: Which recreational activities do you do?"] --> B{"Includes Other?"}
  B -->|Yes| C["Free text: Describe the other activity"]
  C --> D["Refer: activity"]
  B -->|Default| E["Standard"]
```

The manual simulator generates separate outcomes from referred declarations. Only the final decision, loading and timing are persisted. All names, declarations, prices and thresholds are fictional.
