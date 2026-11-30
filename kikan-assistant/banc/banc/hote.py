# Kikan - banc d'essai de l'assistant (lot A0). Licence GPLv3 (voir LICENSE a la racine du depot).
"""Description de la machine (processeur et jeux d'instructions vus par le conteneur) et memoire de llama-server.

Le banc partage l'espace de processus de llama-server (pid: service:llm) : il lit son pic de memoire residente (VmHWM)."""
import os
import platform

DRAPEAUX = ("avx2", "fma", "f16c", "avx512f", "avx512bw", "avx512vl", "avx512_vnni", "avx512_bf16", "avx_vnni", "amx_tile",
            "amx_int8", "amx_bf16", "asimd", "asimddp", "i8mm", "sve", "sve2", "bf16")


def _cpuinfo() -> str:
    try:
        with open("/proc/cpuinfo", encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def decrire() -> dict:
    info = _cpuinfo()
    modele = next((ligne.split(":", 1)[1].strip() for ligne in info.splitlines() if ligne.startswith("model name")), "")
    drapeaux = set()
    for ligne in info.splitlines():
        if ligne.startswith(("flags", "Features")):
            drapeaux |= set(ligne.split(":", 1)[1].split())
    memoire = ""
    try:
        with open("/proc/meminfo", encoding="utf-8") as f:
            kio = int(next(ligne for ligne in f if ligne.startswith("MemTotal")).split()[1])
            memoire = f"{kio / 1048576:.1f} Go"
    except (OSError, StopIteration, ValueError):
        pass
    return {"hote_declare": os.environ.get("BANC_HOTE", ""), "processeur_vu": modele or platform.processor() or "inconnu",
            "architecture": platform.machine(), "fils_vus": os.cpu_count(), "memoire_vue": memoire,
            "jeux_instructions": [d for d in DRAPEAUX if d in drapeaux],
            "limites": {"cpus": os.environ.get("BANC_CPUS", ""), "memoire": os.environ.get("BANC_MEMOIRE", "")}}


def memoire_llama_server() -> dict:
    """Memoire residente actuelle et maximale (Mo) du processus llama-server, si visible."""
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open(f"/proc/{pid}/comm", encoding="utf-8") as f:
                if f.read().strip() != "llama-server":
                    continue
            with open(f"/proc/{pid}/status", encoding="utf-8") as f:
                valeurs = dict(ligne.split(":", 1) for ligne in f if ":" in ligne)
            return {cle: round(int(valeurs[cle].split()[0]) / 1024) for cle in ("VmRSS", "VmHWM") if cle in valeurs}
        except OSError:
            continue
    return {}


def version_serveur(llm) -> str:
    try:
        props = llm.proprietes()
        return str(props.get("build_info") or props.get("version") or "inconnue")
    except OSError:
        return "inconnue"
