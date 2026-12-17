"""⑥ RAG：官方指引檢索（最小版）。

文件來源是 knowledge/aqi_rules.yaml 內經核對的官方原文（等級健康影響、各族群活動建議），
每段帶 id 與 source，供 Evidence 引用。檢索結果只顯示在依據區，不交給 LLM 當新事實，
因此不會增加 LLM 產生數值的風險。

兩種檢索：Chroma 向量檢索（OpenAI embedding，需要 OPENAI_API_KEY）；失敗或無金鑰時退回字元 bigram 重疊的詞面檢索。

    python -m airwise.rag "氣喘孩子 對敏感族群不健康 可以跑步嗎"
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass

import yaml

from airwise.rules.engine import RULES_PATH

GROUP_ZH = {"general": "一般民眾", "sensitive": "敏感族群", "student": "學生", "*": "所有人"}
EMBED_MODEL = "text-embedding-3-small"


@dataclass
class Passage:
    id: str
    text: str
    source: str
    score: float = 0.0


def load_passages(path=RULES_PATH) -> list[Passage]:
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    src = data.get("source", "")
    out = []
    for lv in data["levels"]:
        out.append(Passage(f"level-{lv['id']}", f"AQI {lv['min']}–{lv['max']}「{lv['name']}」健康影響：{lv['health_impact']}", src))
    names = {lv["id"]: lv["name"] for lv in data["levels"]}
    for r in data["rules"]:
        out.append(Passage(r["id"], f"「{names[r['level']]}」{GROUP_ZH.get(r['group'], r['group'])}活動建議：{r['advice']}",
                           r.get("source", src)))
    return out


def _grams(s: str) -> set[str]:
    s = "".join(ch for ch in s if not ch.isspace())
    return {s[i:i + 2] for i in range(len(s) - 1)}


def lexical_retrieve(query: str, passages: list[Passage], k: int = 3) -> list[Passage]:
    q = _grams(query)
    scored = [Passage(p.id, p.text, p.source, len(q & _grams(p.text)) / (len(q) or 1)) for p in passages]
    return sorted(scored, key=lambda p: -p.score)[:k]


class Retriever:
    def __init__(self, persist_dir: str | None = None, use_chroma: bool = True):
        self.passages = load_passages()
        self.by_id = {p.id: p for p in self.passages}
        self.col = None
        self.backend = "lexical"
        if use_chroma and os.getenv("OPENAI_API_KEY"):
            try:
                self._init_chroma(persist_dir)
                self.backend = "chroma"
            except Exception:
                self.col = None

    def _init_chroma(self, persist_dir):
        import chromadb
        from chromadb.utils.embedding_functions import OpenAIEmbeddingFunction
        from pathlib import Path
        persist_dir = persist_dir or str(Path(RULES_PATH).parents[1] / "data" / "rag")
        ef = OpenAIEmbeddingFunction(api_key=os.environ["OPENAI_API_KEY"], model_name=EMBED_MODEL)
        client = chromadb.PersistentClient(path=persist_dir)
        self.col = client.get_or_create_collection("airwise_guidance", embedding_function=ef)
        if self.col.count() != len(self.passages):  # 規則庫有變動就重建
            client.delete_collection("airwise_guidance")
            self.col = client.create_collection("airwise_guidance", embedding_function=ef)
            self.col.add(ids=[p.id for p in self.passages], documents=[p.text for p in self.passages])

    def retrieve(self, query: str, k: int = 3) -> list[Passage]:
        if self.col is not None:
            try:
                r = self.col.query(query_texts=[query], n_results=k)
                return [Passage(i, self.by_id[i].text, self.by_id[i].source, 1 - d)
                        for i, d in zip(r["ids"][0], r["distances"][0])]
            except Exception:
                pass
        return lexical_retrieve(query, self.passages, k)


def main() -> None:
    from dotenv import load_dotenv
    load_dotenv()
    rt = Retriever()
    print(f"[backend] {rt.backend}")
    for p in rt.retrieve(" ".join(sys.argv[1:]) or "氣喘孩子可以跑步嗎"):
        print(f"{p.score:.2f} {p.id} {p.text}")


if __name__ == "__main__":
    main()
