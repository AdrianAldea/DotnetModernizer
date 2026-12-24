# Evaluation

24 small migrations, 12 in C# and 12 in SQL. Each hides one trap where the obvious modern version behaves differently from the legacy code, such as `AVG` over integers, which SQL Server truncates.

```bash
uv run modernizer eval                      # recorded answers: checks the benchmark itself
uv run modernizer eval --model <provider:model> --repeats 3
```

## What a case contains

```text
cases/cs-midpoint-rounding/
  case.json          the trap, and which knowledge notes explain it
  modernizer.json    a normal project file
  src/ or sql/       the legacy file
  checks/            inputs for C#, assertions for SQL
  replay/            a tempting wrong answer, the correct answer, and the lesson
```

## How to read the result

- **Benchmark check.** With recorded answers, every wrong answer must fail when it is executed, and every correct one must pass. CI enforces this, so a case cannot pass by accident.
- **Documented and undocumented traps.** The knowledge notes explain 6 of the traps and say nothing about the other 18. Notes should help with the first group. The second group shows what the model does without help.
- **One attempt and several.** Both come from the same run: a file that passed on attempt 2 counts as failed for one attempt.
- **Intervals.** With 24 cases, one run cannot separate 80% from 90%. Use `--repeats` and compare the intervals.
- **Errors.** Provider errors are listed separately and never counted as wrong answers.

## Limits

- The expected SQL results come from documented SQL Server behavior. They were not recorded on a real SQL Server.
- C# expectations come from the legacy source compiled on .NET 10, not on .NET Framework.
- One person wrote both the notes and the cases, and each case has a single trap. Real files are longer and mix several.
- The detected risks are part of every setup, so "without notes" is not the bare model.
