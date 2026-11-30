# Kikan - banc d'essai de l'assistant (lot A0). Licence GPLv3 (voir LICENSE a la racine du depot).
"""Client d'un serveur de modele compatible OpenAI (llama-server par defaut), temperature 0, reflexion coupee, cache de
prompt actif ; renvoie aussi les mesures du serveur (timings de llama-server). Deux modes d'appel d'outils :
- natif (par defaut) : champ "tools" ; le modele de conversation (--jinja) presente les outils et llama-server contraint
  l'appel par une grammaire derivee des schemas (grammaire "paresseuse", declenchee par la balise d'appel du modele) ;
- json : "response_format" impose un objet {"action": ...} decrit par un schema (grammaire sur toute la sortie).

Le point d'acces est configurable (BANC_LLM_URL) : llama-server du conteneur "llm", ou un serveur natif de l'hote (macOS avec
Metal : llama-server de Homebrew, ou mlx_lm.server). Cle facultative (BANC_LLM_CLE, en-tete Authorization). Un serveur qui
ne fournit pas les timings de llama-server (mlx_lm.server) donne des debits estimes depuis "usage" et le temps mur."""
import json
import os
import time
import urllib.error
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
    timings_estimes: bool = False   # True : serveur sans timings (debits approximes par le temps mur)

    @property
    def lecture_par_s(self) -> float:
        return self.jetons_prompt / self.ms_prompt * 1000 if self.ms_prompt else 0.0

    @property
    def ecriture_par_s(self) -> float:
        return self.jetons_generes / self.ms_generation * 1000 if self.ms_generation else 0.0


class Llm:
    def __init__(self, base: str, modele: str, delai: int = 600, cle: str = "", nom_serveur: str = ""):
        self.base, self.modele, self.delai = base.rstrip("/"), modele, delai
        self.nom_serveur = nom_serveur or modele      # champ "model" des requetes (mlx_lm.server : chemin du modele)
        self.entetes = {"Content-Type": "application/json"}
        if cle:
            self.entetes["Authorization"] = "Bearer " + cle

    def _post(self, chemin: str, corps: dict) -> dict:
        req = urllib.request.Request(self.base + chemin, data=json.dumps(corps).encode(), method="POST", headers=self.entetes)
        with urllib.request.urlopen(req, timeout=self.delai) as r:
            return json.loads(r.read())

    def discuter(self, messages: list[dict], schema: dict | None = None, outils: list | None = None,
                 max_jetons: int = 400) -> Tour:
        corps = {"model": self.nom_serveur, "messages": messages, "temperature": 0, "seed": 42, "max_tokens": max_jetons,
                 "cache_prompt": True, "chat_template_kwargs": {"enable_thinking": False}}
        if schema is not None:
            corps["response_format"] = {"type": "json_schema", "json_schema": {"name": "action", "schema": schema}}
        if outils:
            corps.update(tools=outils, tool_choice="auto", parallel_tool_calls=False)
        debut = time.perf_counter()
        r = self._post("/v1/chat/completions", corps)
        duree = time.perf_counter() - debut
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
        t = r.get("timings")
        if t:
            mesures = dict(jetons_prompt=t.get("prompt_n", 0), jetons_cache=t.get("cache_n", 0), ms_prompt=t.get("prompt_ms", 0.0),
                           jetons_generes=t.get("predicted_n", 0), ms_generation=t.get("predicted_ms", 0.0))
        else:
            u = r.get("usage") or {}
            mesures = dict(jetons_prompt=u.get("prompt_tokens", 0), jetons_cache=0, ms_prompt=0.0,
                           jetons_generes=u.get("completion_tokens", 0), ms_generation=duree * 1000)
        return Tour(contenu=message.get("content") or "", appels=appels, message=historique, secondes=duree,
                    timings_estimes=not t, **mesures)

    def debit_brut(self, n: int = 128) -> dict:
        """Generation libre (sans grammaire ni cache) de n jetons : debit d'ecriture de reference (llama-server seulement)."""
        corps = {"prompt": "Redige un court texte sur la gestion d'un parc informatique dans une entreprise.",
                 "n_predict": n, "ignore_eos": True, "cache_prompt": False, "temperature": 0, "seed": 42}
        try:
            t = self._post("/completion", corps).get("timings", {})
        except (urllib.error.URLError, OSError, ValueError):
            return {"jetons_generes": 0, "ecriture_par_s": None, "remarque": "serveur sans /completion"}
        return {"jetons_generes": t.get("predicted_n", 0), "ecriture_par_s": round(t.get("predicted_per_second", 0.0), 2)}

    def compter_jetons(self, texte: str) -> int | None:
        try:
            return len(self._post("/tokenize", {"content": texte})["tokens"])
        except (urllib.error.URLError, OSError, ValueError, KeyError):
            return None

    def proprietes(self) -> dict:
        req = urllib.request.Request(self.base + "/props", headers=self.entetes)
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())


def llm_depuis_environnement(modele: str) -> Llm:
    """BANC_LLM_URL (obligatoire), BANC_LLM_CLE et BANC_LLM_NOM (facultatifs) : voir compose.yaml et README.md."""
    return Llm(os.environ["BANC_LLM_URL"], modele, cle=os.environ.get("BANC_LLM_CLE", ""),
               nom_serveur=os.environ.get("BANC_LLM_NOM", ""))
