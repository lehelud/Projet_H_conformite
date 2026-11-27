"""Construit data/enrichi/corpus_reglementaire.jsonl à partir de :
  - data/public/reglementaire/*.jsonl  (textes OFFICIELS, produits par fetch_public_data.py)
  - data/public/reglementaire/fiches_reperes.yaml (paraphrases, officiel=false)
Règle : si un article officiel existe, la fiche repère du même (code, num) est écartée.
"""
from __future__ import annotations

import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
REG = ROOT / "data" / "public" / "reglementaire"
OUT = ROOT / "data" / "enrichi" / "corpus_reglementaire.jsonl"


def main() -> None:
    docs, seen = [], set()
    for p in sorted(REG.glob("*.jsonl")):
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                d = json.loads(line)
                d["num"] = d["num"].strip()
                docs.append(d)
                seen.add((d["code"], d["num"]))
    n_fiches = 0
    for f in yaml.safe_load((REG / "fiches_reperes.yaml").read_text(encoding="utf-8")):
        key = (f["code"], str(f["num"]))
        if key in seen:
            continue
        docs.append({"code": f["code"], "num": str(f["num"]), "titre": f.get("titre"), "texte": f["texte"],
                     "url": None, "en_vigueur_depuis": None, "source": "fiche repère (paraphrase)",
                     "officiel": False, "a_verifier": bool(f.get("a_verifier"))})
        n_fiches += 1
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(json.dumps(d, ensure_ascii=False) for d in docs) + "\n", encoding="utf-8")
    print(f"{OUT.relative_to(ROOT)} : {len(docs)} articles ({len(docs) - n_fiches} officiels, {n_fiches} fiches repères)")


if __name__ == "__main__":
    main()
