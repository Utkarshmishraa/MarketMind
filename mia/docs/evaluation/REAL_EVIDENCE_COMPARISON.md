# Real evidence development comparison

The recorded JSON compares local learned embeddings with a simplified hash/lexical baseline on 287 cached public-news documents and 20 provisional questions derived from titles. Dataset copies stay in ignored local storage. Model digest and per-question measurements are in `real-embedding-comparison.json`.

Recall@5: baseline 0.80, learned 1.00. MRR: baseline 0.7125, learned 0.839167. Baseline p50/p95: 16.335/31.786 ms. Learned p50/p95: 35.917/1855.093 ms, including cold-request cost. These are development measurements, not confidence estimates or a direct comparison with the entire production FTS pipeline.

The questions are not independent human labels. This sample has no unsupported questions and cannot evaluate abstention, false evidence acceptance, broader domain coverage or temporal generalization. Do not automatically promote the model. Next evaluation requires independently reviewed held-out questions, negative cases, source quality filtering and repeated warm/cold measurements.

Model installation and batch API follow the official [Ollama model documentation](https://ollama.com/library/nomic-embed-text) and [embedding API documentation](https://github.com/ollama/ollama/blob/main/docs/capabilities/embeddings.mdx). Learned vectors are used only by the offline comparator; production retrieval is unchanged.
