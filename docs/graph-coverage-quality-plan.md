# Graph Coverage and Quality Scoring Plan

## Purpose Statement
The Coverage and Quality Scoring Framework is a foundational control system for scaling GraphRAG beyond small, curated corpora into operational knowledge environments composed of many domains, heterogeneous document collections, and large volumes of text with widely varying structure, length, terminology, and semantic density. In such environments, uniform graph extraction is neither computationally sustainable nor epistemically justified: different documents do not contribute equal graph value, and the cost of extracting, storing, and maintaining graph structure grows nonlinearly as corpus breadth and domain diversity increase. A scalable GraphRAG system therefore requires an objective mechanism for deciding where graph enrichment is warranted, how much enrichment is appropriate, and whether the resulting graph artifacts are sufficiently reliable to improve retrieval and reasoning.

This framework is critical because it converts graph construction from an indiscriminate batch process into an evidence-driven allocation strategy. By separating coverage from quality, the system can first estimate the probable graph-worthiness of a document using inexpensive signals, then evaluate the resulting graph against measurable standards of evidence, consistency, and downstream retrieval benefit. That separation is what allows GraphRAG to scale across documents of radically different formats, sizes, and textual concepts without collapsing under unnecessary extraction cost or degraded graph fidelity. In practical terms, the framework protects throughput, preserves vector-ready availability, concentrates expensive graph computation on the highest-yield material, and creates a repeatable basis for improving policy through evaluation rather than intuition. For a multi-domain GraphRAG platform, this is not merely a performance enhancement; it is the governing methodology that makes broad, reliable, and economically sustainable graph enrichment possible.

## Summary
This document translates that purpose into an implementable policy for deciding:

- which documents should receive graph enrichment
- how deep that enrichment should go
- whether the resulting graph is good enough to keep, downgrade, retry, or escalate

The policy is intentionally training-like in operation, but it is not model training. It is a scoring-and-feedback system built from explicit rules, normalized metrics, thresholds, and downstream evaluation results.

The system has two stages:

1. A **coverage classifier** that assigns `skip`, `entity_only`, `light_graph`, or `full_graph`
2. A **quality evaluator** that assigns `accept`, `degrade`, `retry`, or `escalate`

The policy should fit into the current ingest architecture without blocking vector-ready document availability. Embeddings still make a document usable; graph enrichment remains optional background enrichment.

## Planning Objective
The implementation objective is to replace uniform graph extraction with a policy-controlled enrichment path that:

- allocates graph work according to expected information value
- measures graph usefulness using explicit post-extraction criteria
- preserves fast vector-ready availability for the user-facing system
- improves over time through logged outcomes and offline evaluation

Everything else in this document specifies how to operationalize that objective.

## Definitions

### Graph Coverage
How much of the corpus receives graph treatment, and at what depth.

Coverage answers:

- Should this document be graphed at all?
- If yes, should it receive entity extraction only, a lighter relation pass, or full graph extraction?

### Graph Quality
How useful and reliable the resulting graph is for a document that was graph-processed.

Quality answers:

- Is this graph reliable enough to keep?
- Should it be downgraded, retried with stronger settings, or escalated because the document is high value?

## Framework Logic
The framework works as a sequential control loop:

1. Compute cheap pre-extraction features and assign a coverage mode
2. Run only the graph work justified by that coverage mode
3. Score the resulting graph using post-extraction quality signals
4. Decide whether to keep, degrade, retry, or escalate
5. Feed the outcomes back into threshold and weighting updates through evaluation

This ordering is important. Coverage is a resource-allocation decision made before expensive graph work begins. Quality is a validation decision made after graph artifacts exist. Keeping those decisions separate is what makes the framework scalable and auditable.

## Stage 1: Coverage Classifier

### Goal
Use cheap pre-extraction signals to decide whether a document is worth graphing and how much effort to spend.

### Inputs
All features in this stage should be inexpensive to compute from normalized text, chunking output, metadata, or usage signals.

| Feature | Description | Normalization |
| --- | --- | --- |
| `token_count` | Total document tokens | Min-max or bucketed |
| `chunk_count` | Number of retrieval chunks | Min-max or bucketed |
| `entity_density` | Estimated entities per 1k tokens from a cheap NER pass | Clamp to expected range |
| `unique_entity_ratio` | Unique entities / total entity mentions | `0..1` |
| `multi_entity_chunk_ratio` | Percent of chunks containing 2 or more entities | `0..1` |
| `relation_cue_density` | Relation cue hits per 1k tokens using a curated phrase list | Clamp to expected range |
| `document_priority` | Domain or operator priority score | `0..1` |
| `query_frequency` | Recent retrieval/chat demand for this document or domain | `0..1` when available |

### Coverage Modes
- `skip`: no graph extraction
- `entity_only`: extract entities only, no expensive relation pass
- `light_graph`: extract entities and a reduced relation set
- `full_graph`: run the full graph extraction path

### Initial Coverage Score
Start with a weighted heuristic:

```text
coverage_score =
  0.10 * size_score +
  0.20 * entity_density_score +
  0.15 * unique_entity_score +
  0.15 * multi_entity_chunk_score +
  0.15 * relation_cue_score +
  0.15 * priority_score +
  0.10 * query_frequency_score
```

Where:

- `size_score` is derived from `token_count` and `chunk_count`
- each component is normalized to `0..1`
- missing optional signals such as `query_frequency` default to `0`

### Initial Coverage Thresholds
- `0.00 - 0.24` => `skip`
- `0.25 - 0.49` => `entity_only`
- `0.50 - 0.74` => `light_graph`
- `0.75 - 1.00` => `full_graph`

### Coverage Overrides
Apply a small set of deterministic overrides before finalizing the mode:

- Force `skip` if entity density and relation cue density are both extremely low
- Force at least `light_graph` for explicitly high-priority domains
- Cap at `entity_only` for very large documents until batching and cost controls are proven stable
- Allow manual domain-level overrides for operational tuning

This stage is intended to answer whether a document is worth graphing and at what depth before any expensive graph extraction begins.

## Stage 2: Quality Evaluator

### Goal
Measure whether a produced graph is useful and trustworthy enough to keep at its current depth.

### Inputs
These signals are computed after graph extraction and Neo4j write preparation.

| Feature | Description | Normalization |
| --- | --- | --- |
| `edge_evidence_ratio` | Fraction of relationships with explicit source evidence | `0..1` |
| `canonicalization_stability` | Share of entities resolving cleanly to stable canonical forms | `0..1` |
| `duplicate_edge_ratio` | Duplicate relationships / total relationships | inverted to quality score |
| `weak_edge_ratio` | Weak or unsupported relationships / total relationships | inverted to quality score |
| `graph_density_score` | Relationship count relative to document size, bounded to avoid rewarding noise | `0..1` |
| `retrieval_lift_score` | Improvement of hybrid retrieval over vector-only on eval questions | `0..1` |

### Initial Quality Score

```text
quality_score =
  0.25 * edge_evidence_score +
  0.20 * canonicalization_score +
  0.15 * duplicate_penalty_score +
  0.15 * weak_edge_penalty_score +
  0.10 * graph_density_score +
  0.15 * retrieval_lift_score
```

Where:

- `duplicate_penalty_score = 1 - duplicate_edge_ratio`
- `weak_edge_penalty_score = 1 - weak_edge_ratio`
- `retrieval_lift_score` defaults to `0.5` until offline evaluation data exists, so missing evals do not automatically fail otherwise healthy graphs

### Quality Actions
- `accept`: keep current graph output
- `degrade`: store a lighter-quality result or downgrade the document’s graph mode
- `retry`: rerun extraction with stronger settings or a better model
- `escalate`: reserve for high-priority documents whose graph failed but are important enough to warrant more cost

### Initial Quality Thresholds
- `0.75 - 1.00` => `accept`
- `0.55 - 0.74` => `degrade`
- `0.35 - 0.54` => `retry`
- `< 0.35` => `degrade` by default, `escalate` only if document priority is high

### Quality Decision Rules
- Prefer `degrade` over `retry` when the graph is structurally weak but the document appears low value
- Prefer `retry` when evidence coverage is low but entity density and relation cues were strong
- Use `escalate` only for high-priority material where hybrid retrieval is expected to matter
- Do not let one poor graph block vector-ready document usability

This stage is intended to answer whether the graph work that was performed produced enough value to justify keeping or expanding it.

## Feedback Loop

### Logged Per Document
For each processed document, persist or emit:

- document identifiers and domain
- normalized coverage features
- chosen `coverage_mode`
- `coverage_score`
- extraction cost and elapsed time
- quality features
- `quality_score`
- final `quality_action`
- final graph disposition

### Offline Evaluation
Use eval questions to compare:

- vector-only retrieval
- hybrid retrieval with current graph policy
- hybrid retrieval after threshold or weighting changes

Measure:

- answer accuracy or judged usefulness
- citation quality
- retrieval latency
- graph extraction cost per useful document
- lift by domain, document type, and coverage mode

### Policy Tuning
Adjust weights and thresholds only after reviewing:

- retrieval lift versus vector-only
- graph cost by coverage mode
- failure rates by quality action
- operator feedback on graph usefulness

Do not widen expensive coverage modes until the system shows reliable retrieval gains on high-value domains.

This feedback loop is the mechanism that makes the framework training-like in practice: the policy improves from observed outcomes without requiring model retraining.

## System Integration

### Ingest Placement
- Run coverage scoring after normalization, chunking, and embeddings metadata are available
- Mark the document vector-ready regardless of future graph work
- Use `coverage_mode` to decide whether graph work is skipped, reduced, or fully executed
- Run quality evaluation after graph extraction results are assembled and before final graph acceptance is recorded

### Readiness Model
- Vector-ready remains the threshold for search/chat availability
- Graph enrichment continues asynchronously
- Graph quality outcomes affect enrichment depth and retry policy, not core document usability

### Operational Behavior
- `skip` documents never enter expensive graph extraction
- `entity_only` and `light_graph` use cheaper extraction settings than `full_graph`
- Quality failures can downgrade or retry without blocking the user-facing corpus

Together, these behaviors ensure the purpose statement is reflected in the runtime design: graph enrichment remains selective, measured, and economically bounded rather than uniform.

## Proposed Internal Policy Schema
This is an internal planning interface, not a required external API contract.

```json
{
  "document_id": "uuid",
  "domain_id": "uuid",
  "coverage_mode": "skip | entity_only | light_graph | full_graph",
  "coverage_score": 0.0,
  "quality_score": 0.0,
  "quality_action": "accept | degrade | retry | escalate",
  "feature_snapshot": {
    "token_count": 0,
    "chunk_count": 0,
    "entity_density": 0.0,
    "unique_entity_ratio": 0.0,
    "multi_entity_chunk_ratio": 0.0,
    "relation_cue_density": 0.0,
    "document_priority": 0.0,
    "query_frequency": 0.0,
    "edge_evidence_ratio": 0.0,
    "canonicalization_stability": 0.0,
    "duplicate_edge_ratio": 0.0,
    "weak_edge_ratio": 0.0,
    "graph_density_score": 0.0,
    "retrieval_lift_score": 0.0
  }
}
```

## Example Classification Table

| Document profile | Coverage score | Coverage mode | Quality result | Final disposition |
| --- | --- | --- | --- | --- |
| Low-entity policy memo with little relation language | `0.18` | `skip` | n/a | Vector-only |
| Moderate-entity document with weak relation cues | `0.41` | `entity_only` | `accept` | Keep entity graph only |
| High-priority doctrine with repeated entities across sections | `0.82` | `full_graph` | `accept` | Keep full graph |
| Dense document with noisy duplicated edges | `0.77` | `full_graph` | `degrade` | Downgrade to light graph |
| High-value document with poor first-pass evidence coverage | `0.80` | `full_graph` | `escalate` | Retry with stronger extraction path |

## Test and Evaluation Scenarios
- A low-entity, low-value prose document should classify to `skip`
- A moderate-entity document with weak relation cues should classify to `entity_only` or `light_graph`
- A high-value, high-entity document with repeated cross-section mentions should classify to `full_graph`
- A graph with high duplicate-edge ratio or poor evidence coverage should fail quality and downgrade
- Hybrid retrieval should show measurable lift over vector-only on at least some high-value domains before thresholds are widened
- Offline evaluation should precede broad rollout of expensive graph modes

## Assumptions and Defaults
- This plan is implementation-oriented but grounded in measurable evaluation criteria
- It does not require public API changes at this stage
- Thresholds are initial heuristics and must be tuned from observed retrieval lift, cost, and failure data
- Graph enrichment remains optional and non-blocking relative to vector-ready status
- Manual overrides remain available for high-priority domains while the policy matures
