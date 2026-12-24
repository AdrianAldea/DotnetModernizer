# 15. Load projects in the web app

**Status:** accepted

**Context.** The web app offered only the folders named on the command line, so another project needed a restart. A browser never reveals the real path of a folder that the user picks, and the app has no login.

**Decision.** The server lists folders, and the user picks one or pastes its path. Only folders below one root can be listed or loaded. The root is the home folder, or `--root`. The list shows names only, without hidden folders and links. The loaded projects are kept in `.modernizer/web/projects.json`. The server refuses requests that a browser marks as coming from another site.

**Alternatives.** Uploading the solution works without paths, but copies thousands of files and loses the folder that the patch is for. A native folder dialog needs a desktop, which WSL and containers do not have.

**Consequences.** The page can choose a folder now, but still not the model or the sandbox. [ADR 16](0016-choose-a-local-model-in-the-web-app.md) later allowed local models. Another user of the same computer could open the app and read projects below the root, so choose a small root on a shared computer. Removing a project from the list hides its runs and deletes nothing. A project that is named on the command line can be removed too, and comes back with the next start.
