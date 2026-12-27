from __future__ import annotations
from dataclasses import dataclass
from cs329z_hw1.types import SearchResult, DocWindow
from ..pipelines.bm25 import BM25Index, build_index, search
from cs329z_hw1.tokens import count_tokens
import re


WINDOW_TOKENS = 600
SNIPPET_TOKENS = 150
MAX_DATE_LINE = 8
def _window_end(lines: list[str], start_line: int, max_tokens: int) -> int:
    end = start_line
    total = len(lines)
    while end < total and count_tokens("\n".join(lines[start_line-1:end+1])) <= max_tokens:
        end += 1
    return end

def _find_date(lines: list[str]) -> str:
    date_list = []
    for line in lines[:MAX_DATE_LINE]:
        if re.search(r"\d{4}-\d{2}-\d{2}$", line):
            date_list.append(line) 
    return ", ".join(date_list)

@dataclass
class Doc:
    title: str
    lines: list[str] # the result of 
    date: str

@dataclass
class Chunk:
    doc_id: str
    line: int
    text: str

@dataclass
class DocIndex:
    bm25: BM25Index
    chunks: list[Chunk]
    docs: dict[str, Doc] # doc_id -> Doc



def build_doc_index(docs: list[dict]) -> DocIndex:
    doc_map: dict[str, Doc] = {}
    chunks: list[Chunk] = []
    for d in docs:
        lines = d["text"].splitlines()
        doc_map[d["doc_id"]] = Doc(title=d["title"], lines=lines, date=_find_date(lines))
        for i, line in enumerate(lines, start=1):
            if not line.strip():
                continue
            chunks.append(Chunk(doc_id=d["doc_id"], line=i, text=line))
    bm25 = build_index([c.text for c in chunks])
    return DocIndex(bm25=bm25, chunks=chunks, docs=doc_map)


def search_docs(index: DocIndex, query: str, k: int = 5) -> list[SearchResult]:
    hits = search(index.bm25, query, k) # [(position in index.chunks, score), ...]
    results = []
    for pos, score in hits:
        chunk = index.chunks[pos]
        doc = index.docs[chunk.doc_id]
        end = _window_end(doc.lines, chunk.line, SNIPPET_TOKENS)
        snippet = "\n".join(doc.lines[chunk.line-1:end])
        results.append(SearchResult(doc_id=chunk.doc_id, title=doc.title, snippet=snippet, date=doc.date, line=chunk.line))
    return results

def read_doc(index: DocIndex, doc_id: str, start_line: int = 1) -> DocWindow:
    doc = index.docs.get(doc_id)
    if doc is None:
        raise LookupError(f"Unknown doc_id {doc_id!r}. Use search_docs to find valid doc ids.")
    total = len(doc.lines)
    if not (1 <= start_line <= total):
        raise ValueError(f"start_line must be between 1 and {total}, got {start_line}")

    end = _window_end(doc.lines, start_line, WINDOW_TOKENS)

    text = "\n".join(doc.lines[start_line-1:end])
    return DocWindow(doc_id=doc_id, start_line=start_line, end_line=end, total_lines=total, text=text)
    

