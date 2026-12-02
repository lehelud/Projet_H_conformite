"""Données du jour J : diagnostic, import vers une nouvelle base, client MCP, origine des seuils. Sans réseau ni LLM."""
import asyncio
import csv
import importlib
import sqlite3
import subprocess
import sys
from argparse import Namespace
from pathlib import Path

import pytest

from src import db, donnees
from src.config import DB_PATH, ROOT


def _base_vide(tmp_path: Path) -> Path:
    p = tmp_path / "vide.db"
    con = sqlite3.connect(p)
    con.executescript(donnees.SCHEMA_SQL.read_text(encoding="utf-8"))
    con.close()
    return p


def test_diagnostic_base_de_reference_et_base_vide(tmp_path):
    assert donnees.diagnostic(DB_PATH)["verdict"] == "prêt"
    d = donnees.diagnostic(_base_vide(tmp_path))
    assert d["verdict"] == "insuffisant"
    sujets = {p["sujet"] for p in d["points"] if p["niveau"] == "bloquant"}
    assert {"Table sinistres", "Date de référence"} <= sujets
    assert any(p["sujet"].startswith("Règle SEUIL_") for p in d["points"])  # seuils absents signalés
    assert donnees.diagnostic(tmp_path / "absente.db")["verdict"] == "insuffisant"


def test_regles_lues_par_les_controles():
    assert set(donnees.regles_lues_par_les_controles()) == {
        "SEUIL_JUSTIFICATIF_EUR", "DELAI_NOTIFICATION_CNIL_H", "DELAI_TRAITEMENT_ALERTE_J", "SEUIL_ESPECES_ALERTE_EUR"}


def test_import_reconstruit_une_base_exploitable(tmp_path):
    """Export CSV de la base de référence -> import dans une base neuve : mêmes volumes, diagnostic « prêt »."""
    src = tmp_path / "import"
    src.mkdir()
    attendu = donnees.schema_attendu()
    for table in attendu:
        rows = db.query(f"SELECT * FROM {table}")
        with open(src / f"{table}.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=attendu[table])
            w.writeheader()
            w.writerows(rows)
    out = tmp_path / "importee.db"
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "importer_donnees.py"), str(src), "--out", str(out)],
                       capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, r.stderr
    d = donnees.diagnostic(out)
    assert d["verdict"] == "prêt"
    assert d["lignes"] == donnees.diagnostic(DB_PATH)["lignes"]


def test_import_refuse_d_ecraser_la_base_de_reference(tmp_path):
    (tmp_path / "x.csv").write_text("a\n1\n", encoding="utf-8")
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "importer_donnees.py"), str(tmp_path / "x.csv"),
                        "--out", str(ROOT / "data" / "interne" / "mutuelle.db")], capture_output=True, text=True, cwd=ROOT)
    assert r.returncode != 0 and "jamais modifiée" in (r.stdout + r.stderr)


def test_client_mcp_liste_appelle_et_recupere_des_lignes():
    pytest.importorskip("mcp")
    from mcp.server import MCPServer

    sys.path.insert(0, str(ROOT / "scripts"))
    client = importlib.import_module("mcp_client")
    serveur = MCPServer("donnees-test")

    @serveur.tool()
    def lignes(table: str) -> list[dict]:
        """Renvoie des lignes de la table demandée."""
        return [{"id_sinistre": "X1", "table": table}, {"id_sinistre": "X2", "table": table}]

    outils = asyncio.run(client.executer(Namespace(action="outils"), serveur))
    assert outils[0]["nom"] == "lignes" and "table" in outils[0]["parametres"]
    res = asyncio.run(client.executer(Namespace(action="appeler", nom="lignes", args='{"table": "sinistres"}'), serveur))
    assert [r["id_sinistre"] for r in res] == ["X1", "X2"]


def test_origine_des_seuils_dans_les_resultats(monkeypatch, tmp_path):
    from src.qdd import checks

    assert checks.violations_hors_delai()["origine_parametres"]["heures"] == "regles_metier.DELAI_NOTIFICATION_CNIL_H"
    assert checks.violations_hors_delai(48)["origine_parametres"]["heures"] == "fourni par la question"
    monkeypatch.setattr(db, "scalar", lambda *a, **k: None)  # règle absente
    assert "VALEUR DE SECOURS" in checks.operations_especes()["origine_parametres"]["seuil"]
    assert "LISTE PAR DÉFAUT" in checks.operations_pays_a_risque()["origine_parametres"]["pays"]
