# 9. The old version is the specification of an upgrade

**Status:** accepted

**Context.** A solution that compiles on a newer .NET version can still behave differently. In the sample, four of five results changed without a warning. Existing tests rarely cover this.

**Decision.** Run the old version first and record test results, program output and HTTP responses. Run it twice, and ignore what differs between the two runs. The upgrade is accepted only when the new version gives the same results.

**Consequences.** Every upgrade needs the old SDK image and takes longer. Old bugs are kept on purpose. Without tests or checks nothing can be compared, and the report says so.
