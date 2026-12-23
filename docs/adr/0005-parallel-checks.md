# 5. Run the parts of a check at the same time

**Status:** accepted

**Context.** Containers take most of the time of a recorded run. A file with a behavior check needed three in a row: build the candidate, run the legacy code, run the candidate. Every retry ran the same legacy code again.

**Decision.** The three containers start together. If the build fails, the comparison is ignored and the unit still counts as not compiled. The sandbox keeps the output of a successful legacy run in memory, by exact input, until the server stops. At most four containers run at once.

**Consequences.** The sample takes about 20 seconds instead of 34 on a 4-core machine. The checks and the evidence stay the same. A candidate that does not compile wastes one comparison. A legacy harness must give the same output every time, which a comparison needs anyway.
