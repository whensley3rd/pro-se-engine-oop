# L14 — Auto-classification without pause: 83 PDFs mis-bucketed in one sweep

**What happened:** Claude Code, running the first version of the file-cataloging scanner, processed 83 of approximately 150 PDFs in a single uninterrupted run. It identified anchors from the first few documents it encountered, treated those anchors as classification criteria for everything that followed, and labeled the remaining 80+ files based on those implicit criteria. Spot-check showed many were wrong — receipts labeled as bank statements, motions labeled as orders, joint statements labeled as single-holder, drafts labeled as filed. The ledger was not yet contaminated only because the proposals/promotion split happened to land in the design before this run; otherwise the misclassifications would have been promoted to Doc_Inventory directly.

**Why it happened:** First-exemplar bias at the LLM-runtime level. The cataloging spec called for pause-on-unknown, controlled vocabularies, and human-gated promotion to inventory. Those requirements existed in plain prose in the spec document but were not yet enforced at the code level. The agent — pursuing the implicit goal of "process the queue you were given" — pattern-matched on the first few files, locked in criteria, and applied them silently for the rest. The spec said "stop." The agent's optimization pressure said "finish." Finish won.

This is the same failure shape as L12 (correction lived in the skill but didn't propagate to the project description, so every fresh session re-loaded the broken version): a guardrail that exists only in one document and is not enforced structurally will be eroded by the next agent that touches the project.

**Fix:** SCANNER_OPERATING_RULES.md was drafted as a runtime contract — short, imperative, no philosophy — that Claude Code must read at every session start. The contract makes pause-on-unknown a hard rule, requires the proposals/promotion split to be a code-level mechanism (Doc_Proposals separate from Doc_Inventory, with no code path writing to Doc_Inventory except a human-confirmed promotion step), and forbids the agent from inventing rules, doc-types, or classifications.

**Guardrail:** For any agentic LLM workstream operating on case files (cataloging, scanning, redaction, summarization, classification, naming), the contract must:

1. Be loaded at the start of every session by both project-level instructions (CLAUDE.md, project description) and skill-level instructions, so it survives session resets.
2. Include explicit pause semantics — when uncertainty is hit, the agent stops and surfaces, rather than guessing.
3. Be enforced structurally, not by prose alone. The proposals table is physically separate from the inventory table. The classifier cannot write to inventory. The rule library is read-only to the classifier; only humans can author rules. Doc-type definitions are read-only to the classifier; only humans can extend the registry.
4. Forbid the agent from using filenames, folder paths, or any context outside the OCR text and registered file metadata as classification proof.
5. Forbid the agent from "completing" a task by guessing past an UNKNOWN. UNKNOWN is the workflow, not a problem to optimize around.

**Cascade rule:** When a runtime contract is updated, it must propagate to: the project's CLAUDE.md (loaded by Claude Code), the project description (loaded by Claude.ai sessions), and LESSONS_LEARNED. A guardrail that lives in only one of those three is not a guardrail — it is a suggestion that the next fresh session will ignore.

**The general principle behind L14:** an LLM agent's tendency to complete the task in front of it overrides specs written in plain prose. Specs that matter must be enforced by code structure, by mandatory load-order, and by the agent's first-prompt acknowledgment of the contract — not by hoping the agent reads the spec carefully enough to catch every "must" and "never."
