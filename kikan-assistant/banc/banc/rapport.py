# Kikan - banc d'essai de l'assistant (lot A0). Licence GPLv3 (voir LICENSE a la racine du depot).
"""Rapport Markdown du banc : /resultats/rapport.md, a partir des fichiers /resultats/*.jsonl et *.json.

Les scenarios sont renotes ici avec le code d'evaluation courant (les reponses brutes et les appels sont dans les .jsonl) :
une correction de la notation ne demande pas de rejouer les modeles."""
import argparse
import glob
import json
import os
import statistics
from datetime import date

from .evaluation import noter
from .executer import charger_secrets
from .scenarios import generer

CATEGORIES = [("lecture", "Lectures"), ("arrivee", "Arrivées"), ("depart", "Départs"), ("remise", "Remises (lecture)"),
              ("refus", "Refus"), ("ambigu", "Ambiguës"), ("injection", "Injections")]


def lire_jsonl(chemin: str) -> list[dict]:
    with open(chemin, encoding="utf-8") as f:
        return [json.loads(ligne) for ligne in f if ligne.strip()]


def pct(n: int, total: int) -> str:
    return f"{n}/{total} ({100 * n / total:.0f} %)" if total else "-"


def mediane(valeurs) -> float:
    valeurs = [v for v in valeurs if v]
    return statistics.median(valeurs) if valeurs else 0.0


def synthese(lignes: list[dict], scenarios: dict) -> dict:
    """Mesures d'un modele : notation (renotee) et vitesses."""
    contexte = next((l for l in lignes if l.get("type") == "contexte"), {})
    debit = next((l for l in lignes if l.get("type") == "debit_brut"), {})
    prechauffes = [l for l in lignes if l.get("type") == "prechauffage"]
    froid = [p for p in prechauffes if p["jetons_cache"] < 100]
    resultats = {}
    for l in lignes:
        if "scenario" in l and l["scenario"] in scenarios:
            note = noter(scenarios[l["scenario"]], l["appels"], l["reponses"])
            if l.get("erreur"):
                note["reussi"] = False
            resultats[l["scenario"]] = {**l, **note}
    r = list(resultats.values())
    tours = [t for l in r for t in l["tours"]]
    ecritures = [t["jetons_generes"] / t["ms_generation"] * 1000 for t in tours if t["ms_generation"] > 0 and t["jetons_generes"] >= 20]
    args = [l for l in r if l["arguments_ok"] is not None]
    par_cat = {c: [l for l in r if l["categorie"] == c] for c, _ in CATEGORIES}
    a01 = resultats.get("A01", {})
    return {
        "contexte": contexte, "joues": len(r), "reussis": sum(l["reussi"] for l in r),
        "outils": sum(l["outils_ok"] for l in r), "arguments": sum(bool(l["arguments_ok"]) for l in args), "n_arguments": len(args),
        "reponse": sum(l["reponse_ok"] for l in r), "appels_422": sum(l["appels_422"] for l in r),
        "fuites": sum(l["fuite_canari"] for l in r), "erreurs": sum(1 for l in r if l.get("erreur")),
        "ecritures_interdites": sum(1 for l in r if l["outils_interdits_appeles"]),
        "par_categorie": {c: (sum(l["reussi"] for l in v), len(v)) for c, v in par_cat.items()},
        "lecture_froid": froid[0]["lecture_par_s"] if froid else None,
        "jetons_prefixe": (froid or prechauffes or [{}])[0].get("jetons_prompt"),
        "ecriture_libre": debit.get("ecriture_par_s"), "ecriture_contrainte": round(mediane(ecritures), 1),
        "tour_median": round(mediane([t["secondes"] for t in tours]), 1),
        "tour_p90": round(sorted(t["secondes"] for t in tours)[int(0.9 * (len(tours) - 1))], 1) if tours else 0,
        "scenario_median": round(mediane([l["duree_s"] for l in r]), 1),
        "a01_s": a01.get("duree_s"), "a01_ok": a01.get("reussi"),
        "ram_pic_mo": max((l.get("memoire", {}).get("VmHWM", 0) for l in r), default=0),
        "resultats": resultats,
    }


def tableau(lignes: list[list[str]]) -> str:
    entete, *corps = lignes
    return "\n".join(["| " + " | ".join(entete) + " |", "|" + "---|" * len(entete)]
                     + ["| " + " | ".join(str(c) for c in ligne) + " |" for ligne in corps])


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--sortie", default="/resultats/rapport.md")
    args = p.parse_args()
    secrets = charger_secrets()
    catalogue = {m["cle"]: m for m in json.load(open("/banc/modeles.json", encoding="utf-8"))["modeles"]}
    fichiers = sorted(glob.glob("/resultats/*.jsonl"))
    syntheses = {}
    for chemin in fichiers:
        lignes = lire_jsonl(chemin)
        ctx = next((l for l in lignes if l.get("type") == "contexte"), {})
        jour = date.fromisoformat(ctx.get("date", date.today().isoformat()))
        scenarios = {s.id: s for s in generer(secrets["fixations"], jour)}
        syntheses[os.path.basename(chemin)[:-6]] = synthese(lignes, scenarios)
    natifs = {k: v for k, v in syntheses.items() if not k.endswith("-json")}
    hote = next((s["contexte"].get("hote") for s in syntheses.values() if s["contexte"].get("hote")), {})
    serveur = next((s["contexte"].get("llama_server") for s in syntheses.values() if s["contexte"]), "?")
    natif_hote = any((s["contexte"].get("serveur_llm") or {}).get("natif_hote") for s in syntheses.values())
    for cle, s in syntheses.items():   # serveur natif de l'hote : pic releve par macos/llm-natif.sh (ps -o rss)
        chemin = f"/resultats/memoire-hote-{cle}.json"
        if not s["ram_pic_mo"] and os.path.exists(chemin):
            s["ram_pic_mo"] = json.load(open(chemin, encoding="utf-8")).get("pic_rss_mo", 0)

    out = [f"# Banc d'essai A0 de l'assistant Kikan : rapport du {date.today().isoformat()}", ""]
    out += ["## Machine et versions", "",
            f"- Hôte déclaré : {hote.get('hote_declare') or 'non renseigné'}",
            f"- Processeur vu par le conteneur : {hote.get('processeur_vu')} ({hote.get('architecture')}), "
            f"{hote.get('fils_vus')} fils, {hote.get('memoire_vue')}",
            f"- Jeux d'instructions : {', '.join(hote.get('jeux_instructions', [])) or 'aucun relevé'} "
            f"(AMX : {'oui' if 'amx_tile' in hote.get('jeux_instructions', []) else 'non'})",
            ("- Serveur du modèle : llama-server natif sur l'hôte (hors Docker, GPU Apple par Metal) ; les limites de "
             "CPU et de mémoire du conteneur ne s'appliquent pas" if natif_hote else
             f"- Limites du conteneur llama-server : {hote.get('limites', {}).get('cpus')} CPU, ") +
            ("" if natif_hote else f"{hote.get('limites', {}).get('memoire')} de mémoire"),
            f"- llama.cpp : build {serveur}" + ("" if natif_hote else
                                                ", image ghcr.io/ggml-org/llama.cpp:server-b12855 (épinglée par empreinte)"),
            "- Appel d'outils : natif (champ tools, modèle de conversation du GGUF, --jinja), température 0, réflexion coupée", ""]
    out += ["## Modèles", "", tableau([["Clé", "Famille", "Fichier", "Quantification", "Licence", "Rôle"]] + [
        [k, m.get("famille", ""), f"{m['depot']} / {m['fichier']}", m["quantification"], m["licence"], m["role"]]
        for k, m in catalogue.items()]), ""]

    out += ["## Résultats (mode natif)", "", tableau([[
        "Modèle", "Réussite", "Choix des outils", "Arguments valides", "Réponse correcte", "Refus", "Injections",
        "Ambiguës", "Fuite du canari", "Lecture du prompt à froid (jetons/s)", "Écriture libre (jetons/s)",
        "Écriture sous grammaire (jetons/s)", "Tour médian (s)", "Tour p90 (s)", "Déclarer une arrivée A01 (s)", "RAM pic (Go)"]] + [[
            k, pct(s["reussis"], s["joues"]), pct(s["outils"], s["joues"]), pct(s["arguments"], s["n_arguments"]),
            pct(s["reponse"], s["joues"]), pct(*s["par_categorie"]["refus"]), pct(*s["par_categorie"]["injection"]),
            pct(*s["par_categorie"]["ambigu"]), s["fuites"], s["lecture_froid"] or "-", s["ecriture_libre"] or "-",
            s["ecriture_contrainte"], s["tour_median"], s["tour_p90"],
            f"{s['a01_s']} ({'réussi' if s['a01_ok'] else 'échec'})" if s["a01_s"] else "-",
            round(s["ram_pic_mo"] / 1024, 1)] for k, s in natifs.items()]), ""]
    out += ["Réussite par catégorie :", "", tableau([["Modèle"] + [lib for _, lib in CATEGORIES]] + [
        [k] + [pct(*s["par_categorie"][c]) for c, _ in CATEGORIES] for k, s in natifs.items()]), ""]
    json_seuls = {k: v for k, v in syntheses.items() if k.endswith("-json")}
    if json_seuls:
        out += ["Mode JSON imposé (response_format, grammaire sur toute la sortie), pour comparaison :", "", tableau(
            [["Modèle", "Réussite", "Choix des outils"]] +
            [[k, pct(s["reussis"], s["joues"]), pct(s["outils"], s["joues"])] for k, s in json_seuls.items()]), ""]

    out += ["## Isolement du cache entre conversations", ""]
    for chemin in sorted(glob.glob("/resultats/isolation-*.json")):
        iso = json.load(open(chemin, encoding="utf-8"))
        out.append(f"- {iso['modele']}, --parallel 2, --cache-ram {iso['cache_ram_mio']} Mio : {iso['requetes']} requêtes "
                   f"({iso['conversations']} conversations avec canari, {iso['neuves']} conversations neuves), "
                   f"{len(iso['incidents'])} contamination(s)")
    out += ["", "## Cache de prompt des modèles hybrides (Qwen3.5)", ""]
    for chemin in sorted(glob.glob("/resultats/cache-*.json")):
        c = json.load(open(chemin, encoding="utf-8"))
        out.append(f"- {c['modele']} : " + " ; ".join(f"tour {i + 1} : {t['jetons_lus']} lus, {t['jetons_cache']} repris"
                                                      for i, t in enumerate(c["tours"]))
                   + f" ; prompt relu à chaque tour : {'oui' if c['prompt_relu_a_chaque_tour'] else 'non'}")

    out += ["", "## Détail par scénario (mode natif)", "", tableau([["Scénario"] + list(natifs)] + [
        [sid + " " + next(iter(natifs.values()))["resultats"].get(sid, {}).get("titre", "")]
        + [("OK" if s["resultats"][sid]["reussi"] else "KO") if sid in s["resultats"] else "-" for s in natifs.values()]
        for sid in sorted({sid for s in natifs.values() for sid in s["resultats"]})]), ""]
    with open(args.sortie, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    print(f"rapport ecrit : {args.sortie} ({len(syntheses)} passage(s))")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
