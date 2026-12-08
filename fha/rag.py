from __future__ import annotations

import csv
import io
import json
import math
import re
from collections import Counter
from functools import lru_cache
from urllib.parse import quote

import numpy as np

from . import config, privacy

STOP = set("""a an the and or of to in on for is are was were be been with by at from as that this it its
not no do does did can could will would should may might must which who whom what when where why how
our your their we you they i he she them his her us me my also than then there here into out up down
over under again more most other some such only own same so too very s t just don now any all each few
both between about after before during until while because if else once per via
yang dan di ke dari untuk dengan ini itu ada tidak boleh kenapa apa""".split())


MS_EN = {"kastam": "customs", "tahan": "held", "ditahan": "held", "nilai": "value", "harga": "price",
         "rendah": "low", "kontena": "container", "caj": "charge", "lewat": "late", "kapal": "vessel",
         "lesen": "licence", "kelulusan": "approval", "cukai": "duty", "bayaran": "payment", "dokumen": "document",
         "periksa": "examination", "pemeriksaan": "examination", "gudang": "warehouse", "penuh": "full",
         "lori": "haulier", "treler": "trailer", "kosong": "empty", "sesak": "congestion", "kod": "code",
         "barang": "goods", "pelanggan": "customer", "tunggu": "waiting", "mahal": "high", "tinggi": "high",
         "kenapa": "why", "belum": "not-yet", "lepas": "release", "dilepaskan": "release", "permit": "permit",
         "salah": "wrong", "pindaan": "amendment", "potongan": "waiver", "pengecualian": "waiver",
         "lulus": "approved", "diluluskan": "approved", "fizikal": "physical", "pilih": "selected",
         "hs": "classification", "tariff": "classification", "late": "delay", "delayed": "delay",
         "unpaid": "freight", "paid": "freight", "examines": "examination", "examined": "examination",
         "inspection": "examination", "valuation": "value", "rolled": "roll", "rolls": "roll"}


def _tok(s: str) -> list[str]:
    s = re.sub(r"\[[A-Z]+_[A-Z0-9]+\]", " ", s.lower())
    words = re.findall(r"[a-z0-9][a-z0-9/&-]*", s)
    return [MS_EN.get(w, w) for w in words if w not in STOP and len(w) > 1]


def _pdf_pages(path):
    import pdfplumber
    with pdfplumber.open(str(path)) as d:
        return [(i + 1, p.extract_text() or "") for i, p in enumerate(d.pages)]


def register() -> list[dict]:
    p = config.PROCEDURES_DIR / "PROCEDURE_REGISTER.csv"
    return list(csv.DictReader(io.StringIO(p.read_text(encoding="utf-8"))))


def _clean_page(t: str) -> str:
    lines = [l for l in t.splitlines()
             if not re.match(r"^(Selat Bestari Logistics \|.*|Fictional document for a training exercise.*|Page \d+ of \d+)$", l.strip())]
    return "\n".join(lines)


def procedure_chunks() -> list[dict]:
    out = []
    for r in register():
        if r["status"].strip().lower() != "current":
            continue
        path = config.PROCEDURES_DIR / r["file"]
        cur = None
        for page, text in _pdf_pages(path):
            for line in _clean_page(text).splitlines():
                m = re.match(r"^(\d+)\.\s+(\S.*)$", line.strip())
                if m and not re.match(r"^\d+\.\d", line.strip()):
                    if cur:
                        out.append(cur)
                    cur = {"kind": "procedure", "doc": r["doc_code"], "version": r["version"], "title": r["title"],
                           "file": r["file"], "folder": "procedures", "section": m.group(1),
                           "section_title": m.group(2).strip(), "page": page, "text": line.strip()}
                elif cur:
                    cur["text"] += "\n" + line.strip()
        if cur:
            out.append(cur)
    topics: dict[str, str] = {}
    for c in out:
        if c["section_title"].startswith("Actions"):
            topics[c["doc"]] = c["section_title"].replace("Actions:", "").strip()
    for c in out:
        c["topic"] = f"{c['title']} {topics.get(c['doc'], '')}".strip()
    return out


BAD_PRACTICE = re.compile(r"do not repeat|without approval|agreed to waive|promised?|guess", re.I)
INCOMPLETE = re.compile(r"not recorded|unknown|tbc|no record", re.I)


def case_chunks() -> list[dict]:
    idx = list(csv.DictReader(io.StringIO((config.CASES_DIR / "CASE_INDEX.csv").read_text(encoding="utf-8"))))
    out = []
    for r in idx:
        path = config.CASES_DIR / r["file"]
        sections: list[dict] = []
        for page, text in _pdf_pages(path):
            for line in _clean_page(text).splitlines():
                m = re.match(r"^([1-6])\.\s+(\S.*)$", line.strip())
                if m:
                    sections.append({"section": m.group(1), "title": m.group(2), "page": page, "text": ""})
                elif sections:
                    sections[-1]["text"] += (" " if sections[-1]["text"] else "") + line.strip()
        body = "\n".join(f"{s['section']}. {s['title']}: {s['text']}" for s in sections)
        out.append({"kind": "case", "doc": r["case_id"], "version": "", "title": f"Closed case {r['case_id']}",
                    "file": r["file"], "folder": "closed_cases", "section": "1-6", "section_title": "",
                    "page": sections[0]["page"] if sections else 1, "text": body,
                    "sections": [{k: s[k] for k in ("section", "title", "page")} for s in sections],
                    "direction": r["direction"], "carrier": r["carrier"], "closed": r["closed_date"],
                    "bad_practice": bool(BAD_PRACTICE.search(body)),
                    "incomplete": bool(INCOMPLETE.search(body))})
    return out


class _LSA:
    name = "lsa-tfidf"

    def fit(self, texts: list[str], k: int = 96):
        docs = [_tok(t) for t in texts]
        vocab = sorted({w for d in docs for w in d})
        self.vocab = {w: i for i, w in enumerate(vocab)}
        df = Counter(w for d in docs for w in set(d))
        self.idf = np.array([math.log((1 + len(docs)) / (1 + df[w])) + 1 for w in vocab])
        X = self._tfidf(docs)
        U, S, Vt = np.linalg.svd(X, full_matrices=False)
        k = min(k, len(S))
        self.Vt = Vt[:k]
        return self

    def _tfidf(self, docs):
        X = np.zeros((len(docs), len(self.vocab)))
        for i, d in enumerate(docs):
            for w, c in Counter(d).items():
                j = self.vocab.get(w)
                if j is not None:
                    X[i, j] = (1 + math.log(c)) * self.idf[j]
        n = np.linalg.norm(X, axis=1, keepdims=True)
        return X / np.where(n == 0, 1, n)

    def embed(self, texts):
        Z = self._tfidf([_tok(t) for t in texts]) @ self.Vt.T
        n = np.linalg.norm(Z, axis=1, keepdims=True)
        return Z / np.where(n == 0, 1, n)

    def state(self):
        return {"vocab": self.vocab, "idf": self.idf.tolist(), "Vt": self.Vt.tolist()}

    def load(self, st):
        self.vocab, self.idf, self.Vt = st["vocab"], np.array(st["idf"]), np.array(st["Vt"])
        return self


class _FastEmbed:
    def __init__(self):
        from fastembed import TextEmbedding
        self.m = TextEmbedding(config.EMBED_MODEL)
        self.name = f"fastembed:{config.EMBED_MODEL}"

    def embed(self, texts):
        Z = np.array(list(self.m.embed(list(texts))))
        return Z / np.linalg.norm(Z, axis=1, keepdims=True)


def _backend_name() -> str:
    if config.EMBED_BACKEND in ("lsa", "fastembed"):
        return config.EMBED_BACKEND
    try:
        import fastembed
        return "fastembed"
    except ImportError:
        return "lsa"


def build_index() -> dict:
    chunks = procedure_chunks() + case_chunks()
    for c in chunks:
        c["text"] = privacy.mask(c["text"])
        c["section_title"] = privacy.mask(c["section_title"])
    texts = [f"{c.get('topic', c['title'])} {c['section_title']}\n{c['text']}" for c in chunks]
    config.INDEX_DIR.mkdir(parents=True, exist_ok=True)
    be = _backend_name()
    if be == "fastembed":
        model = _FastEmbed()
        vecs = model.embed(texts)
        state = {"backend": model.name}
    else:
        model = _LSA().fit(texts)
        vecs = model.embed(texts)
        state = {"backend": model.name, **model.state()}
    np.save(config.INDEX_DIR / "vectors.npy", vecs.astype("float32"))
    (config.INDEX_DIR / "chunks.json").write_text(json.dumps(chunks, ensure_ascii=False), encoding="utf-8")
    (config.INDEX_DIR / "model.json").write_text(json.dumps(state), encoding="utf-8")
    superseded = [r for r in register() if r["status"].strip().lower() != "current"]
    (config.INDEX_DIR / "superseded.json").write_text(json.dumps(superseded), encoding="utf-8")
    _load.cache_clear()
    return {"chunks": len(chunks), "backend": state["backend"]}


@lru_cache
def _load():
    chunks = json.loads((config.INDEX_DIR / "chunks.json").read_text(encoding="utf-8"))
    vecs = np.load(config.INDEX_DIR / "vectors.npy")
    st = json.loads((config.INDEX_DIR / "model.json").read_text(encoding="utf-8"))
    model = _FastEmbed() if st["backend"].startswith("fastembed") else _LSA().load(st)
    docs = [_tok(f"{c.get('topic', c['title'])} {c['section_title']} {c['text']}") for c in chunks]
    df = Counter(w for d in docs for w in set(d))
    avg = sum(len(d) for d in docs) / max(1, len(docs))
    return chunks, vecs, model, docs, df, avg, st["backend"]


def backend() -> str:
    return _load()[6]


def link(c: dict, page: int | None = None) -> str:
    return f"{config.DOC_BASE_URL}/{c['folder']}/{quote(c['file'])}#page={page or c['page']}"


def keyword_search(q: str, k: int = 5, kind: str | None = None) -> list[dict]:
    chunks, _, _, docs, df, avg, _ = _load()
    qt = _tok(q)
    N = len(docs)
    scores = []
    for i, d in enumerate(docs):
        if kind and chunks[i]["kind"] != kind:
            continue
        tf = Counter(d)
        s = 0.0
        for w in qt:
            if w in tf:
                idf = math.log(1 + (N - df[w] + 0.5) / (df[w] + 0.5))
                s += idf * tf[w] * 2.2 / (tf[w] + 1.2 * (0.25 + 0.75 * len(d) / avg))
        scores.append((s, i))
    scores.sort(reverse=True)
    return [{**chunks[i], "score": round(s, 3), "method": "keyword"} for s, i in scores[:k] if s > 0]


def semantic_search(q: str, k: int = 5, kind: str | None = None) -> list[dict]:
    chunks, vecs, model, *_ = _load()
    qv = model.embed([privacy.mask(q)])[0]
    sims = vecs @ qv
    order = np.argsort(-sims)
    out = []
    for i in order:
        if kind and chunks[i]["kind"] != kind:
            continue
        out.append({**chunks[i], "score": round(float(sims[i]), 3), "method": "semantic"})
        if len(out) >= k:
            break
    return out


MIN_SEMANTIC = {"lsa-tfidf": 0.30}
MIN_SEMANTIC_DEFAULT = 0.45


def search(q: str, k: int = 4, kind: str | None = None) -> list[dict]:
    if kind is None:
        return _search(q, k, "procedure") + _search(q, 2, "case")
    return _search(q, k, kind)


def _search(q: str, k: int, kind: str) -> list[dict]:
    sem = semantic_search(q, 12, kind)
    kw = keyword_search(q, 12, kind)
    thr = MIN_SEMANTIC.get(backend(), MIN_SEMANTIC_DEFAULT)
    fused: dict[tuple, dict] = {}
    for rank, r in enumerate(sem):
        key = (r["doc"], r["section"])
        fused.setdefault(key, {**r, "rrf": 0.0, "sem": r["score"], "kw": 0.0})["rrf"] += 1 / (60 + rank)
    for rank, r in enumerate(kw):
        key = (r["doc"], r["section"])
        e = fused.setdefault(key, {**r, "rrf": 0.0, "sem": 0.0, "kw": r["score"]})
        e["rrf"] += 1 / (60 + rank)
        e["kw"] = r["score"]
    res = sorted(fused.values(), key=lambda r: -r["rrf"])
    res = [r for r in res if r["sem"] >= thr or r["kw"] >= 6.0]
    for r in res:
        r["method"] = "hybrid"
        r["link"] = link(r)
    return res[:k]


def superseded() -> list[dict]:
    p = config.INDEX_DIR / "superseded.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else []


def cite(c: dict) -> str:
    if c["kind"] == "procedure":
        return f"{c['doc']} v{c['version']}, s.{c['section']} {c['section_title']}, p.{c['page']}"
    return f"{c['doc']} (closed case), p.{c['page']}"


def procedures_for(sop: str) -> list[dict]:
    chunks = _load()[0]
    return [dict(c, link=link(c)) for c in chunks if c["kind"] == "procedure" and c["doc"] == sop]


if __name__ == "__main__":
    print(build_index())
