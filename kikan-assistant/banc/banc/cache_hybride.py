# Kikan - banc d'essai de l'assistant (lot A0). Licence GPLv3 (voir LICENSE a la racine du depot).
"""Controle du cache de prompt d'une conversation sur plusieurs tours, sans outil.

Motif : l'etude ecartait Qwen3.5 (architecture hybride) car llama.cpp relisait tout le prompt a chaque tour sur processeur
(PR 22534, fermee sans fusion). Un modele dense ne relit que le nouveau message ; un modele touche par le defaut relit tout.
Resultat : /resultats/cache-<modele>.json (jetons lus et repris du cache, a chaque tour)."""
import argparse
import json
from datetime import date

from . import prompt
from .llm import llm_depuis_environnement

MESSAGES = ["Bonjour, tu m'entends ?", "Quels outils as-tu pour une arrivee ?", "Et pour un depart ?",
            "Merci, ce sera tout pour aujourd'hui."]


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--modele", required=True)
    args = p.parse_args()
    llm = llm_depuis_environnement(args.modele)
    guide = open("/guide/guide-llm-v1.md", encoding="utf-8").read()
    messages = [{"role": "system", "content": prompt.construire(guide, "rh", date.today(), mode="json")}]
    tours = []
    for texte in MESSAGES:
        messages.append({"role": "user", "content": texte})
        tour = llm.discuter(messages, max_jetons=60)
        messages.append({"role": "assistant", "content": tour.contenu})
        tours.append({"jetons_lus": tour.jetons_prompt, "jetons_cache": tour.jetons_cache, "ms_prompt": round(tour.ms_prompt),
                      "secondes": round(tour.secondes, 2)})
    relu = all(t["jetons_cache"] < t["jetons_lus"] for t in tours[1:])
    resultat = {"modele": args.modele, "tours": tours, "prompt_relu_a_chaque_tour": relu}
    with open(f"/resultats/cache-{args.modele}.json", "w", encoding="utf-8") as f:
        json.dump(resultat, f, ensure_ascii=False, indent=1)
    print(f"cache {args.modele} : " + " ; ".join(f"tour {i + 1} lus {t['jetons_lus']} repris {t['jetons_cache']}"
                                                 for i, t in enumerate(tours)) + f" ; relu a chaque tour : {relu}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
