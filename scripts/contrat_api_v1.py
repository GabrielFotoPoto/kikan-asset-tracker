# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Claude, Anthropic).
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

"""Garde du contrat /v1 : compare l'OpenAPI de la base (main) et celle de la demande de fusion avec oasdiff.

Regles (version du contrat = info.version, semver) :
- rupture (oasdiff breaking, niveau ERR) sans montee de la version majeure : echec ;
- tout autre changement de l'API (oasdiff changelog : ajout, avertissement) sans montee de la version mineure : echec ;
- version qui recule : echec ; base sans contrat (premiere publication) : accepte.

Usage :
  python scripts/contrat_api_v1.py BASE.json REVISION.json   (BASE absent ou vide = premiere publication)
  python scripts/contrat_api_v1.py --auto-test docs/api/openapi-v1.json

oasdiff (Apache-2.0, https://github.com/oasdiff/oasdiff) tourne dans son image Docker officielle, figee par empreinte.
"""
import copy
import json
import re
import shutil
import subprocess  # nosec B404 - appel de docker avec une liste d'arguments fixes, sans shell
import sys
import tempfile
from pathlib import Path

OASDIFF_IMAGE = "tufin/oasdiff@sha256:004bef22058ace818b61f0eb2f05efb89fc6a3882f68bf4db0b6a86f40723fe0"  # v1.39.0
NIVEAU_RUPTURE = 3

# Liste blanche des changements de description OpenAPI sans effet sur les clients HTTP.
# Chaque entree cible un changement exact (id, operation, path, text) et doit etre justifiee :
# - fastapi 0.165.2 (#627) : ajoute "format": "binary" sur le champ multipart "file" de
#   POST /v1/tickets/{reference}/pieces-jointes (deja type "string" + contentMediaType
#   "application/octet-stream"). Aucun changement sur le fil HTTP ni pour les clients.
CHANGEMENTS_SANS_EFFET_CLIENT = frozenset({
    (
        "request-property-type-changed",
        "POST",
        "/v1/tickets/{reference}/pieces-jointes",
        "the `file` request property `format` changed from `none` to `binary`",
    ),
})


def est_changement_sans_effet_client(changement: dict) -> bool:
    cle = (
        changement.get("id", ""),
        changement.get("operation", ""),
        changement.get("path", ""),
        changement.get("text", ""),
    )
    return cle in CHANGEMENTS_SANS_EFFET_CLIENT


def version(doc: dict) -> tuple[int, int, int]:
    texte = str(doc.get("info", {}).get("version", ""))
    m = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", texte)
    if not m:
        raise ValueError(f"info.version invalide : {texte!r} (attendu MAJEUR.MINEUR.CORRECTIF)")
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def oasdiff(commande: str, base: dict, revision: dict) -> list[dict]:
    """Changements signales par oasdiff (commande breaking ou changelog) entre deux documents."""
    dossier = Path(tempfile.mkdtemp(prefix="kikan-contrat-"))
    try:
        (dossier / "base.json").write_text(json.dumps(base), encoding="utf-8")
        (dossier / "revision.json").write_text(json.dumps(revision), encoding="utf-8")
        res = subprocess.run(  # nosec B603 B607 - arguments fixes, image figee par empreinte
            ["docker", "run", "--rm", "--network", "none", "-v", f"{dossier.resolve()}:/specs:ro", "-w", "/specs",
             OASDIFF_IMAGE, commande, "base.json", "revision.json", "--format", "json"],
            capture_output=True, text=True, check=False)
    finally:
        shutil.rmtree(dossier, ignore_errors=True)
    if res.returncode != 0:
        raise RuntimeError(f"oasdiff {commande} a echoue ({res.returncode}) : {res.stderr.strip()[:500]}")
    return json.loads(res.stdout or "[]") or []


def verifier(base: dict | None, revision: dict) -> tuple[bool, str]:
    """(accepte, explication) pour le passage de la base a la revision."""
    v_rev = version(revision)
    if base is None:
        return True, f"premiere publication du contrat (version {'.'.join(map(str, v_rev))})"
    v_base = version(base)
    texte_v = f"{'.'.join(map(str, v_base))} -> {'.'.join(map(str, v_rev))}"
    if v_rev < v_base:
        return False, f"la version du contrat recule ({texte_v})"
    ruptures = [
        c for c in oasdiff("breaking", base, revision)
        if c.get("level") == NIVEAU_RUPTURE and not est_changement_sans_effet_client(c)
    ]
    # Section info (version, titre, description) : ce n'est pas l'API ; la montee de version y figure elle-meme.
    changements = [
        c for c in oasdiff("changelog", base, revision)
        if c.get("section") != "info" and not est_changement_sans_effet_client(c)
    ]
    if ruptures and v_rev[0] <= v_base[0]:
        details = "; ".join(f"{c.get('operation', '')} {c.get('path', '')} : {c.get('text', '')}" for c in ruptures[:5])
        return False, f"rupture du contrat sans montee de la version majeure ({texte_v}) : {details}"
    if changements and v_rev[:2] == v_base[:2]:
        details = "; ".join(f"{c.get('operation', '')} {c.get('path', '')} : {c.get('text', '')}" for c in changements[:5])
        return False, f"changement du contrat sans montee de la version mineure ({texte_v}) : {details}"
    return True, f"contrat compatible ({texte_v}, {len(ruptures)} rupture(s), {len(changements)} changement(s))"


def _avec_version(doc: dict, nouvelle: str) -> dict:
    out = copy.deepcopy(doc)
    out["info"]["version"] = nouvelle
    return out


def auto_test(chemin: str) -> int:
    """Verifie la garde sur des copies fabriquees du document : chaque cas doit donner la decision attendue."""
    doc = json.loads(Path(chemin).read_text(encoding="utf-8"))
    majeur, mineur, correctif = version(doc)
    v_majeure, v_mineure = f"{majeur + 1}.0.0", f"{majeur}.{mineur + 1}.0"
    rupture = copy.deepcopy(doc)
    me = rupture["components"]["schemas"]["MeOut"]
    del me["properties"]["api_version"]
    me["required"].remove("api_version")
    ajout = copy.deepcopy(doc)
    ajout["components"]["schemas"]["MeOut"]["properties"]["zz_champ_fictif"] = {"type": "string"}
    documentation = _avec_version(doc, f"{majeur}.{mineur}.{correctif + 1}")
    documentation["info"]["description"] += " (precision)"
    schema_pj = "Body_upload_ticket_attachment_v1_v1_tickets__reference__pieces_jointes_post"
    base_sans_format = copy.deepcopy(doc)
    base_sans_format["components"]["schemas"][schema_pj]["properties"]["file"].pop("format", None)
    format_binary = copy.deepcopy(base_sans_format)
    format_binary["components"]["schemas"][schema_pj]["properties"]["file"]["format"] = "binary"
    autre_format = copy.deepcopy(base_sans_format)
    autre_format["components"]["schemas"][schema_pj]["properties"]["file"]["format"] = "uuid"
    format_et_rupture = copy.deepcopy(format_binary)
    me_fr = format_et_rupture["components"]["schemas"]["MeOut"]
    del me_fr["properties"]["api_version"]
    me_fr["required"].remove("api_version")
    cas = [
        ("document identique", doc, doc, True),
        ("documentation seule, version corrective", doc, documentation, True),
        ("format binary ajoute sur piece jointe, meme version", base_sans_format, format_binary, True),
        ("autre format ajoute sur piece jointe, meme version", base_sans_format, autre_format, False),
        ("format binary + champ requis retire, meme version", base_sans_format, format_et_rupture, False),
        ("champ de sortie retire, meme version", doc, rupture, False),
        ("champ de sortie retire, version mineure seulement", doc, _avec_version(rupture, v_mineure), False),
        ("champ de sortie retire, version majeure", doc, _avec_version(rupture, v_majeure), True),
        ("champ de sortie ajoute, meme version", doc, ajout, False),
        ("champ de sortie ajoute, version mineure", doc, _avec_version(ajout, v_mineure), True),
        ("version qui recule", _avec_version(doc, v_mineure), doc, False),
        ("premiere publication (base sans contrat)", None, doc, True),
    ]
    echecs = 0
    for nom, base, revision, attendu in cas:
        accepte, explication = verifier(base, revision)
        ok = accepte == attendu
        echecs += not ok
        print(f"{'PASS' if ok else 'FAIL'}  garde du contrat : {nom} -> {'accepte' if accepte else 'refuse'} ({explication[:160]})")
    print(f"\nECHECS: {echecs}")
    return 1 if echecs else 0


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] == "--auto-test":
        return auto_test(argv[1])
    if len(argv) != 2:
        print(__doc__)
        return 2
    chemin_base = Path(argv[0])
    base = None
    if chemin_base.is_file() and chemin_base.read_text(encoding="utf-8").strip():
        base = json.loads(chemin_base.read_text(encoding="utf-8"))
    revision = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    accepte, explication = verifier(base, revision)
    print(("OK  " if accepte else "ECHEC  ") + explication)
    return 0 if accepte else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
