# Hybrid retrieval

Vector search compares embedding similarity and is useful when a query uses different words from the source. BM25 is lexical ranking based on query terms and is strong for exact identifiers, API names, and error strings. Reciprocal Rank Fusion (RRF) combines ranked lists by adding 1/(constant + rank) for each result. A common constant is 60. Hybrid retrieval benefits from both semantic similarity and exact keyword matches.
