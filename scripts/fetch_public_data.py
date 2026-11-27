"""Télécharge les VRAIES données publiques et les normalise pour le kit.

À lancer sur un poste ayant accès à Internet (le sandbox du hackathon peut avoir un proxy / une allowlist).
Chaque étape est indépendante : une source en échec n'empêche pas les autres.

    python scripts/fetch_public_data.py                 # tout
    python scripts/fetch_public_data.py finess rgpd     # seulement certaines sources

Sources (toutes en licence ouverte) :
  finess     data.gouv.fr — FINESS, extraction des établissements (stock national, ~100 000 lignes)
  mutualite  base LEGI via Hugging Face louisbrulenaudet/code-mutualite (Apache-2.0, texte DILA)
  cmf        base LEGI via Hugging Face louisbrulenaudet/code-monetaire-financier (filtré LCB-FT / gels)
  css        base LEGI via npm @socialgouv/legi-data (Code de la sécurité sociale, extraits ciblés)
  rgpd       EUR-Lex — Règlement (UE) 2016/679, version française
  gels       DG Trésor — registre national des gels d'avoirs (instantané JSON)
"""
from __future__ import annotations

import csv
import io
import json
import re
import sys
import tarfile
from datetime import UTC, datetime
from html import unescape
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
PUB = ROOT / "data" / "public"
REG = PUB / "reglementaire"
CLIENT = httpx.Client(timeout=120, follow_redirects=True, headers={"User-Agent": "hackathon-conformite-kit/0.1"})

FINESS_URL = "https://www.data.gouv.fr/fr/datasets/r/2ce43ade-8d2c-4d1d-81da-ca06c82abc68"  # etalab-cs1100502-stock
HF = "https://huggingface.co/datasets/louisbrulenaudet/{name}/resolve/main/data/train-00000-of-00001.parquet"
NPM_LEGI = "https://registry.npmjs.org/@socialgouv/legi-data"
RGPD_URL = "https://eur-lex.europa.eu/legal-content/FR/TXT/HTML/?uri=CELEX:32016R0679"
GELS_URL = "https://gels-avoirs.dgtresor.gouv.fr/ApiPublic/api/v1/publication/derniere-publication-fichier-json"

CMF_PREFIXES = ("L561-", "R561-", "D561-", "L562-", "R562-")
CSS_PREFIXES = ("L871-", "R871-", "L911-", "L912-", "L861-", "L114-12", "L114-17", "L161-36")


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    print(f"  -> {path.relative_to(ROOT)} ({len(rows)} lignes)")


def legi_url(article_id: str) -> str:
    return f"https://www.legifrance.gouv.fr/codes/article_lc/{article_id}"


# ----------------------------------------------------------------------------- FINESS
def fetch_finess() -> None:
    print("FINESS…")
    raw = CLIENT.get(FINESS_URL).content
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    out = PUB / "finess" / "finess_national.csv"
    n = 0
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["nofinesset", "nofinessej", "raison_sociale", "categorie_code", "categorie_libelle", "siret",
                    "adresse", "code_postal_ville", "departement", "date_ouverture", "date_maj_structure"])
        for r in csv.reader(io.StringIO(text), delimiter=";"):
            if not r or r[0] != "structureet":
                continue
            adresse = " ".join(x for x in (r[7], r[8], r[9], r[10]) if x).strip()
            w.writerow([r[1], r[2], r[3], r[18], r[19], r[22], adresse, r[15], r[13], r[28], r[30]])
            n += 1
    (PUB / "finess" / "finess_national.source.json").write_text(json.dumps({"url": FINESS_URL, "telecharge_le": now(), "n": n}, indent=2))
    print(f"  -> {out.relative_to(ROOT)} ({n} établissements)")


# ----------------------------------------------------------------------------- Codes via Hugging Face (base LEGI)
def _hf_code(name: str, code_label: str, prefixes: tuple[str, ...] | None) -> list[dict]:
    import polars as pl

    df = pl.read_parquet(io.BytesIO(CLIENT.get(HF.format(name=name)).content))
    df = df.filter(pl.col("etat") == "VIGUEUR")
    rows = []
    for r in df.iter_rows(named=True):
        num = (r.get("num") or "").strip()
        if not num or (prefixes and not num.startswith(prefixes)):
            continue
        rows.append({"code": code_label, "num": num, "titre": r.get("ref"), "texte": (r.get("texte") or "").strip(),
                     "en_vigueur_depuis": str(r.get("dateDebut"))[:10], "url": legi_url(r["id"]) if r.get("id") else None,
                     "source": f"LEGI/DILA via huggingface.co/datasets/louisbrulenaudet/{name}", "officiel": True,
                     "telecharge_le": now()})
    return rows


def fetch_mutualite() -> None:
    print("Code de la mutualité…")
    write_jsonl(REG / "code_mutualite.jsonl", _hf_code("code-mutualite", "Code de la mutualité", None))


def fetch_cmf() -> None:
    print("Code monétaire et financier (LCB-FT, gels)…")
    write_jsonl(REG / "code_monetaire_financier_lcbft.jsonl", _hf_code("code-monetaire-financier", "Code monétaire et financier", CMF_PREFIXES))


# ----------------------------------------------------------------------------- CSS via npm legi-data
def fetch_css(tgz_path: str | None = None) -> None:
    print("Code de la sécurité sociale…")
    if tgz_path:
        blob = Path(tgz_path).read_bytes()
        version = Path(tgz_path).name
    else:
        meta = CLIENT.get(NPM_LEGI).json()
        version = meta["dist-tags"]["latest"]
        blob = CLIENT.get(meta["versions"][version]["dist"]["tarball"]).content
    with tarfile.open(fileobj=io.BytesIO(blob)) as tar:
        data = json.load(tar.extractfile("package/data/LEGITEXT000006073189.json"))
    rows: list[dict] = []

    def walk(n, path):
        if n.get("type") == "article":
            a = n["data"]
            if a.get("etat") == "VIGUEUR" and (a.get("num") or "").startswith(CSS_PREFIXES):
                rows.append({"code": "Code de la sécurité sociale", "num": a["num"].strip(), "titre": " > ".join(path[-2:]),
                             "texte": a["texte"].strip(),
                             "en_vigueur_depuis": datetime.fromtimestamp(a["dateDebut"] / 1000, UTC).date().isoformat(),
                             "url": legi_url(a["id"]), "source": f"LEGI/DILA via npm @socialgouv/legi-data {version}",
                             "officiel": True, "telecharge_le": now()})
            return
        t = n["data"].get("title")
        for c in n.get("children", []):
            walk(c, path + ([t] if t else []))

    walk(data, [])
    write_jsonl(REG / "code_securite_sociale.jsonl", rows)


# ----------------------------------------------------------------------------- RGPD (EUR-Lex)
def _strip(html: str) -> str:
    html = re.sub(r"<(br|/p|/div|/tr)[^>]*>", "\n", html)
    txt = unescape(re.sub(r"<[^>]+>", " ", html))
    return re.sub(r"[ \t\xa0]+", " ", re.sub(r"\n\s*\n+", "\n", txt)).strip()


def fetch_rgpd() -> None:
    print("RGPD (EUR-Lex)…")
    html = CLIENT.get(RGPD_URL).text
    rows = []
    # Format EUR-Lex récent : <div class="eli-subdivision" id="art_33"> ... </div>
    parts = re.split(r'<div[^>]+id="art_(\d+)"[^>]*>', html)
    if len(parts) > 3:
        for i in range(1, len(parts), 2):
            num, body = parts[i], parts[i + 1]
            body = re.split(r'<div[^>]+id="(?:art_\d+|anx_[^"]+|cpt_[^"]+)"', body)[0]
            txt = _strip(body)
            titre = txt.split("\n")[1] if "\n" in txt else ""
            rows.append({"code": "RGPD", "num": num, "titre": titre, "texte": txt, "en_vigueur_depuis": "2018-05-25",
                         "url": "https://eur-lex.europa.eu/legal-content/FR/TXT/?uri=CELEX:32016R0679#d1e40-1-1",
                         "source": "EUR-Lex CELEX 32016R0679 (FR)", "officiel": True, "telecharge_le": now()})
    else:  # ancien format : <p class="ti-art">Article 33</p>
        for m in re.finditer(r'<p class="ti-art"[^>]*>Article (\d+)</p>(.*?)(?=<p class="ti-art"|$)', html, re.S):
            rows.append({"code": "RGPD", "num": m.group(1), "titre": "", "texte": _strip(m.group(2)), "en_vigueur_depuis": "2018-05-25",
                         "url": RGPD_URL, "source": "EUR-Lex CELEX 32016R0679 (FR)", "officiel": True, "telecharge_le": now()})
    if not rows:
        raise RuntimeError("Structure EUR-Lex non reconnue : adapter le parseur.")
    write_jsonl(REG / "rgpd.jsonl", rows)


# ----------------------------------------------------------------------------- Gels d'avoirs
def fetch_gels() -> None:
    print("Registre des gels d'avoirs…")
    data = CLIENT.get(GELS_URL).json()
    out = PUB / "gels_avoirs" / "registre_gels.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"telecharge_le": now(), "url": GELS_URL, "data": data}, ensure_ascii=False), encoding="utf-8")
    n = len(((data.get("Publications") or {}).get("PublicationDetail")) or [])
    print(f"  -> {out.relative_to(ROOT)} ({n} entrées)")


STEPS = {"finess": fetch_finess, "mutualite": fetch_mutualite, "cmf": fetch_cmf, "css": fetch_css, "rgpd": fetch_rgpd, "gels": fetch_gels}

if __name__ == "__main__":
    wanted = sys.argv[1:] or list(STEPS)
    for s in wanted:
        try:
            STEPS[s]()
        except Exception as e:  # noqa: BLE001
            print(f"  !! {s} en échec : {e}")
    print("Terminé. Étape suivante : python scripts/build_corpus.py")
