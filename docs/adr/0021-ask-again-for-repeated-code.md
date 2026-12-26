# 21. Ask again when a rewrite repeats code that failed

**Status:** accepted

**Context.** `samples/legacy-payroll` was rewritten twice with each of two local models, up to three attempts per file. `qwen3:8b` passed 3 of 6 files and `devstral:24b` 1 of 6. No file was saved by a later attempt:

- `devstral:24b` returned the same `Models.cs` three times, although its own lesson named the right fix. The failure text did not say which type was wrong, and the prompt asked to keep the public API, which contained that type. Three other files depend on this one and were never tried.
- Both models met one wrong column type of a PostgreSQL function per attempt, because PostgreSQL reports only the first.
- `qwen3:8b` tried `AddWithValue` and similar methods, which the general ADO.NET classes do not have.

**Decision.**
- Code that is the same as in an earlier failed attempt is not checked again. The model is asked once more within the attempt. That question contains the failures and lessons, but not the failed code, because models tend to copy what they see. A local model gets a temperature of 0.7 and a fixed seed, as in ADR 19.
- A message about code that is not allowed names what was found.
- The prompt says that the names of the public API stay, but not outdated types such as `ArrayList`.
- The notes explain how to create parameters without a driver, and that PostgreSQL compares the column types one by one.

- Upgrades do the same: if a fix repeats edits that failed, or its edits change nothing, the model is asked once more within the attempt, without its earlier edits. In five upgrades of `samples/net6-bookings` and `samples/net6-warehouse` with `qwen3:8b`, such answers used up at least five attempts.

**Alternatives.** More attempts were not the first choice: identical answers stay identical, and each attempt costs time. The notes do not mention that SQL Server truncates the average of integers. The function in the sample depends on it, but the benchmark measures whether a model knows it without help.

**Measured.** Two runs of `legacy-payroll` per model: `devstral:24b` passed 5 of 6 files instead of 1, and `qwen3:8b` 3 as before. In six runs, five answers were repeated. One of the five new answers passed, the other four failed too.

Two causes were found in these runs and fixed afterwards. SQL that is split into several constant texts was rejected as unsafe. And a check of `legacy-orders` explained the wrong problem: it blamed the order of `NULL`, while the model had left out `TOP 3`. The checks now name the expected and the actual rows, like those of the benchmark.

**Consequences.** A repeated answer costs one more call instead of an attempt. If the second answer is the same again, it is checked and the attempt is lost.
