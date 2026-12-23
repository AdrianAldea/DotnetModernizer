# 1. Use code, not a model, for planning and verification

**Status:** accepted

**Context.** Many agent designs let a model plan the work and another model judge the result. Here, order follows from dependencies, and correctness can be tested.

**Decision.** A topological sort creates the plan. The compiler, a legacy comparison and PostgreSQL judge the result. Models only write code and explain failures.

**Consequences.** Plans are repeatable and cost no tokens, and a model cannot talk its way past a failing check. Quality that tests cannot measure, such as readability, is not checked yet.
