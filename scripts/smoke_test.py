"""Test de fumée : vérifie l'installation en < 30 s.   python scripts/smoke_test.py [--live]
--live : interroge aussi les API publiques (Sirene, BODACC, gels) et le LLM configuré."""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
LIVE = "--live" in sys.argv


def step(name, fn):
    t0 = time.time()
    try:
        out = fn()
        print(f"[OK]  {name:42} {time.time() - t0:5.2f}s  {str(out)[:90]}")
    except Exception as e:  # noqa: BLE001
        print(f"[KO]  {name:42} {type(e).__name__}: {e}")


from src import db, llm  # noqa: E402
from src.qdd import checks  # noqa: E402
from src.tools import finess, public_apis, reglementaire  # noqa: E402

step("base interne", lambda: f"date_ref={db.date_reference()}, {db.scalar('SELECT COUNT(*) FROM sinistres')} sinistres")
step("référentiel FINESS", lambda: f"{len(finess.finess_index())} établissements")
step("corpus réglementaire", lambda: reglementaire.list_codes())
step("contrôle QDD contrats_resilies_preleves", lambda: checks.run_check("contrats_resilies_preleves")["count"])
if LIVE:
    step("API Sirene", lambda: public_apis.sirene_search("775672165")["resultats"][:1])
    step("API BODACC", lambda: public_apis.bodacc_procedures("775672165")["n_annonces"])
    step("Registre gels d'avoirs", lambda: public_apis.gels_avoirs_check([{"nom": "TEST", "prenom": "Test"}])["taille_registre"])
    step(f"LLM {llm.BACKEND}/{llm.MODEL}", lambda: llm.chat([{"role": "user", "content": "Réponds juste OK"}]).content)
    import team_bot

    step("team_bot.answer (bout en bout)", lambda: team_bot.answer("Combien de contrats résiliés sont encore prélevés ?").splitlines()[-1])
