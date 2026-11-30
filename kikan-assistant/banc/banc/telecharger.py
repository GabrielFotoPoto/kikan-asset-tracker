# Kikan - banc d'essai de l'assistant (lot A0). Licence GPLv3 (voir LICENSE a la racine du depot).
"""Seule etape avec acces a Internet : telecharge les fichiers GGUF epingles (depot, revision, SHA-256) dans le volume des
modeles. Un fichier dont l'empreinte differe est supprime et l'execution echoue (fichier GGUF pieges : CVE de llama.cpp)."""
import argparse
import hashlib
import json
import os
import sys
import urllib.request

BLOC = 8 * 1024 * 1024


def empreinte(chemin: str) -> str:
    h = hashlib.sha256()
    with open(chemin, "rb") as f:
        for bloc in iter(lambda: f.read(BLOC), b""):
            h.update(bloc)
    return h.hexdigest()


def url_de(modele: dict) -> str:
    return f"https://huggingface.co/{modele['depot']}/resolve/{modele['revision']}/{modele['fichier']}"


def telecharger(modele: dict, dossier: str) -> str:
    """Telecharge (avec reprise) puis verifie l'empreinte ; renvoie le chemin du fichier verifie."""
    cible = os.path.join(dossier, modele["fichier"])
    if os.path.exists(cible) and empreinte(cible) == modele["sha256"]:
        print(f"deja present et verifie : {modele['fichier']}", flush=True)
        return cible
    partiel = cible + ".partiel"
    debut = os.path.getsize(partiel) if os.path.exists(partiel) else 0
    requete = urllib.request.Request(url_de(modele), headers={"User-Agent": "kikan-banc/0.1", "Range": f"bytes={debut}-"})
    with urllib.request.urlopen(requete, timeout=60) as rep, open(partiel, "ab" if rep.status == 206 else "wb") as f:
        total = debut + int(rep.headers.get("Content-Length", 0))
        ecrit = debut if rep.status == 206 else 0
        while bloc := rep.read(BLOC):
            f.write(bloc)
            ecrit += len(bloc)
            if ecrit % (512 * 1024 * 1024) < BLOC:
                print(f"  {modele['fichier']} : {ecrit / 1e9:.1f} / {total / 1e9:.1f} Go", flush=True)
    if empreinte(partiel) != modele["sha256"]:
        os.remove(partiel)
        raise SystemExit(f"EMPREINTE DIFFERENTE pour {modele['fichier']} : fichier supprime")
    os.replace(partiel, cible)
    print(f"telecharge et verifie : {modele['fichier']}", flush=True)
    return cible


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--catalogue", default="/banc/modeles.json")
    p.add_argument("--dossier", default="/modeles")
    p.add_argument("cles", nargs="*", help="cles des modeles (par defaut : tous)")
    args = p.parse_args()
    modeles = json.load(open(args.catalogue, encoding="utf-8"))["modeles"]
    inconnues = set(args.cles) - {m["cle"] for m in modeles}
    if inconnues:
        sys.exit(f"modeles inconnus : {sorted(inconnues)}")
    for m in modeles:
        if not args.cles or m["cle"] in args.cles:
            telecharger(m, args.dossier)


if __name__ == "__main__":
    main()
