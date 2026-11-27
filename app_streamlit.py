"""Interface Streamlit du chatbot conformité.   streamlit run app_streamlit.py

Onglets : Chat (réponse + preuves) | Évaluation (jeu de dev, score au barème) | Données (aperçu base & contrôles).
L'interface n'est qu'une vitrine : la logique notée par le jury est dans team_bot.answer -> src/agent.py.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import pandas as pd
import streamlit as st

from src import db, llm
from src.agent import route, run
from src.config import DB_PATH, FINESS_PATH
from src.qdd import checks

ROOT = Path(__file__).parent
st.set_page_config(page_title="Chatbot conformité mutuelle", page_icon="🛡️", layout="wide")

EXEMPLES = [
    "Combien de contrats résiliés sont encore prélevés, et pour quel montant ?",
    "Combien de sinistres de plus de 100 € n'ont aucun justificatif valide ?",
    "Quel est le SIREN de l'établissement FINESS 750150146 et est-il toujours ouvert ?",
    "Dans quel délai faut-il notifier une violation de données à la CNIL ?",
    "Combien de violations ont été notifiées hors délai et quel article s'applique ?",
]

with st.sidebar:
    st.title("🛡️ Conformité mutuelle")
    st.caption("Chaque chiffre vient d'un outil, chaque affirmation d'une source.")
    st.markdown(f"**LLM** : `{llm.BACKEND}` / `{llm.MODEL}`")
    if llm.BACKEND == "mock":
        st.warning("Aucun LLM configuré (.env) : mode mock, le bot s'abstient toujours.")
    st.markdown(f"**Base** : `{DB_PATH.name}` (arrêtée au {db.date_reference()})")
    st.markdown(f"**FINESS** : `{FINESS_PATH.name}`")
    show_trace = st.toggle("Afficher les preuves (outils appelés)", value=True)
    if st.button("Nouvelle conversation"):
        st.session_state.pop("messages", None)
    st.divider()
    st.markdown("**Exemples**")
    for ex in EXEMPLES:
        if st.button(ex, width="stretch"):
            st.session_state["pending"] = ex

tab_chat, tab_eval, tab_data = st.tabs(["💬 Chat", "📊 Évaluation", "🗄️ Données"])

# ----------------------------------------------------------------------------- CHAT
with tab_chat:
    st.session_state.setdefault("messages", [])
    for m in st.session_state["messages"]:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])
            if m.get("meta"):
                st.caption(m["meta"])
            if show_trace and m.get("trace"):
                with st.expander(f"🔎 Preuves — {len(m['trace'])} appel(s) d'outil"):
                    for t in m["trace"]:
                        st.markdown(f"**{t['tool']}** `{json.dumps(t['args'], ensure_ascii=False)[:300]}` — {t['s']} s")
                        st.code(t["output"][:2000], language="json")

    prompt = st.chat_input("Posez une question de conformité…") or st.session_state.pop("pending", None)
    if prompt:
        st.session_state["messages"].append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(prompt)
        with st.chat_message("assistant"):
            with st.spinner(f"Analyse en cours… (routage : {', '.join(sorted(route(prompt)))})"):
                try:
                    r = run(prompt)
                except Exception as e:  # noqa: BLE001
                    st.error(f"Erreur : {type(e).__name__} — {e}")
                    st.stop()
            st.markdown(r.answer)
            meta = f"⏱ {r.latency_s} s · {r.tokens} tokens · {r.llm_calls} appel(s) LLM · familles : {', '.join(r.familles)}"
            st.caption(meta)
            if show_trace and r.trace:
                with st.expander(f"🔎 Preuves — {len(r.trace)} appel(s) d'outil"):
                    for t in r.trace:
                        st.markdown(f"**{t['tool']}** `{json.dumps(t['args'], ensure_ascii=False)[:300]}` — {t['s']} s")
                        st.code(t["output"][:2000], language="json")
        st.session_state["messages"].append({"role": "assistant", "content": r.answer, "meta": meta, "trace": r.trace})

# ----------------------------------------------------------------------------- ÉVALUATION
with tab_eval:
    st.subheader("Jeu de dev — barème +1 / 0 / −¼")
    from eval.eval_local import score
    from eval.questions import questions

    qs = questions()
    for q in qs:
        q["gold"] = q["gold"]() if callable(q["gold"]) else q["gold"]
    df_q = pd.DataFrame([{k: q[k] for k in ("id", "famille", "type", "question")} | {"gold": str(q["gold"])[:80]} for q in qs])
    sel = st.multiselect("Questions à lancer", df_q["id"].tolist(), default=[i for i in df_q["id"] if i.startswith(("int_0", "reg_"))][:6])
    st.dataframe(df_q, width="stretch", hide_index=True, height=250)
    st.caption("Avec un LLM gratuit (quotas par minute), lancez quelques questions à la fois : "
               "en cas de limite de débit, l'agent attend puis s'abstient si son budget de temps est épuisé.")
    if st.button("▶️ Lancer l'évaluation", type="primary"):
        res, bar = [], st.progress(0.0)
        for i, q in enumerate([q for q in qs if q["id"] in sel]):
            try:
                r = run(q["question"])
                row = {"score": score(q, r.short, r.answer), "réponse courte": r.short, "latence_s": r.latency_s, "tokens": r.tokens}
            except Exception as e:  # noqa: BLE001 — une erreur ne doit pas interrompre toute l'évaluation
                row = {"score": 0.0, "réponse courte": f"ERREUR {type(e).__name__}", "latence_s": None, "tokens": 0}
            res.append({"id": q["id"], "type": q["type"], **row, "gold": str(q["gold"])[:60]})
            bar.progress((i + 1) / len(sel))
        df = pd.DataFrame(res)
        noted = df.dropna(subset=["score"])
        c1, c2, c3 = st.columns(3)
        c1.metric("Score", f"{noted['score'].sum():.2f} / {len(noted)}")
        c2.metric("Latence médiane", f"{df['latence_s'].median():.1f} s")
        c3.metric("Tokens", int(df["tokens"].sum()))
        st.dataframe(df, width="stretch", hide_index=True)

# ----------------------------------------------------------------------------- DONNÉES
with tab_data:
    st.subheader("Base interne (fictive)")
    tables = [r["name"] for r in db.query("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    t = st.selectbox("Table", tables, index=tables.index("sinistres") if "sinistres" in tables else 0)
    st.dataframe(pd.DataFrame(db.query(f"SELECT * FROM {t} LIMIT 200")), width="stretch", hide_index=True)
    st.subheader("Contrôles qualité")
    name = st.selectbox("Contrôle", [n for n in checks.CHECKS if n not in ("manquants", "doublons", "chronologie", "orphelins", "formats")])
    if st.button("Lancer le contrôle"):
        t0 = time.time()
        out = checks.run_check(name)
        st.metric(name, out["count"], help=f"{time.time() - t0:.2f} s")
        st.code(out["sql"], language="sql")
        st.write(out["ids"][:100])
