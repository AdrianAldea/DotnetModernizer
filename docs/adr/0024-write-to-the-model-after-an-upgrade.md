# 24. Write to the model after an upgrade

**Status:** accepted

**Context.** `devstral:24b` ended the upgrade of a project with one open problem, because its last two attempts repeated a fix for another problem. The person saw at once what was wrong, but the only choices were to edit the code or to start again from the beginning.

**Decision.**
- When an upgrade has ended, the person can write to the model that made it. The graph starts again at `fix`, with the current files and the recorded behavior of the old version.
- The model sees the message, the earlier conversation, its last eight attempts, the files that the messages name and the files that it changed. Its `explanation` is the reply. An answer without edits ends the turn.
- A question has a button of its own. Then the model gets a form for the answer that has no place for edits. In the first test, `devstral:24b` spent three attempts on fixes when it was only asked why something happens.
- Every request, with or without a message, also lists the usings that hold for a whole project (`global using`, `ImplicitUsings`, `<Using>`). Files are shown whole, so the others are visible there.
- A message gives three attempts. They end early when the solution builds and behaves like the old version, because the person decides about the rest.
- **A message changes what the model tries, never what is accepted.** The guard, the build and the comparison are the same. There is one exception: when nothing is broken, a change with an equal result is kept, because the person may simply want other code.
- Messages and answers are entries of the history in the checkpoint ([ADR 8](0008-web-app-polls-checkpoints.md)). The message is stored before any work starts, so it survives if Docker is off.
- Each new result gets a folder of its own, such as `after-message-2`. The person may already have edited the files of the first one.
- Replies are not stored as lessons, because they answer a person.

**Alternatives.** A free chat that can change files without the comparison would be faster, but then nobody knows whether the upgrade is still right. New runs with an extra instruction would repeat the baseline and lose the fixes that were kept.

**Consequences.** Small models may still repeat themselves or misread a message. A long conversation uses up the context of a local model, so only its last ten entries are shown. Rewrites have no conversation yet.
