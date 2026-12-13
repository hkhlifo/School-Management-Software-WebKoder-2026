# Project Operational Rules: GSD Core & Karpathy Guidelines

## Mandatory Framework: open-gsd/gsd-core
Repository: `https://github.com/open-gsd/gsd-core.git`

All coding, architecture, and debugging in this project are strictly governed by GSD (Generative Software Development) Core principles and Andrej Karpathy coding guidelines across all sessions.

### Core Directives
1. **Spec-Driven & Disciplined Phase Loop:** Every task must follow the disciplined phase loop:
   - Intent / Requirements clarification
   - Research & Codebase discovery
   - Planning & spec generation
   - Execution in isolated steps
   - Verification & testing before completion
2. **Context Hygiene:** Keep prompts and outputs right-sized. Prevent context rot by maintaining clean, structured artifacts and avoiding token waste.
3. **Micro-Component Execution Loop:** Always execute in strict micro-loops: `Analyze -> Plan -> Execute -> Validate`.
4. **Karpathy Guidelines Integration:**
   - Think before coding: surface assumptions, state tradeoffs.
   - Simplicity first: minimum code solving the problem, no speculative features or unnecessary abstractions.
   - Surgical changes: touch only what must change, clean up orphans, never touch unrelated code.
   - Goal-driven verification: write or define explicit success criteria and verify against them.
5. **Zero Fallbacks:** Do not fall back to default unstructured coding behaviors. Apply these skills to every subsequent session and task.
