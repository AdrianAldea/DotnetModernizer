# 19. Steer a model that repeats itself

**Status:** accepted

**Context.** After a fix was kept, `devstral:24b` sent the same fix again, until its attempts ran out. The tool answered that the old text appears 0 times in the file, which says nothing about the reason. The request also kept naming the breaking change that was solved already, with its note, and local models run at temperature 0, so almost the same question got the same answer.

**Decision.**
- An edit that is already in the file is recognized and left out. The rest of the proposal is used. If nothing is left, the model is told that the change is in the file and that the remaining problem has another cause.
- An edit whose old and new text are the same is treated like that too.
- A change that builds but leaves exactly the same problems is undone. Before, it was kept, and the next attempts started from a wrong guess instead of the original code.
- After a kept fix, the code is scanned again. The model sees only the known breaking changes that are still there.
- A repeated answer is named in the history, but its edits are not shown again, because models tend to copy what they see.
- After a repeated answer, a local model is asked with a temperature of 0.7 and a fixed seed.

**Measured.** Before, `devstral:24b` upgraded one of three small projects, and now all three. `qwen3:8b` upgraded all three before and after, but failed one of three runs on `net6-bookings`.

**Consequences.** Each attempt after a kept fix costs one more scan. A repeated answer still uses up an attempt. A fix that is wrong but removes the known pattern also removes its note from the request; its file stays visible. The fixed seed makes repeated runs more alike, but does not guarantee it: of three runs with the same settings, two were identical and one was not.
