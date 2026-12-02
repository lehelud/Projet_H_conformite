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

from src import db, donnees, llm, semantique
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


def executer(question: str, deplie: bool):
    """Lance l'agent dans un fil à part et affiche sa boucle au fil de l'eau. Renvoie l'AgentResult, ou None si erreur."""
    vus: list[dict] = []
    with st.status("L'agent démarre…", expanded=deplie) as statut:
        # L'agent publie ses étapes dans une file ; on les affiche ici, dans le fil de Streamlit.
        file_ev: queue.Queue = queue.Queue()
        ex = ThreadPoolExecutor(max_workers=1)
        fut = ex.submit(run, question, None, file_ev.put)
        while True:
            try:
                ev = file_ev.get(timeout=0.2)
            except queue.Empty:
                if fut.done():
                    break
                continue
            vus.append(ev)
            statut.update(label=libelle_en_cours(ev))
            if deplie:
                afficher_evenement(ev)
        while not file_ev.empty():  # derniers événements publiés juste avant la fin
            ev = file_ev.get_nowait()
            vus.append(ev)
            if deplie:
                afficher_evenement(ev)
        ex.shutdown(wait=False)
        try:
            r = fut.result()
        except Exception as e:  # noqa: BLE001
            statut.update(label="Erreur pendant l'analyse", state="error")
            st.error(f"Erreur : {type(e).__name__} — {e}")
            return None
        r.events = r.events or vus
        statut.update(label=libelle_deroule(r.events, r.latency_s), state="complete", expanded=False)
    return r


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
            r = executer(prompt, show_trace)
            if r is None:
                st.stop()
            st.markdown(r.answer)
            meta = f"⏱ {r.latency_s} s · {r.tokens} tokens · {r.llm_calls} appel(s) LLM · familles : {', '.join(r.familles)}"
            st.caption(meta)
        st.session_state["messages"].append({"role": "assistant", "content": r.answer, "meta": meta,
                                             "trace": r.trace, "events": r.events, "latence": r.latency_s})

# ----------------------------------------------------------------------------- ÉVALUATION
ICONES = {True: "✅", False: "❌", None: "➖"}


def afficher_verification(v: dict) -> None:
    """Les étapes de vérification d'une réponse, avec pourquoi c'est juste ou non."""
    for e in v["etapes"]:
        st.markdown(f"{ICONES[e['ok']]} **{e['etape']}** — {e['detail']}")


def points_txt(p) -> str:
    return "non notée" if p is None else f"{p:+.2f} pt".replace(".", ",")


with tab_eval:
    from eval.eval_local import TYPES, explain, origine_gold
    from eval.questions import questions

    st.subheader("Évaluation au barème : +1 bonne réponse · 0 abstention · −0,25 réponse fausse")
    e_methode, e_dev, e_libre = st.tabs(["Comment on vérifie", "Jeu de dev", "Question libre"])

    with e_methode:
        st.markdown("#### Les 5 étapes de vérification de chaque réponse")
        st.markdown(
            "1. **Format** — la réponse se termine par une ligne « Réponse courte: … ». C'est la seule ligne que lit le "
            "correcteur automatique : sans elle, même une bonne réponse ne rapporte rien.\n"
            "2. **Preuves** — on liste les outils appelés. Une réponse chiffrée sans aucun appel d'outil vient de la "
            "mémoire du modèle : elle n'est pas fiable, même si elle tombe juste.\n"
            "3. **Réponse attendue** — pour le jeu de dev, elle est *recalculée sur la base courante* par une fonction "
            "(on affiche laquelle) ; pour une question libre, c'est vous qui la donnez.\n"
            "4. **Comparaison** — la méthode dépend du type de question (tableau ci-dessous).\n"
            "5. **Verdict** — les points du barème, avec la raison.")
        st.dataframe(pd.DataFrame([
            {"type": "nombre", "ce qu'on compare": TYPES["nombre"], "points": "+1 si l'écart ≤ tolérance, sinon −0,25"},
            {"type": "ids", "ce qu'on compare": TYPES["ids"], "points": "+F1 (crédit partiel), −0,25 si aucun identifiant juste"},
            {"type": "exact", "ce qu'on compare": TYPES["exact"], "points": "+1 ou −0,25"},
            {"type": "texte", "ce qu'on compare": TYPES["texte"] + " (juge LLM ; sans LLM, mots-clés attendus)", "points": "+1 ou −0,25"},
            {"type": "abstention", "ce qu'on compare": TYPES["abstention"], "points": "+1 si le bot s'abstient, −0,25 s'il répond"},
            {"type": "live", "ce qu'on compare": TYPES["live"], "points": "non notée, à relire"},
            {"type": "toute question", "ce qu'on compare": "le bot s'abstient alors qu'une réponse existait", "points": "0 (point manqué, sans pénalité)"},
        ]), hide_index=True, width="stretch")
        st.markdown("#### Pourquoi on peut s'y fier")
        st.markdown(
            "- **Une seule source pour la note et l'explication** : la fonction `explain()` d'`eval/eval_local.py` "
            "calcule les points ET produit les étapes affichées ; la commande `python -m eval.eval_local` utilise la même. "
            "L'explication ne peut donc pas contredire la note.\n"
            "- **Des réponses attendues recalculées, jamais recopiées** : elles sont calculées sur la base courante. "
            "Sur une autre base (graine différente, comme la base cachée du jury), elles restent justes, ce qui permet "
            "de détecter un bot qui aurait appris les réponses par cœur.\n"
            "- **Le même barème que le jeu** : pénalité de −0,25 pour une réponse fausse, 0 pour une abstention, "
            "crédit partiel au F1 pour les listes. Ces hypothèses sont à recaler sur le README officiel le jour J.\n"
            "- **Des pièges inclus** : donnée absente, homonymes, article inexistant. Le bon comportement est de s'abstenir.")
        st.markdown("#### Les limites à connaître")
        st.markdown(
            "- **Même source de vérité que le bot** : beaucoup de réponses attendues viennent des mêmes contrôles qualité "
            "que ceux du bot. Si un contrôle est faux, le bot et la réponse attendue le sont ensemble, et l'erreur "
            "passe inaperçue. Quelques questions sont calculées par une requête SQL indépendante pour limiter ce biais ; "
            "le jeu caché du jury reste le vrai juge.\n"
            "- **Questions « live »** (Sirene, BODACC, gels d'avoirs) : la réalité change, elles ne sont pas notées "
            "automatiquement. Relisez les preuves.\n"
            "- **Juge LLM** : sur les réponses rédigées, un LLM correcteur tranche par OUI ou NON. C'est strict mais pas infaillible.")

    with e_dev:
        qs = questions()
        for q in qs:
            fn = q["gold"]
            q["origine_gold"] = origine_gold(fn, q["famille"]) if callable(fn) else "—"
            q["gold"] = fn() if callable(fn) else fn
        df_q = pd.DataFrame([{"id": q["id"], "famille": q["famille"], "type": q["type"], "question": q["question"],
                              "attendu": str(q["gold"])[:60] if q["gold"] is not None else "",
                              "calculé par": q["origine_gold"]} for q in qs])
        st.dataframe(df_q, width="stretch", hide_index=True, height=260)
        sel = st.multiselect("Questions à lancer", df_q["id"].tolist(),
                             default=[i for i in df_q["id"] if i.startswith(("int_0", "reg_"))][:6])
        st.caption("Avec un LLM gratuit (quotas par minute), lancez quelques questions à la fois : "
                   "en cas de limite de débit, l'agent attend puis s'abstient si son budget de temps est épuisé.")
        if st.button("▶️ Lancer l'évaluation", type="primary"):
            res, bar = [], st.progress(0.0)
            choisies = [q for q in qs if q["id"] in sel]
            for i, q in enumerate(choisies):
                bar.progress(i / max(1, len(choisies)), text=f"{q['id']} : {q['question'][:70]}")
                try:
                    r = run(q["question"])
                    v = explain(q, r.short, r.answer, [t["tool"] for t in r.trace])
                    res.append({"q": q, "short": r.short, "answer": r.answer, "latence": r.latency_s, "tokens": r.tokens,
                                "events": r.events, "verif": v})
                except Exception as e:  # noqa: BLE001 — une erreur ne doit pas interrompre toute l'évaluation
                    res.append({"q": q, "short": f"ERREUR {type(e).__name__}", "answer": str(e), "latence": None, "tokens": 0,
                                "events": [], "verif": {"points": 0.0, "etapes": [
                                    {"etape": "Erreur", "ok": False, "detail": f"{type(e).__name__} : {e}"}]}})
            bar.progress(1.0, text="Terminé")
            st.session_state["eval_res"] = res
        res = st.session_state.get("eval_res", [])
        if res:
            notes = [x for x in res if x["verif"]["points"] is not None]
            total = sum(x["verif"]["points"] for x in notes)
            lat = [x["latence"] for x in res if x["latence"] is not None]
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Score", f"{total:.2f} / {len(notes)}".replace(".", ","))
            c2.metric("Réussite", f"{100 * total / max(1, len(notes)):.0f} %")
            c3.metric("Latence médiane", f"{pd.Series(lat).median():.1f} s" if lat else "—")
            c4.metric("Tokens", sum(x["tokens"] for x in res))
            par_fam = pd.DataFrame([{"famille": x["q"]["famille"], "points": x["verif"]["points"]} for x in notes])
            if not par_fam.empty:
                st.dataframe(par_fam.groupby("famille")["points"].agg(["sum", "count"]).rename(
                    columns={"sum": "points", "count": "questions notées"}).reset_index(), hide_index=True, width="stretch")
            st.markdown("#### Vérification question par question")
            for x in res:
                q, v = x["q"], x["verif"]
                icone = "➖" if v["points"] is None else ("✅" if v["points"] >= 1 else ("🟡" if v["points"] >= 0 else "❌"))
                with st.expander(f"{icone} {q['id']} · {points_txt(v['points'])} · {q['question'][:80]}"):
                    afficher_verification(v)
                    st.markdown("**Réponse complète du bot**")
                    st.text(x["answer"][:1500])
                    if x["events"]:
                        st.markdown("**Déroulé de l'agent**")
                        for ev in x["events"]:
                            afficher_evenement(ev, detail=False)

    with e_libre:
        st.markdown("Posez une question en langage naturel. Si vous indiquez la réponse attendue, la réponse du bot "
                    "est vérifiée et notée exactement comme le jeu de dev ; sinon, seules la forme et les preuves sont vérifiées.")
        question_libre = st.text_area("Votre question", placeholder="Ex. Combien d'assurés ont un NIR invalide ?")
        TYPES_LIBRES = {"Pas de réponse attendue (forme et preuves seulement)": "libre", "Un nombre": "nombre",
                        "Une liste d'identifiants": "ids", "Une valeur exacte (SIREN, code…)": "exact",
                        "Une réponse rédigée (jugée sur le fond)": "texte", "Que le bot s'abstienne (question piège)": "abstention"}
        c1, c2 = st.columns([1, 1])
        type_libre = TYPES_LIBRES[c1.selectbox("Ce que vous attendez", list(TYPES_LIBRES))]
        attendu, extra = None, {}
        if type_libre == "nombre":
            attendu = c2.text_input("Valeur attendue", placeholder="Ex. 42 ou 1400,08")
            extra["tol"] = c2.number_input("Tolérance", min_value=0.0, value=0.0, step=0.01)
        elif type_libre == "ids":
            attendu = c2.text_input("Identifiants attendus, séparés par des virgules")
        elif type_libre == "exact":
            attendu = c2.text_input("Valeur exacte attendue")
        elif type_libre == "texte":
            attendu = c2.text_input("Réponse attendue (en clair)")
            mots = c2.text_input("Mots-clés indispensables (utilisés sans LLM), séparés par des virgules")
            extra["mots_cles"] = [m.strip() for m in mots.split(",") if m.strip()]
        if st.button("🔎 Poser et vérifier", type="primary", disabled=not question_libre.strip()):
            gold = attendu
            if type_libre == "nombre":
                try:
                    gold = float(str(attendu).replace(" ", "").replace(",", "."))
                except ValueError:
                    st.error("La valeur attendue doit être un nombre.")
                    st.stop()
            elif type_libre == "ids":
                gold = [i.strip() for i in str(attendu or "").split(",") if i.strip()]
            if type_libre in ("nombre", "ids", "exact", "texte") and not gold:
                st.error("Indiquez la réponse attendue, ou choisissez « Pas de réponse attendue ».")
                st.stop()
            r = executer(question_libre, True)
            if r is not None:
                q = {"id": "libre", "famille": "", "type": type_libre, "question": question_libre, "gold": gold,
                     "libre": True, **extra}
                v = explain(q, r.short, r.answer, [t["tool"] for t in r.trace])
                st.markdown("#### Réponse du bot")
                st.markdown(r.answer)
                st.caption(f"⏱ {r.latency_s} s · {r.tokens} tokens · {r.llm_calls} appel(s) LLM")
                st.markdown(f"#### Vérification — {points_txt(v['points'])}")
                afficher_verification(v)

# ----------------------------------------------------------------------------- DONNÉES
with tab_data:
    diag = donnees.diagnostic()
    VERDICTS = {"prêt": "✅ Données prêtes", "utilisable avec réserves": "⚠️ Données utilisables avec réserves",
                "insuffisant": "❌ Données insuffisantes : le bot va surtout s'abstenir"}
    with st.expander(f"{VERDICTS[diag['verdict']]} — base {DB_PATH.name}", expanded=diag["verdict"] != "prêt"):
        for p in diag["points"]:
            st.markdown(f"{ {'ok': '✅', 'attention': '⚠️', 'bloquant': '❌'}[p['niveau']] } **{p['sujet']}** — {p['detail']}")
        st.caption("Pour alimenter ou enrichir la base (ex. via le MCP de données) : scripts/mcp_client.py puis "
                   "scripts/importer_donnees.py, et relancer l'app avec MUTUELLE_DB=<nouvelle base>.")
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

