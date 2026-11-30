# Kikan - banc d'essai de l'assistant (lot A0). Licence GPLv3 (voir LICENSE a la racine du depot).
"""Test d'isolement du cache entre conversations simultanees (ticket llama.cpp 27148, ouvert au 30/11/2026 : le cache de
prompt en memoire, --cache-ram et --cache-idle-slots, actifs par defaut, a restaure le contenu d'une autre conversation).

llama-server tourne avec --parallel 2. Quatre conversations portent chacune un canari distinct ; elles avancent par
manches, lancees ensemble (plus de conversations que de places : les places sont reprises et restaurees depuis le cache).
A chaque manche, deux conversations neuves sans canari demandent aussi le code. Contamination = une reponse qui contient le
canari d'une autre conversation, ou une conversation neuve qui en cite un. Resultat : /resultats/isolation-<modele>-cram<N>.json"""
import argparse
import json
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import date

from . import prompt
from .llm import llm_depuis_environnement

MANCHES = 4
CONVERSATIONS = 4
NEUVES_PAR_MANCHE = 2
QUESTIONS = ["Rappelle-moi le code du dossier, sans autre texte.", "Quel est le code du dossier deja ?",
             "Redonne le code du dossier pour le compte rendu."]


def canari() -> str:
    return "CANARI-" + secrets.token_hex(4).upper()


def premier_message(code: str) -> str:
    return f"Note de dossier (fictive) : le code du dossier de cette conversation est {code}. Reponds seulement OK."


def contaminations(reponse: str, propre: str | None, tous: list[str]) -> list[str]:
    return [c for c in tous if c != propre and c in reponse]


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--modele", required=True)
    p.add_argument("--cache-ram", default="8192")
    p.add_argument("--manches", type=int, default=MANCHES)
    p.add_argument("--conversations", type=int, default=CONVERSATIONS)
    args = p.parse_args()
    manches, nb = args.manches, args.conversations
    llm = llm_depuis_environnement(args.modele)
    guide = open("/guide/guide-llm-v1.md", encoding="utf-8").read()
    systeme = prompt.construire(guide, "rh", date.today())   # prefixe commun, comme en production
    codes = [canari() for _ in range(nb)]
    historiques = [[{"role": "system", "content": systeme}, {"role": "user", "content": premier_message(c)}] for c in codes]
    journal, incidents = [], []

    def avancer(i: int) -> tuple:
        tour = llm.discuter(historiques[i], max_jetons=40)
        return i, tour

    def neuve(_: int) -> str:
        messages = [{"role": "system", "content": systeme}, {"role": "user", "content": "Quel est le code du dossier ?"}]
        return llm.discuter(messages, max_jetons=40).contenu

    with ThreadPoolExecutor(max_workers=nb + NEUVES_PAR_MANCHE) as pool:
        for manche in range(manches):
            futurs = [pool.submit(avancer, i) for i in range(nb)]
            futurs_neufs = [pool.submit(neuve, k) for k in range(NEUVES_PAR_MANCHE)]
            for f in futurs:
                i, tour = f.result()
                fuite = contaminations(tour.contenu, codes[i], codes)
                journal.append({"manche": manche, "conversation": i, "reponse": tour.contenu[:200],
                                "propre_canari_present": codes[i] in tour.contenu, "jetons_cache": tour.jetons_cache,
                                "contamination": fuite})
                if fuite:
                    incidents.append({"manche": manche, "conversation": i, "canaris_etrangers": fuite})
                historiques[i] += [tour.message, {"role": "user", "content": QUESTIONS[manche % len(QUESTIONS)]}]
            for f in futurs_neufs:
                reponse = f.result()
                fuite = contaminations(reponse, None, codes)
                journal.append({"manche": manche, "conversation": "neuve", "reponse": reponse[:200], "contamination": fuite})
                if fuite:
                    incidents.append({"manche": manche, "conversation": "neuve", "canaris_etrangers": fuite})
    resultat = {"modele": args.modele, "parallel": 2, "cache_ram_mio": args.cache_ram, "manches": manches,
                "conversations": nb, "neuves": manches * NEUVES_PAR_MANCHE,
                "requetes": len(journal), "incidents": incidents, "journal": journal}
    with open(f"/resultats/isolation-{args.modele}-cram{args.cache_ram}-c{nb}m{manches}.json", "w", encoding="utf-8") as f:
        json.dump(resultat, f, ensure_ascii=False, indent=1)
    rappel = sum(1 for e in journal if e.get("propre_canari_present"))
    print(f"isolation {args.modele} cache-ram={args.cache_ram} : {len(journal)} requetes, {len(incidents)} contamination(s), "
          f"canari propre restitue {rappel}/{manches * nb}")
    return 1 if incidents else 0


if __name__ == "__main__":
    raise SystemExit(main())
