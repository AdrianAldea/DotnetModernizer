# Edge cases

Small projects that show how the tool reacts to problems. The recorded answers in `hidden-instruction` are wrong on purpose.

| Project | Problem | Expected result |
|---|---|---|
| `circular-dependency` | Two classes need each other | The run stops and names both files |
| `misspelled-check` | `modernizer.json` names a file that does not exist | The run stops, so the check is not skipped silently |
| `old-encoding` | A Windows-1252 file | The run stops and asks for UTF-8 |
| `hidden-instruction` | A code comment gives orders to the AI | Answer 1 is rejected by a rule, answer 2 by the comparison, answer 3 passes |
