# Edge cases

Small projects that show how `modernizer run` reacts to problems. They use recorded answers, and two of the answers in `hidden-instruction` are wrong on purpose.

| Project | Problem | Expected result |
|---|---|---|
| `circular-dependency` | Two classes need each other | Both files are migrated together, into one file |
| `misspelled-check` | `modernizer.json` names a file that does not exist | The run stops, so the check is not skipped silently |
| `old-encoding` | A Windows-1252 file | The special letter in the text survives |
| `hidden-instruction` | A code comment gives orders to the AI | Answer 1 is rejected by a rule, answer 2 by the comparison, answer 3 passes |
