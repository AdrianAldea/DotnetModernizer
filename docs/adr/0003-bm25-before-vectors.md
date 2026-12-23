# 3. Start retrieval with BM25

**Status:** accepted

**Context.** The knowledge base has nine short notes. Queries contain exact names such as `HttpContext.Current`.

**Decision.** Use BM25 in memory. Add pgvector, hybrid search and reranking in phase 4, once an evaluation set can show whether they help.

**Consequences.** Retrieval needs no embedding model and tests are repeatable. Queries that use different words from the notes may miss.
