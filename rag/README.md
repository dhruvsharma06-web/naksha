# RAG corpus

Turns the rule sources in `SOURCES.md` into clause-labelled chunks for retrieval. Nothing here is committed except code and the manifest: the licences forbid committing the PDFs, so every build fetches them from their URLs.

| File | What it does |
|---|---|
| `sources.json` | Manifest: URL, SHA-256, pdftotext options, parser and page offset per source. DCPR also lists the titles of regulations 1–70 from its index. |
| `fetch.py` | Downloads a source into `cache/` (https or file URLs only) and refuses it unless the SHA-256 matches. Runs `pdftotext` to make the text. |
| `chunk.py` | Clause-aware chunker. DCPR: one regulation per chunk at most, labelled with every clause that starts in it (`37(14)(i)`) and any table (`Table 16`). Vastu guide: one section per chunk, labelled by paragraph (`Kitchen, para. 2`). |
| `build.py` | Fetch, extract and chunk every source into `cache/chunks.jsonl`. |
| `tests/` | Chunker tests on synthetic text; fetch tests with file URLs and no network. |

```bash
uv run python -m rag.build                  # needs network and pdftotext (apt install poppler-utils)
uv run python -m rag.build --source dcpr_2034 --max-chars 1500
uv run pytest rag
```

A chunk is one JSON line:
`{id, source, source_title, unit, title, clause, clauses, page, page_end, pdf_page, text}`.
The text starts with a header line (`DCPR 2034 (Greater Mumbai) | Regulation 37 (...) | 37(14)(i); ... | page 229`), then the source text. `page`..`page_end` are the pages citations use: printed pages for DCPR (PDF page − 43), PDF pages for the guide. A chunk can start on the page before the text you want, so cite the page that holds the quote.

## How the chunker reads each source

- **DCPR** (`pdftotext -layout`): running headers and footers are dropped; the footer gives the printed page. A line is a regulation heading only when its number is just ahead of the current one and its first words match the index title, so numbered table rows are not taken as headings. Sub-clause markers such as `(2)`, `(iv)`, `(c)` are taken only when they continue an open level or open a new one at 1; cross-references and table column numbers stay text.
- **Vastu guide** (`text_from: blocks`): paragraphs are the PDF's layout blocks (from `pdftotext -bbox-layout`), so the numbering matches the citations in `agents/compliance/rules/`.

Known limit: a clause written inline after another, such as `(ii) Height-(i) The minimum ...`, keeps the outer label, so DCPR Table 15 is labelled `37(2)(iii)` and `Table 15` rather than `37(2)(ii)`. Search by the table label.

## Bedrock Knowledge Base (`kb.py`)

```bash
uv run python -m rag.kb export --out rag/cache/kb   # one .txt + .txt.metadata.json per chunk
RAG_KB_ID=<kb id> uv run python -m evals.rag.run_eval --retriever kb   # score the real KB
```

Each file holds one chunk; its metadata keeps `chunk_id`, `source`, `clause`, `clauses` and `page`, so
results map back to citations. Set the KB's chunking strategy to **none** (the files are already
chunks). `make_kb_retriever` calls `bedrock-agent-runtime` `retrieve`; the compliance agent uses it
for its `lookup_clause` tool when `RAG_KB_ID` is set. Tests use a fake client.

## Not done here

Creating the S3 bucket and the Knowledge Base, and syncing it, is joint work (needs the AWS account). The Vastu guide must not go to a shared bucket (see `SOURCES.md`); a Knowledge Base has to fetch it from its URL or use a source with a clear licence.
