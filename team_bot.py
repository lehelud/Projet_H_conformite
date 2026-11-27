"""CONTRAT D'INTERFACE — le jury appelle team_bot.answer(question).
⚠️ Ne changer NI le nom du fichier NI la signature. Toute la logique vit dans src/agent.py."""
from __future__ import annotations

from src.agent import run
from src.config import ABSTENTION


def answer(question: str) -> str:
    """Renvoie une réponse texte qui se termine TOUJOURS par « Réponse courte: … »."""
    try:
        return run(question).answer
    except Exception as e:  # noqa: BLE001 — une exception ne doit jamais faire perdre plus qu'une abstention
        return f"Erreur interne ({type(e).__name__}).\nRéponse courte: {ABSTENTION}"


if __name__ == "__main__":
    import sys

    print(answer(" ".join(sys.argv[1:]) or "Combien de contrats résiliés sont encore prélevés ?"))
