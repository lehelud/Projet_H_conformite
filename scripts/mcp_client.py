"""Client MCP en ligne de commande : explorer le serveur MCP de données du jour J et en récupérer le contenu.

    python scripts/mcp_client.py --url https://<lien-mcp>/mcp outils                      # outils disponibles et paramètres
    python scripts/mcp_client.py --url https://<lien-mcp>/mcp ressources                  # ressources exposées
    python scripts/mcp_client.py --url https://<lien-mcp>/mcp appeler <outil> --args '{"table": "sinistres"}' \\
                                 --out data/import/sinistres.json                          # appel + sauvegarde
    python scripts/mcp_client.py --url https://<lien-mcp>/mcp lire <uri> --out data/import/x.json
    python scripts/mcp_client.py --cmd "python mon_serveur.py" outils                      # serveur local (stdio)
    En-tête d'authentification si besoin : --header "Authorization=Bearer <jeton>"

Les fichiers sauvegardés (JSON) s'importent ensuite avec : python scripts/importer_donnees.py data/import/ --out ...
Le bot noté n'utilise PAS ce client : il sert à alimenter et tester la base pendant la coding session.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import shlex
from pathlib import Path


def _texte(contenu) -> object:
    """Contenu d'un résultat MCP -> objet Python (JSON décodé si possible, sinon texte)."""
    morceaux = []
    for c in contenu or []:
        t = getattr(c, "text", None)
        if t is None:
            continue
        try:
            morceaux.append(json.loads(t))
        except ValueError:
            morceaux.append(t)
    return morceaux[0] if len(morceaux) == 1 else morceaux


def _cible(args):
    from mcp import StdioServerParameters

    if args.cmd:
        cmd = shlex.split(args.cmd)
        return StdioServerParameters(command=cmd[0], args=cmd[1:])
    if args.header:
        import httpx2  # client HTTP utilisé par le SDK MCP
        from mcp.client.streamable_http import streamable_http_client

        entetes = dict(h.split("=", 1) for h in args.header)
        return streamable_http_client(args.url, http_client=httpx2.AsyncClient(headers=entetes, timeout=60))
    return args.url


async def executer(args, serveur=None) -> object:
    """Exécute la commande ; `serveur` permet de passer un serveur MCP en mémoire (tests)."""
    from mcp import Client

    async with Client(serveur if serveur is not None else _cible(args)) as client:
        if args.action == "outils":
            res = await client.list_tools()
            return [{"nom": t.name, "description": (t.description or "").strip(),
                     "parametres": (t.inputSchema or {}).get("properties", {}) if hasattr(t, "inputSchema")
                     else getattr(t, "input_schema", {}).get("properties", {})} for t in res.tools]
        if args.action == "ressources":
            res = await client.list_resources()
            return [{"uri": str(r.uri), "nom": r.name, "description": r.description} for r in res.resources]
        if args.action == "appeler":
            res = await client.call_tool(args.nom, json.loads(args.args or "{}"))
            if getattr(res, "isError", False) or getattr(res, "is_error", False):
                raise SystemExit(f"Erreur renvoyée par l'outil : {_texte(res.content)}")
            structure = getattr(res, "structuredContent", None) or getattr(res, "structured_content", None)
            if isinstance(structure, dict) and list(structure) == ["result"]:  # liste emballée par le serveur
                structure = structure["result"]
            return structure if structure is not None else _texte(res.content)
        if args.action == "lire":
            res = await client.read_resource(args.nom)
            return _texte(res.contents)
    raise SystemExit(f"Action inconnue : {args.action}")


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--url", help="URL du serveur MCP (HTTP « streamable »)")
    src.add_argument("--cmd", help="commande lançant un serveur MCP local (stdio)")
    ap.add_argument("--header", action="append", help="en-tête HTTP NOM=valeur (répétable)")
    ap.add_argument("action", choices=["outils", "ressources", "appeler", "lire"])
    ap.add_argument("nom", nargs="?", help="nom de l'outil (appeler) ou URI de la ressource (lire)")
    ap.add_argument("--args", help="arguments JSON de l'outil")
    ap.add_argument("--out", help="fichier JSON où sauvegarder le résultat")
    return ap


def main() -> None:
    args = parser().parse_args()
    if args.action in ("appeler", "lire") and not args.nom:
        raise SystemExit("Préciser le nom de l'outil ou l'URI de la ressource.")
    res = asyncio.run(executer(args))
    texte = json.dumps(res, ensure_ascii=False, indent=2, default=str)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(texte, encoding="utf-8")
        n = len(res) if isinstance(res, list) else 1
        print(f"Résultat sauvegardé : {args.out} ({n} élément(s))")
    else:
        print(texte)


if __name__ == "__main__":
    main()
