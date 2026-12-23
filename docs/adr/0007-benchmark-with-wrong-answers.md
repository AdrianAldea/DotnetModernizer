# 7. Ship a wrong answer with every evaluation case

**Status:** accepted

**Context.** A benchmark can be wrong without anyone noticing: a check that accepts everything gives a perfect score.

**Decision.** Every case has a tempting wrong answer and a correct one. CI plays them back and requires that the first is rejected by execution and the second is accepted. Error messages show expected and actual values but never the reason.

**Consequences.** A case takes longer to write, but its result can be trusted. The recorded answers must never be quoted as model results.
