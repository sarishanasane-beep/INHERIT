# ADR-002: Keyword and Full-Text Search Before Vector Embeddings

- **Date:** 2026-12-09
- **Status:** Accepted
- **Context:** Semantic embeddings add external model dependencies, vector index maintenance, and potential vendor lock-in before retrieval quality is benchmarked.
- **Selected Decision:** Begin MVP retrieval using PostgreSQL full-text search / structured keyword & metadata filtering behind a dedicated retrieval service, keeping `EmbeddingProvider` separate from `AIProvider`.
- **Consequences:** Zero premature vector dependency; `pgvector` can be evaluated and added in Phase 9+ once keyword benchmarks demonstrate a gap.
