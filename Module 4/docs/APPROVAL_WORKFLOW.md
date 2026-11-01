# Module 4: Approval Workflow and State Machine Specification

> **Service:** Central AI & Human Approval Service  
> **Authoritative Implementations:**  
> - State Machine: [`services/approval/state_machine.py`](file:///D:/IBM/Module%204/Module%204/services/approval/state_machine.py)  
> - Approval Validator: [`services/approval/validator.py`](file:///D:/IBM/Module%204/Module%204/services/approval/validator.py)  
> - Invalidation Detector: [`services/approval/invalidation.py`](file:///D:/IBM/Module%204/Module%204/services/approval/invalidation.py)  
> - Coordinator: [`services/approval/service.py`](file:///D:/IBM/Module%204/Module%204/services/approval/service.py)

---

## 1. Recommendation Lifecycle Overview

Module 4 coordinates the operational decision lifecycle of recommendations generated from fused spatial intelligence. A recommendation begins as an automated, non-executable proposal and can only progress through human-in-the-loop review.

```mermaid
stateDiagram-v2
    [*] --> Draft : Generated
    Draft --> PendingReview : Ingress Proposal Ready

    state PendingReview {
        [*] --> Evaluating
        Evaluating --> 14PointValidationGate : Human Decision Ingested
    }

    PendingReview --> Approved : Valid Decision (APPROVED)
    PendingReview --> Rejected : Valid Decision (REJECTED)
    PendingReview --> Expired : Current Time > valid_until

    Approved --> Completed : Operation Finished
    Approved --> Invalidated : Evidence Altered / Alert Downgraded

    Invalidated --> PendingReview : reinitiate_review_cycle()

    state TerminalStates {
        Rejected
        Expired
        Completed
    }

    TerminalStates --> [*] : Deeply Immutable (No Exit)
```

---

## 2. The Seven Recommendation Lifecycle States

Defined in enum [`RecommendationStatus`](file:///D:/IBM/Module%204/Module%204/services/approval/contracts.py#L42-L55):

| State | Type | Description |
| :--- | :--- | :--- |
| **`Draft`** | Transient | Initial state when a recommendation object is synthesized before being published to the review queue. |
| **`Pending Review`** | Active | Proposal is active and awaiting operator evaluation. Exposed to Module 5 via `GET /cop` and `GET /recommendations`. |
| **`Approved`** | Active | Human operator evaluated evidence, satisfied validation checks, and authorized the proposal. Non-executable status. |
| **`Rejected`** | **Terminal** | Human operator or automated validation gate rejected the recommendation with recorded justification. Cannot be re-opened. |
| **`Expired`** | **Terminal** | Validity window (`valid_until`) elapsed before an operator approved the recommendation. Cannot be revived. |
| **`Invalidated`** | Intermediate | An `Approved` recommendation whose underlying evidence, upstream alerts, or parameters changed. Direct execution is blocked. |
| **`Completed`** | **Terminal** | The approved course of action has run its operational course. Permanent historical record. |

---

## 3. Transition Matrix: Permitted vs. Prohibited Transitions

The state machine [`state_machine.py`](file:///D:/IBM/Module%204/Module%204/services/approval/state_machine.py) enforces a deterministic directed acyclic graph (DAG) of legal transitions.

| Current State | Permitted Next States | Prohibited Next States (Throws `InvalidStateTransitionError`) |
| :--- | :--- | :--- |
| **`Draft`** | `Pending Review` | `Approved`, `Rejected`, `Expired`, `Invalidated`, `Completed` |
| **`Pending Review`** | `Approved`, `Rejected`, `Expired` | `Draft`, `Invalidated`, `Completed` |
| **`Approved`** | `Completed`, `Invalidated` | `Draft`, `Pending Review`, `Rejected`, `Expired` |
| **`Invalidated`** | `Pending Review` | `Draft`, `Approved`, `Rejected`, `Expired`, `Completed` |
| **`Rejected`** *(Terminal)* | *None* | All transitions (Throws `TerminalStateError`) |
| **`Expired`** *(Terminal)* | *None* | All transitions (Throws `TerminalStateError`) |
| **`Completed`** *(Terminal)* | *None* | All transitions (Throws `TerminalStateError`) |

### Critical Invariants Enforced by `validate_transition()`
1. **Mandatory Approval Decision Invariant:** Transition to `Approved` **strictly requires** a valid `ApprovalDecision` instance with `decision == 'APPROVED'`. Any attempt to transition without a human decision raises `InvalidStateTransitionError`.
2. **Terminal State Immutability Invariant:** Once a recommendation enters `Rejected`, `Expired`, or `Completed`, its status can never be altered. Calls to `apply_transition()` raise `TerminalStateError`.
3. **No Silent State Drops:** Attempting an illegal transition aborts the entire transaction; state is never partially or silently mutated.

---

## 4. The Human Decision Process & 14-Point Validation Gate

When an operator reviews a recommendation in Module 5 and submits an [`ApprovalDecision`](file:///D:/IBM/Module%204/Module%204/services/approval/contracts.py#L251-L286), the decision is submitted to `POST /decisions`.

The decision is evaluated by [`ApprovalValidator.validate_and_apply()`](file:///D:/IBM/Module%204/Module%204/services/approval/validator.py#L56-L222) across **fourteen explicit validation requirements**:

```
+-------------------------------------------------------------+
|                 14-POINT VALIDATION GATE                    |
+-------------------------------------------------------------+
|  1. Recommendation Exists?                                  |
|  2. Target recommendation_id Matches Active Recommendation? |
|  3. Evidence Hash Matches Active Evidence Exactly?          |
|  4. Operator Role Authorized by RBAC Policy?                |
|  5. Operator Has Sufficient Risk Level Clearance?           |
|  6. Recommendation Has Not Expired (valid_until)?           |
|  7. Decision signed_at Within Validity Period?              |
|  8. Decision Value is Strictly APPROVED or REJECTED?        |
|  9. Non-Empty Justification Reason Supplied?                |
| 10. Replay Protection: decision_id Never Seen Before?       |
| 11. Cross-Recommendation Approval Blocked (No Cross-Talk)?  |
| 12. Recommendation is Not in a Terminal State?              |
| 13. State Machine Transition Graph Legality Verified?       |
| 14. Transition Applied Exclusively via State Machine?       |
+-------------------------------------------------------------+
```

### Detailed Validation Rules:
1. **Existence:** Target `recommendation_id` must resolve in storage.
2. **Target Matching:** `decision.recommendation_id == recommendation.recommendation_id`.
3. **Evidence Hash Binding:** `decision.evidence_hash == recommendation.evidence_hash`. If an operator viewed evidence state $E_1$, but new telemetry updated the recommendation to $E_2$, the approval is rejected (`EVIDENCE_HASH_MISMATCH`).
4. **Role Permission:** `auth_policy.check_authorization()` verifies the operator's role has permission to issue the decision (`can_approve` or `can_reject`).
5. **Risk Hierarchy Clearance:** Operator's role `max_risk_level` must be $\ge$ the highest risk level among constituent alerts (`CRITICAL` > `HIGH` > `MEDIUM` > `LOW`).
6. **Recommendation Expiration:** Evaluates `current_time <= recommendation.valid_until`. Expired proposals are rejected (`RECOMMENDATION_EXPIRED`).
7. **Signature Validity Window:** Evaluates `decision.signed_at <= recommendation.valid_until`. Post-dated signatures exceeding validity are rejected.
8. **Valid Decision Type:** Must match `DecisionType.APPROVED` or `DecisionType.REJECTED`.
9. **Mandatory Justification:** `decision.reason` must contain non-whitespace text. Empty strings or missing rationales are rejected (`MISSING_REASON`).
10. **Replay Prevention:** `decision.decision_id` is checked against `validator.processed_decision_ids` and the `processed_decisions` database table. Replays are rejected (`REPLAY_DETECTED`).
11. **Cross-Talk Prevention:** Decision $D_A$ targeting Recommendation $A$ cannot approve Recommendation $B$.
12. **Terminal Invariant:** Recommendations in `Completed`, `Rejected`, or `Expired` reject any incoming decision (`TERMINAL_STATE`).
13. **Transition Validation:** Evaluates legality in `VALID_TRANSITIONS`.
14. **State Machine Delegation:** Calls `apply_transition()`, returning a new immutable `Recommendation` dataclass with updated status.

---

## 5. Decision Replay Prevention Across Restarts

Replay attacks (resubmitting an old approval decision to re-authorize an action or overwrite a rejection) are defeated at two levels:

1. **In-Memory Cache:** `validator.processed_decision_ids` maintains an in-memory set of all decision IDs seen during the process lifetime.
2. **Persistent Database Constraint:** The `processed_decisions` table enforces a primary key constraint on `decision_id`:
   ```sql
   INSERT INTO processed_decisions (decision_id, recommendation_id, processed_at, outcome)
   VALUES (?, ?, ?, 'ACCEPTED');
   ```
   If a duplicate `decision_id` is submitted, the insert throws an integrity error.
3. **Restart Recovery:** On startup, `ApprovalService._recover_state()` calls `storage.load_processed_decision_ids()`, hydrating the in-memory validator cache from disk. Replaying a decision after server restart is blocked with 100% certainty (empirically verified in Benchmark Scenario C).

---

## 6. Dynamic Invalidation Engine (`invalidation.py`)

In dynamic operational environments, situations change after an operator has granted approval. Module 4 continuously monitors active recommendations via [`InvalidationDetector`](file:///D:/IBM/Module%204/Module%204/services/approval/invalidation.py).

### 6.1 Invalidation Trigger Conditions
An `Approved` recommendation is automatically transitioned to `Invalidated` if any of the following occur:

1. **Evidence Alteration:** Upstream sensor updates compute a new `evidence_hash` different from the hash signed by the operator.
2. **Task Modification:** Candidate action changes (e.g. from `inspect area` to `verify equipment`).
3. **Rationale Alteration:** Scoring weights or explanations shift.
4. **Policy Version Bump:** The central policy version changes (e.g. from `1.0.0` to `2.0.0`).
5. **Validity Window Change:** The operational validity window is modified.
6. **Upstream Alert Status Change:** Constituent Module 3 alerts transition to `DOWNGRADED`, `SUPERSEDED`, `EXPIRED`, or `INVALIDATED`.

### 6.2 Prior Approval Preservation (`InvalidationRecord`)
When invalidation occurs, Module 4 does **not** erase the prior approval. It creates an [`InvalidationRecord`](file:///D:/IBM/Module%204/Module%204/services/approval/invalidation.py#L35-L46) capturing:
- `recommendation_id`: Associated recommendation.
- `invalidation_reason`: Detailed semicolon-separated list of detected changes.
- `previous_approval`: The full original `ApprovalDecision` (operator ID, timestamp, original reason).
- `invalidated_at`: Invalidation timestamp.
- `original_evidence_hash` vs. `new_evidence_hash`.
- `original_recommendation_hash` vs. `new_recommendation_hash`.

This record is persisted to `invalidation_history` and logged in the append-only `AuditLedger`.

### 6.3 Re-Initiation of the Review Cycle
Direct execution of an invalidated recommendation is impossible. To proceed, the recommendation must restart its review cycle via:

```python
pending_rec = service.reinitiate_review_cycle(recommendation_id)
```

This transitions the recommendation from `Invalidated` $\longrightarrow$ `Pending Review`. The operator must inspect the updated evidence and issue a completely new `ApprovalDecision`.

---

## 7. Audit History Traceability

Both accepted decisions and rejected attempts are committed to the append-only audit ledger:

```mermaid
graph LR
    subgraph AuditLedger ["Cryptographic Hash-Chained Audit Ledger"]
        A1["Entry #1: Seq 1\nDecision: APPROVED\nTransition: Pending Review -> Approved\nHash: sha256:1111..."]
        A2["Entry #2: Seq 2\nDecision: INVALIDATED\nTransition: Approved -> Invalidated\nPrevHash: sha256:1111...\nHash: sha256:2222..."]
        A3["Entry #3: Seq 3\nDecision: APPROVED\nTransition: Pending Review -> Approved\nPrevHash: sha256:2222...\nHash: sha256:3333..."]
        A1 --> A2 --> A3
    end
```

Every response emitted from `POST /decisions` includes the cryptographic `audit_ref`, binding the human operator's action permanently to the ledger.
