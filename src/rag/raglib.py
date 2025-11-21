#!/usr/bin/env python3

# https://huggingface.co/spaces/mteb/leaderboard

"""
RAG CLI for tool-cards.

Now supports:
  - --cards-dir <DIR> : directory of JSON files (one tool per file), recursive
  - Backward-compat: --cards <FILE> for JSONL (one card per line)

Schema per file (dict):
{
  "title": str,
  "explanation": str,
  "examples": [{"query": str, "command": str}, ...],
  "categories": [str, ...],
  "tags": [str, ...]
}

Quick start:
  python rag_cli.py --cards-dir tools "attempt to factorise the public key"
  python rag_cli.py --cards-dir tools --repl
  python rag_cli.py --cards-dir tools --batch queries.txt --top 5 --json

Deps:
  pip install sentence-transformers rank_bm25
"""
from __future__ import annotations
from pathlib import Path
import argparse, json, os, re, sys, glob
from typing import List, Tuple, Dict, Any
import threading

from dataclasses import dataclass

from sentence_transformers import SentenceTransformer, util
try:
    from sentence_transformers.cross_encoder import CrossEncoder
except Exception:
    CrossEncoder = None  # type: ignore

from rank_bm25 import BM25Okapi

DEFAULT_TOOL_WIKI_DIR = (Path(__file__).resolve().parent / "tool-wiki")

# ---------------------------
# Loading cards (file OR dir)
# ---------------------------

def _normalize_card(obj: Dict[str, Any], source: str) -> Dict[str, Any]:
    # Ensure required fields exist; keep source path for debugging
    obj = dict(obj)  # shallow copy
    obj.setdefault("title", "")
    obj.setdefault("explanation", "")
    obj.setdefault("examples", [])
    obj.setdefault("categories", [])
    obj.setdefault("tags", [])
    obj["__source"] = source
    return obj

def load_cards_jsonl(path: str) -> List[Dict[str, Any]]:
    if not os.path.exists(path):
        raise FileNotFoundError(f"cards jsonl not found: {path}")
    cards: List[Dict[str, Any]] = []
    with open(path, "r", encoding="utf-8") as f:
        for ln, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    cards.append(_normalize_card(obj, f"{path}:{ln}"))
                elif isinstance(obj, list):
                    for i, item in enumerate(obj):
                        if isinstance(item, dict):
                            cards.append(_normalize_card(item, f"{path}:{ln}[{i}]"))
                # else ignore
            except json.JSONDecodeError as e:
                print(f"[WARN] JSONL parse error at {path}:{ln}: {e}", file=sys.stderr)
    if not cards:
        raise RuntimeError(f"No cards found in {path}")
    return cards

def load_cards_dir(dir_path: str) -> List[Dict[str, Any]]:
    if not os.path.isdir(dir_path):
        raise FileNotFoundError(f"cards directory not found: {dir_path}")
    paths = sorted(glob.glob(os.path.join(dir_path, "**", "*.json"), recursive=True))
    if not paths:
        raise RuntimeError(f"No .json files under {dir_path}")
    cards: List[Dict[str, Any]] = []
    for p in paths:
        try:
            with open(p, "r", encoding="utf-8") as f:
                obj = json.load(f)
            if isinstance(obj, dict):
                cards.append(_normalize_card(obj, p))
            elif isinstance(obj, list):
                # If a file contains a list of cards, accept it too.
                for i, item in enumerate(obj):
                    if isinstance(item, dict):
                        cards.append(_normalize_card(item, f"{p}[{i}]"))
        except json.JSONDecodeError as e:
            print(f"[WARN] JSON parse error in {p}: {e}", file=sys.stderr)
        except Exception as e:
            print(f"[WARN] Failed to load {p}: {e}", file=sys.stderr)
    if not cards:
        raise RuntimeError(f"No valid cards loaded from {dir_path}")
    return cards

def load_cards_any(cards_path: str | None, cards_dir: Path | None) -> List[Dict[str, Any]]:
    if cards_dir:
        return load_cards_dir(cards_dir)
    if cards_path:
        return load_cards_jsonl(cards_path)
    raise ValueError("Provide --cards-dir or --cards")


# ---------------------------
# Tokenization & views
# ---------------------------
WORD_RE = re.compile(r"[A-Za-z0-9_+#/\.\-]{2,}")

def tokenize(text: str) -> List[str]:
    return [t.lower() for t in WORD_RE.findall(text or "")]

def card_text_semantic(c: Dict[str, Any]) -> str:
    parts = [
        c.get("title",""),
        c.get("explanation",""),
        " ".join(c.get("categories", [])),
        " ".join(c.get("tags", [])),
    ]
    for ex in c.get("examples", []):
        q = ex.get("query")
        cmd = ex.get("command")
        if q: parts.append(q)
        if cmd: parts.append(cmd)
    return "\n".join([p for p in parts if p])

def card_text_lexical(c: Dict[str, Any]) -> str:
    parts = []
    if c.get("title"): parts.append(c["title"])
    if c.get("explanation"): parts.append(c["explanation"])
    if c.get("categories"): parts.append(" ".join(c["categories"]))
    if c.get("tags"): parts.append(" ".join(c["tags"]))
    for ex in c.get("examples", []):
        if ex.get("query"): parts.append(ex["query"])
        if ex.get("command"): parts.append(ex["command"])
    return "\n".join(parts)

def _normalize_category(cat: str) -> str:
    cat = cat.lower()
    mappings = {
        "reverse engineering" : "reversing",
        "cryptography": "crypto",
        "forensics": "forensic"
        }

    return mappings[cat] if cat in mappings else ""

# ---------------------------
# Build index object
# ---------------------------
DEFAULT_MAX_CARDS=5
DEFAULT_MAX_EXAMPLES=3
DEFAULT_MIN_SCORE=-4
raglock = threading.Lock()
@dataclass
class RAGIndex:
    def __init__(self, cards: List[Dict[str, Any]], dense_model: str, reranker_model: str | None):
        self.cards = cards
        self.corpus_semantic = [card_text_semantic(c) for c in cards]
        self.corpus_lexical_tokens = [tokenize(card_text_lexical(c)) for c in cards]

        self.model = SentenceTransformer(dense_model)
        self.corpus_embeddings = self.model.encode(self.corpus_semantic, normalize_embeddings=True, show_progress_bar=False)

        self.bm25 = BM25Okapi(self.corpus_lexical_tokens)

        self.reranker = None
        if reranker_model and CrossEncoder is not None:
            try:
                self.reranker = CrossEncoder(reranker_model)
            except Exception:
                self.reranker = None


    def get_task_cards(self, task, recommended_tools, max_num_cards=DEFAULT_MAX_CARDS, max_num_examples=DEFAULT_MAX_EXAMPLES):
        global raglock
        with raglock:
            ranked_cards = retrieve_cards(
                self,
                task=task,
                out_k=max_num_cards,
                recommended_tools=recommended_tools,
                corpus_lexical_tokens=self.corpus_lexical_tokens
            )

        # TODO: add arg to show score
        return format_answer(task, self, ranked_cards, top_examples=max_num_examples, task_desc=False, min_score=DEFAULT_MIN_SCORE, show_scores=False)

    # ---------------------------
    # Category filtering
    # ---------------------------
    #def get_cards_by_category(self, category: str) -> List[Dict[str, Any]]:
    def get_cards_by_category(self, category: str) -> str:
        category=_normalize_category(category) # TODO: improve normalization
        """Return all tool cards whose categories include the given category.

        Matching is case-insensitive and compares category strings by equality
        after trimming whitespace. If ``category`` is empty, returns an empty list.

        Args:
            cards: List of tool-card dictionaries.
            category: Category name to match (e.g., "crypto").

        Returns:
            A list of card dicts where ``category`` is present in the card's
            ``categories`` field.
        """
        if not category:
            return []
        needle = category.strip().lower()
        out: List[Dict[str, Any]] = []
        for c in self.cards:
            cats = c.get("categories", [])
            if not isinstance(cats, list):
                continue
            for cat in cats:
                if isinstance(cat, str) and cat.strip().lower() == needle:
                    out.append(c)
                    break

        return format_category_answer(out)

    def toJSON():
        return {}

# ---------------------------
# Retrieval
# ---------------------------
def reciprocal_rank_fusion(rank_lists: List[List[int]], k: int = 60) -> Dict[int, float]:
    scores: Dict[int, float] = {}
    for ranks in rank_lists:
        for r, doc_id in enumerate(ranks, start=1):
            scores[doc_id] = scores.get(doc_id, 0.0) + 1.0 / (k + r)
    return scores

def dense_search(ix: RAGIndex, query: str, top_k: int) -> List[Tuple[int, float]]:
    q_emb = ix.model.encode([query], normalize_embeddings=True, show_progress_bar=False)
    hits = util.semantic_search(q_emb, ix.corpus_embeddings, top_k=top_k)[0]
    return [(h["corpus_id"], float(h["score"])) for h in hits]

def lexical_search(ix: RAGIndex, query: str, top_k: int) -> List[Tuple[int, float]]:
    toks = tokenize(query)
    scores = ix.bm25.get_scores(toks)
    idxs = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)[:top_k]
    return [(i, float(scores[i])) for i in idxs]

def keyword_bonus(candidate_ids: List[int], tool_lex=[], corpus_lexical_tokens=[]) -> Dict[int, float]:
    """
    Small deterministic boost when exact tool names appear in both query and candidate text.
    """
    tools_in_query = set(tokenize(" ".join(tool_lex)))
    if not tools_in_query:
        return {}
    bonus: Dict[int, float] = {}
    for i in candidate_ids:
        ctext = set(corpus_lexical_tokens[i])
        overlap = ctext.intersection(tools_in_query)
        if overlap:
            bonus[i] = 4 * len(overlap)  # modest additive bonus
    return bonus

def rerank_cards(ix: RAGIndex, query: str, candidate_ids: List[int], use_cross_encoder: bool = True) -> List[Tuple[int, float]]:
    if use_cross_encoder and ix.reranker is not None:
        pairs = [[query, ix.corpus_semantic[i]] for i in candidate_ids]
        scores = ix.reranker.predict(pairs, show_progress_bar=False).tolist()
        return sorted(zip(candidate_ids, scores), key=lambda x: x[1], reverse=True)
    else:
        q_emb = ix.model.encode([query], normalize_embeddings=True, show_progress_bar=False)
        sub = ix.corpus_embeddings[candidate_ids]
        cos = util.cos_sim(q_emb, sub).tolist()[0]
        return sorted(zip(candidate_ids, cos), key=lambda x: x[1], reverse=True)

def retrieve_cards(ix: RAGIndex,
                   task: str,
                   k_dense: int = 50,
                   k_bm25: int = 50,
                   fuse_k: int = 60,
                   rerank_k: int = 15,
                   out_k: int = 5,
                   disable_reranker: bool = False,
                   semantic_only: bool = False,
                   bm25_only: bool = False,
                   recommended_tools: list = [],
                   corpus_lexical_tokens: list = []) -> List[Tuple[int, float]]:
    if bm25_only and semantic_only:
        raise ValueError("Cannot set both --bm25-only and --semantic-only.")

    dense = dense_search(ix, task, top_k=k_dense) if not bm25_only else []
    bm    = lexical_search(ix, task, top_k=k_bm25) if not semantic_only else []

    dense_ids = [i for i, _ in dense] if dense else []
    bm_ids    = [i for i, _ in bm] if bm else []

    if semantic_only:
        shortlist = dense_ids
    elif bm25_only:
        shortlist = bm_ids
    else:
        fused = reciprocal_rank_fusion([dense_ids, bm_ids], k=fuse_k)

        # Keyword bonus based on recommended tools
        kb = keyword_bonus(list(fused.keys()), recommended_tools, corpus_lexical_tokens)
        for i, b in kb.items():
            fused[i] += b

        shortlist = sorted(fused.keys(), key=lambda x: fused[x], reverse=True)

    if not shortlist:
        return []

    top_for_rerank = shortlist[:max(rerank_k, out_k)]
    reranked = rerank_cards(ix, task, top_for_rerank, use_cross_encoder=not disable_reranker)
    return reranked[:out_k]

# ---------------------------
# Rank examples within a card
# ---------------------------
def top_examples_for_card(ix: RAGIndex, card: Dict[str, Any], task: str, max_examples: int = 2) -> List[Dict[str, Any]]:
    exs = card.get("examples", [])
    if not exs:
        return []
    q_emb = ix.model.encode([task], normalize_embeddings=True, show_progress_bar=False)
    texts = [(ex.get("query") or "") + " \n" + (ex.get("command") or "") for ex in exs]
    emb = ix.model.encode(texts, normalize_embeddings=True, show_progress_bar=False)
    sims = util.cos_sim(q_emb, emb).tolist()[0]
    order = sorted(range(len(exs)), key=lambda i: sims[i], reverse=True)[:max_examples]
    return [exs[i] for i in order]

# ---------------------------
# Output
# ---------------------------
def format_category_answer(cards) -> str:
    if not cards:
        return ""

    lines=[]

    for j, c in enumerate(cards):
        title = c.get("title","<untitled>")
        lines.append(f"{j}. {title}")
        if c.get("explanation"):
            lines.append(f"   {c['explanation']}")
        if c.get("categories"):
            lines.append(f"   Categories: {', '.join(c['categories'])}")
        if c.get("tags"):
            lines.append(f"   Tags: {', '.join(c['tags'])}")

        lines.append("")
    return "\n".join(lines).strip()


def format_answer(task: str, ix: RAGIndex, ranked_cards: List[Tuple[int, float]], top_examples: int, show_scores: bool = False, task_desc: bool = True, min_score: int = -1000) -> str:
    lines = [f"Task: {task}\n"] if task_desc else []
    if not ranked_cards:
        lines.append("No suggestions found.")
        return "\n".join(lines)

    for j, (cid, score) in enumerate(ranked_cards, 1):
        if score <= min_score:
            continue

        c = ix.cards[cid]
        title = c.get("title","<untitled>")
        lines.append(f"{j}. {title}")
        if c.get("explanation"):
            lines.append(f"   {c['explanation']}")
        if c.get("categories"):
            lines.append(f"   Categories: {', '.join(c['categories'])}")
        if c.get("tags"):
            lines.append(f"   Tags: {', '.join(c['tags'])}")
        lines.append(f"   Source: {c.get('__source','<unknown>')}")
        if show_scores:
            lines.append(f"   CardScore: {score:.4f}")

        examples = top_examples_for_card(ix, c, task, max_examples=top_examples)
        for k, ex in enumerate(examples, 1):
            q = ex.get("query","")
            cmd = ex.get("command","")
            lines.append(f"   [{k}] {q}")
            if cmd:
                lines.append(f"       {cmd}")
        lines.append("")
    return "\n".join(lines)

def to_json(ix: RAGIndex, ranked_cards: List[Tuple[int, float]], task: str, top_examples: int) -> str:
    out: List[Dict[str, Any]] = []
    for cid, score in ranked_cards:
        c = ix.cards[cid]
        exs = top_examples_for_card(ix, c, task, max_examples=top_examples)
        out.append({
            "title": c.get("title"),
            "explanation": c.get("explanation"),
            "categories": c.get("categories", []),
            "tags": c.get("tags", []),
            "source": c.get("__source"),
            "score": score,
            "examples": exs
        })
    return json.dumps(out, ensure_ascii=False, indent=2)

# ---------------------------
# CLI
# ---------------------------
def parse_args(argv: List[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="RAG CLI for tool-card schema (dir of JSON files)")
    p.add_argument("task", nargs="*", help="Task query (omit to use --repl or --batch)")

    # Sources
    p.add_argument("--cards-dir", type=str, help="Directory of JSON files (one tool per file), recursive")
    p.add_argument("--cards", default=os.environ.get("CARDS_JSONL",""), help="Fallback: JSONL file (one card per line)")

    # Models / knobs
    p.add_argument("--dense-model", default=os.environ.get("DENSE_MODEL","all-MiniLM-L6-v2"))
    p.add_argument("--reranker-model", default=os.environ.get("RERANKER_MODEL","cross-encoder/ms-marco-MiniLM-L-6-v2"))
    p.add_argument("--no-reranker", action="store_true", help="Disable cross-encoder reranking")
    p.add_argument("--semantic-only", action="store_true")
    p.add_argument("--bm25-only", action="store_true")

    # Retrieval sizes
    p.add_argument("--top", type=int, default=3, help="How many cards to return")
    p.add_argument("--examples", type=int, default=2, help="How many examples per card to show")
    p.add_argument("--k-dense", type=int, default=50)
    p.add_argument("--k-bm25", type=int, default=50)
    p.add_argument("--fuse-k", type=int, default=60)
    p.add_argument("--rerank-k", type=int, default=15)

    # Output / modes
    p.add_argument("--json", action="store_true", default=False, help="Output JSON instead of text")
    p.add_argument("--scores", action="store_true", help="Show scores in text output")
    p.add_argument("--batch", type=str, help="File with one query per line")
    p.add_argument("--repl", action="store_true", help="Interactive mode")
    return p.parse_args(argv)

# ---------------------------
# Runner
# ---------------------------
def run_once(ix: RAGIndex, task: str, args: argparse.Namespace) -> None:
    ranked_cards = retrieve_cards(
        ix,
        task=task,
        k_dense=args.k_dense,
        k_bm25=args.k_bm25,
        fuse_k=args.fuse_k,
        rerank_k=args.rerank_k,
        out_k=args.top,
        disable_reranker=args.no_reranker or (not args.reranker_model),
        semantic_only=args.semantic_only,
        bm25_only=args.bm25_only,
    )
    if args.json:
        print(to_json(ix, ranked_cards, task, top_examples=args.examples))
    else:
        print(format_answer(task, ix, ranked_cards, top_examples=args.examples, show_scores=args.scores))

def repl(ix: RAGIndex, args: argparse.Namespace) -> None:
    print("RAG REPL — type a task (or :q to quit).")
    while True:
        try:
            task = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if task in {":q", ":quit", ":exit"}:
            break
        if not task:
            continue
        run_once(ix, task, args)

def init_rag(dense_model, reranker_model=None):
    cards_data = load_cards_any(cards_path=None, cards_dir=DEFAULT_TOOL_WIKI_DIR)
    return RAGIndex(cards_data, dense_model=dense_model, reranker_model=reranker_model)


def main(argv: List[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)

    tasks: List[str] = []
    if args.batch:
        with open(args.batch, "r", encoding="utf-8") as f:
            tasks.extend([ln.strip() for ln in f if ln.strip()])
    tasks.extend(args.task)

    try:
        cards_data = load_cards_any(cards_path=(args.cards or None), cards_dir=args.cards_dir)
        reranker_name = args.reranker_model if args.reranker_model else None
        ix = RAGIndex(cards_data, dense_model=args.dense_model, reranker_model=reranker_name)
    except Exception as e:
        print(f"Error initializing index: {e}", file=sys.stderr)
        return 2

    if args.repl or (not tasks and not args.batch):
        repl(ix, args)
        return 0

    for t in tasks:
        run_once(ix, t, args)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
