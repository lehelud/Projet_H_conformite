"""Interface Streamlit du chatbot conformité.   streamlit run app_streamlit.py

Onglets : Chat (réponse + preuves) | Évaluation (jeu de dev, score au barème) | Données (aperçu base & contrôles).
L'interface n'est qu'une vitrine : la logique notée par le jury est dans team_bot.answer -> src/agent.py.
"""
from __future__ import annotations

import json
import queue
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import streamlit as st

from src import db, llm, semantique
from src.agent import route, route_event, run
from src.config import ABSTENTION, AGENT_BACKEND, DB_PATH, FINESS_PATH, MAX_AGENT_STEPS, TIME_BUDGET_S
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
    show_trace = st.toggle("Afficher le déroulé de l'agent (routage, étapes, outils)", value=True)
    if st.button("Nouvelle conversation"):
        st.session_state.pop("messages", None)
    st.divider()
    st.markdown("**Exemples**")
    for ex in EXEMPLES:
        if st.button(ex, width="stretch"):
            st.session_state["pending"] = ex

tab_chat, tab_eval, tab_data, tab_sem = st.tabs(["💬 Chat", "📊 Évaluation", "🗄️ Données", "🧠 Modèle sémantique"])

# ----------------------------------------------------------------------------- CHAT
MOTIFS_FIN = {
    "reponse": "🏁 Fin de la boucle : réponse rédigée",
    "budget": "⏱️ Fin de la boucle : budget de temps dépassé → abstention",
    "etapes": "🔁 Fin de la boucle : nombre maximal d'étapes atteint → abstention",
    "quota": "🚫 Fin de la boucle : quota du fournisseur LLM atteint → abstention",
}
CLES_RESUME = ("count", "n_rows", "total", "n_verifies", "n_correspondances", "procedures_collectives", "homonymes_possibles")


def _args(args) -> str:
    return json.dumps(args or {}, ensure_ascii=False)[:200]


def _resume(output: str) -> str:
    """Une ligne lisible pour le résultat d'un outil : chiffres clés, erreur, ou début du texte."""
    try:
        d = json.loads(output)
    except (ValueError, TypeError):
        return (output or "")[:150].replace("\n", " ")
    if isinstance(d, dict):
        if "error" in d:
            return f"⚠️ erreur : {str(d['error'])[:150]}"
        cles = [f"{k} = {d[k]}" for k in CLES_RESUME if k in d]
        return " · ".join(cles) if cles else "champs : " + ", ".join(list(d)[:6])
    if isinstance(d, list):
        return f"{len(d)} élément(s)"
    return str(d)[:150]


def afficher_evenement(ev: dict, detail: bool = True) -> None:
    """Affiche une étape de la boucle de l'agent (routage, décision du LLM, résultat d'outil, fin)."""
    t = ev.get("type")
    if t == "route":
        st.markdown(f"🧭 **Routage par mots-clés** → familles : **{', '.join(ev['familles'])}**")
        if ev.get("defaut"):
            st.markdown("- aucun mot-clé reconnu : toutes les familles sont ouvertes")
        else:
            for fam, kws in ev.get("raisons", {}).items():
                st.markdown(f"- {fam} : " + ", ".join(f"« {k} »" for k in kws))
            if "mixte" in ev["familles"]:
                st.markdown("- mixte : plusieurs familles reconnues")
        st.markdown(f"**{len(ev['outils'])} outils proposés au LLM** : " + ", ".join(f"`{o}`" for o in ev["outils"]))
        st.caption("Le LLM ne voit que ces outils ; c'est lui qui choisit lequel appeler, d'après leur description.")
    elif t == "llm":
        if ev.get("conclut"):
            st.markdown(f"✍️ **Étape {ev['step']} — le LLM a assez d'éléments et rédige la réponse**")
            return
        st.markdown(f"🤖 **Étape {ev['step']} — le LLM décide d'appeler** "
                    + " + ".join(f"`{a['tool']}`" for a in ev.get("appels", [])))
        for a in ev.get("appels", []):
            st.caption(f"{a['tool']}({_args(a.get('args'))})")
        if ev.get("pensee"):
            st.caption(f"💭 {ev['pensee'][:400]}")
    elif t == "tool":
        duree = f" en {ev['s']} s" if ev.get("s") is not None else ""
        st.markdown(f"🔧 `{ev['tool']}` a répondu{duree} : {_resume(ev.get('output', ''))}")
        if detail:
            st.code((ev.get("output") or "")[:1500], language="json")
    elif t == "repli":
        st.markdown(f"↩️ Le fournisseur a refusé un outil hors routage : on recommence avec tous les outils ({ev.get('outils')}).")
    elif t == "fin":
        st.markdown(f"{MOTIFS_FIN.get(ev.get('motif'), MOTIFS_FIN['reponse'])} — Réponse courte : **{ev.get('court', '')}**")


def libelle_deroule(events: list[dict], latence: float | None = None) -> str:
    n_llm = sum(e["type"] == "llm" for e in events)
    n_out = sum(e["type"] == "tool" for e in events)
    fin = f" · {latence} s" if latence is not None else ""
    return f"🔁 Déroulé de l'agent : {n_llm} étape(s) LLM, {n_out} appel(s) d'outil{fin}"


def libelle_en_cours(ev: dict) -> str:
    t = ev.get("type")
    if t == "route":
        return f"Routage : {', '.join(ev['familles'])} — {len(ev['outils'])} outils proposés…"
    if t == "llm":
        if ev.get("conclut"):
            return f"Étape {ev['step']} : rédaction de la réponse…"
        return f"Étape {ev['step']} : appel de {', '.join(a['tool'] for a in ev.get('appels', []))}…"
    if t == "tool":
        return f"Étape {ev['step']} : {ev['tool']} a répondu, le LLM lit le résultat…"
    return "L'agent travaille…"


with tab_chat:
    st.session_state.setdefault("messages", [])
    for m in st.session_state["messages"]:
        with st.chat_message(m["role"]):
            if show_trace and m.get("events"):
                with st.expander(libelle_deroule(m["events"], m.get("latence"))):
                    for ev in m["events"]:
                        afficher_evenement(ev)
            st.markdown(m["content"])
            if m.get("meta"):
                st.caption(m["meta"])

    prompt = st.chat_input("Posez une question de conformité…") or st.session_state.pop("pending", None)
    if prompt:
        st.session_state["messages"].append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(prompt)
        with st.chat_message("assistant"):
            vus: list[dict] = []
            with st.status("L'agent démarre…", expanded=show_trace) as statut:
                # L'agent tourne dans un fil à part et publie ses étapes dans une file ; on les affiche au fil de l'eau.
                file_ev: queue.Queue = queue.Queue()
                ex = ThreadPoolExecutor(max_workers=1)
                fut = ex.submit(run, prompt, None, file_ev.put)
                while True:
                    try:
                        ev = file_ev.get(timeout=0.2)
                    except queue.Empty:
                        if fut.done():
                            break
                        continue
                    vus.append(ev)
                    statut.update(label=libelle_en_cours(ev))
                    if show_trace:
                        afficher_evenement(ev)
                while not file_ev.empty():  # derniers événements publiés juste avant la fin
                    ev = file_ev.get_nowait()
                    vus.append(ev)
                    if show_trace:
                        afficher_evenement(ev)
                ex.shutdown(wait=False)
                try:
                    r = fut.result()
                except Exception as e:  # noqa: BLE001
                    statut.update(label="Erreur pendant l'analyse", state="error")
                    st.error(f"Erreur : {type(e).__name__} — {e}")
                    st.stop()
                statut.update(label=libelle_deroule(r.events or vus, r.latency_s), state="complete", expanded=False)
            st.markdown(r.answer)
            meta = f"⏱ {r.latency_s} s · {r.tokens} tokens · {r.llm_calls} appel(s) LLM · familles : {', '.join(r.familles)}"
            st.caption(meta)
        st.session_state["messages"].append({"role": "assistant", "content": r.answer, "meta": meta,
                                             "trace": r.trace, "events": r.events or vus, "latence": r.latency_s})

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


# ----------------------------------------------------------------------------- MODÈLE SÉMANTIQUE
# Tout ce que l'agent sait, voit et peut faire, LU depuis les sources de vérité (src/semantique.py).
with tab_sem:
    st.caption("Ce que l'agent sait, voit et peut faire. Tout est lu dans le code et la base : "
               "cet onglet reste juste quand on ajoute un outil, une règle ou une colonne.")
    s_vue, s_route, s_outils, s_donnees, s_sources, s_prompt = st.tabs(
        ["Vue d'ensemble", "Routage", "Outils", "Données internes", "Sources & textes", "Prompt système"])

    with s_vue:
        st.markdown("#### Comment une question devient une réponse")
        st.graphviz_chart(semantique.dot_boucle())
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Moteur de l'agent", AGENT_BACKEND)
        c2.metric("Modèle LLM", llm.MODEL or llm.BACKEND)
        c3.metric("Budget par question", f"{TIME_BUDGET_S:.0f} s")
        c4.metric("Étapes LLM max", MAX_AGENT_STEPS)
        st.markdown(
            "- **Routage** : des mots-clés de la question désignent une ou plusieurs familles ; seuls les outils de "
            "ces familles sont proposés au LLM (moins de tokens, moins d'erreurs).\n"
            "- **Boucle** : à chaque étape, le LLM choisit un ou plusieurs outils d'après leur description, lit leurs "
            "résultats, puis recommence ou rédige la réponse.\n"
            "- **Outils** : seuls à produire des chiffres et des faits (SQL en lecture seule, API publiques, corpus).\n"
            "- **Garde-fous** : budget de temps, nombre d'étapes limité, une seule ligne « Réponse courte » à la fin.")
        st.markdown("#### Format de la réponse courte")
        st.dataframe(pd.DataFrame([
            {"type de question": "nombre", "exemple": "Réponse courte: 1400.08", "notation": "valeur exacte"},
            {"type de question": "liste d'identifiants", "exemple": "Réponse courte: ID_1, ID_2", "notation": "F1"},
            {"type de question": "texte", "exemple": "une phrase courte", "notation": "juge LLM"},
            {"type de question": "abstention", "exemple": f"Réponse courte: {ABSTENTION}", "notation": "0 point (au lieu de −0,25)"},
        ]), hide_index=True, width="stretch")

    with s_route:
        st.markdown("#### Familles et mots-clés déclencheurs")
        st.caption("Plusieurs familles reconnues ajoutent « mixte ». Aucun mot-clé reconnu : toutes les familles sont ouvertes.")
        st.dataframe(pd.DataFrame([{"famille": r["famille"], "mots-clés": ", ".join(r["mots_cles"]),
                                    "outils proposés": ", ".join(r["outils"])} for r in semantique.routage()]),
                     hide_index=True, width="stretch")
        st.markdown("#### Tester le routage")
        essai = st.text_input("Question à router", "Combien de sinistres chez des prestataires en liquidation ?")
        if essai:
            ev = route_event(essai, route(essai))
            afficher_evenement(ev)

    with s_outils:
        tous = semantique.outils()
        familles = sorted({f for o in tous for f in o["familles"]})
        choix = st.multiselect("Familles", familles, default=familles)
        retenus = [o for o in tous if set(o["familles"]) & set(choix)]
        st.caption(f"{len(retenus)} outil(s). Le LLM ne voit QUE ces textes : nom, description et paramètres "
                   f"(environ {sum(o['taille'] for o in retenus):,} caractères de schéma pour cette sélection).".replace(",", " "))
        for o in retenus:
            with st.expander(f"🔧 {o['nom']} — {', '.join(o['familles'])}"):
                for cle, val in o["sections"].items():
                    st.markdown(f"**{cle}** : {val}")
                if o["parametres"]:
                    st.dataframe(pd.DataFrame(o["parametres"]), hide_index=True, width="stretch")
                else:
                    st.caption("Aucun paramètre.")
                st.caption("Schéma JSON exact envoyé au LLM :")
                st.json(o["schema"], expanded=False)
        st.markdown("#### Les 16 contrôles qualité (outil run_check)")
        st.code(checks.describe_checks(), language="text")

    with s_donnees:
        st.markdown(f"#### Base interne (fictive) — arrêtée au {db.date_reference()}")
        st.caption("Les liens ne sont pas contraints dans la base : des orphelins existent volontairement. "
                   "En orange, le lien vers une source publique.")
        st.graphviz_chart(semantique.dot_donnees())
        for t in semantique.dictionnaire():
            with st.expander(f"🗂️ {t['table']} — {t.get('lignes', '?')} lignes" + (f" · {t['description']}" if t["description"] else "")):
                st.dataframe(pd.DataFrame([{"colonne": c["colonne"], "type": c["type"], "rôle": c["role"],
                                            "sens / pièges": c["description"]} for c in t["colonnes"]]),
                             hide_index=True, width="stretch")
        st.markdown("#### Règles métier (seuils et délais lus par l'agent, jamais codés en dur)")
        st.dataframe(pd.DataFrame(semantique.regles_metier()), hide_index=True, width="stretch")

    with s_sources:
        st.markdown("#### Sources de données")
        st.dataframe(pd.DataFrame(semantique.sources()), hide_index=True, width="stretch")
        st.markdown("#### Corpus réglementaire")
        st.caption("Une fiche repère est une paraphrase (« officiel: false ») : utile pour trouver l'article, "
                   "mais le bot doit signaler que ce n'est pas le texte officiel.")
        st.dataframe(pd.DataFrame(semantique.corpus()), hide_index=True, width="stretch")

    with s_prompt:
        st.caption("Consigne envoyée au LLM avant chaque question (date de référence de la base incluse).")
        st.code(semantique.prompt_systeme(), language="text")

