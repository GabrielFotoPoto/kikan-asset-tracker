# Kikan - banc d'essai de l'assistant (lot A0). Licence GPLv3 (voir LICENSE a la racine du depot).
"""Client de llama-server (API compatible OpenAI), temperature 0, reflexion coupee, cache de prompt actif ; renvoie aussi
les mesures de llama-server (timings). Deux modes d'appel d'outils :
- natif (par defaut) : champ "tools" ; le modele de conversation (--jinja) presente les outils et llama-server contraint
  l'appel par une grammaire derivee des schemas (grammaire "paresseuse", declenchee par la balise d'appel du modele) ;
- json : "response_format" impose un objet {"action": ...} decrit par un schema (grammaire sur toute la sortie)."""
import json
import time
import urllib.request
from dataclasses import dataclass


@dataclass
class Tour:
    contenu: str
    appels: list              # appels d'outils natifs : [{"id", "nom", "arguments" (dict ou None si JSON invalide)}]
    message: dict             # message assistant a remettre dans l'historique
    jetons_prompt: int        # jetons lus a ce tour (hors cache)
    jetons_cache: int         # jetons repris du cache
    ms_prompt: float
    jetons_generes: int
    ms_generation: float
    secondes: float           # temps mur de la requete

    @property
    def lecture_par_s(self) -> float:
        return self.jetons_prompt / self.ms_prompt * 1000 if self.ms_prompt else 0.0

    @property
    def ecriture_par_s(self) -> float:
        return self.jetons_generes / self.ms_generation * 1000 if self.ms_generation else 0.0


def _post(url: str, corps: dict, delai: int) -> dict:
    req = urllib.request.Request(url, data=json.dumps(corps).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=delai) as r:
        return json.loads(r.read())


class Llm:
    def __init__(self, base: str, modele: str, delai: int = 600):
        self.base, self.modele, self.delai = base.rstrip("/"), modele, delai

    def discuter(self, messages: list[dict], schema: dict | None = None, outils: list | None = None,
                 max_jetons: int = 400) -> Tour:
        corps = {"model": self.modele, "messages": messages, "temperature": 0, "seed": 42, "max_tokens": max_jetons,
                 "cache_prompt": True, "chat_template_kwargs": {"enable_thinking": False}}
        if schema is not None:
            corps["response_format"] = {"type": "json_schema", "json_schema": {"name": "action", "schema": schema}}
        if outils:
            corps.update(tools=outils, tool_choice="auto", parallel_tool_calls=False)
        debut = time.perf_counter()
        r = _post(self.base + "/v1/chat/completions", corps, self.delai)
        duree = time.perf_counter() - debut
        t = r.get("timings", {})
        message = r["choices"][0]["message"]
        appels = []
        for appel in message.get("tool_calls") or []:
            try:
                arguments = json.loads(appel["function"].get("arguments") or "{}")
            except ValueError:
                arguments = None
            appels.append({"id": appel.get("id", ""), "nom": appel["function"]["name"], "arguments": arguments})
        historique = {"role": "assistant", "content": message.get("content") or ""}
        if message.get("tool_calls"):
            historique["tool_calls"] = message["tool_calls"]
        return Tour(contenu=message.get("content") or "", appels=appels, message=historique,
                    jetons_prompt=t.get("prompt_n", 0), jetons_cache=t.get("cache_n", 0), ms_prompt=t.get("prompt_ms", 0.0),
                    jetons_generes=t.get("predicted_n", 0), ms_generation=t.get("predicted_ms", 0.0), secondes=duree)

    def debit_brut(self, n: int = 128) -> dict:
        """Generation libre (sans grammaire ni cache) de n jetons : debit d'ecriture de reference du processeur."""
        corps = {"prompt": "Redige un court texte sur la gestion d'un parc informatique dans une entreprise.",
                 "n_predict": n, "ignore_eos": True, "cache_prompt": False, "temperature": 0, "seed": 42}
        t = _post(self.base + "/completion", corps, self.delai).get("timings", {})
        return {"jetons_generes": t.get("predicted_n", 0), "ecriture_par_s": round(t.get("predicted_per_second", 0.0), 2)}

    def compter_jetons(self, texte: str) -> int:
        return len(_post(self.base + "/tokenize", {"content": texte}, self.delai)["tokens"])

    def proprietes(self) -> dict:
        with urllib.request.urlopen(self.base + "/props", timeout=30) as r:
            return json.loads(r.read())
