# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google).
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

"""Premiere passe mecanique sur le diff d'une demande de fusion (PR).

Usage :
  python3 scripts/revue_mecanique.py [--base origin/main] [--cible HEAD]
  python3 scripts/revue_mecanique.py --diff-fichier chemin.diff

Bibliotheque standard Python seule, aucun appel reseau.
Code de retour :
  0 : aucun blocage (peut contenir des points a relire) ;
  1 : au moins un blocage detecte (tirets longs ou secrets evidents) ;
  2 : erreur d'invocation ou de lecture git.
"""
from __future__ import annotations

import argparse
import ast
from dataclasses import dataclass, field
import importlib.util
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys

EM_DASH = chr(0x2014)
EN_DASH = chr(0x2013)

SKIP_TIRETS = {"frontend/package-lock.json", "LICENSE"}
SKIP_SECRETS_FICHIERS = {"tests/hygiene_check.py", "scripts/revue_mecanique.py"}

# Motifs de secrets structures (bloquants partout, y compris en tests et docs).
MOTIFS_SECRETS_FORTS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("cle privee PEM", re.compile(r"-{5}BEGIN [A-Z ]*PRIVATE KEY-{5}")),
    ("cle privee age", re.compile(r"AGE-SECRET-" r"KEY-[A-Z0-9]{20,}")),
    ("jeton API Kikan", re.compile(r"\bkik_[A-Za-z0-9_-]{32,}\b")),
    ("jeton GitHub", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{20,})\b")),
    ("cle AWS", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("jeton Slack", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
)

RE_AUTH_HEADER = re.compile(
    r"""(?i)\bAuthorization["']?\s*[:=]\s*["']?(?:Bearer|Basic)\s+([A-Za-z0-9._+/=-]{16,})"""
)
RE_AFFECTATION_SECRET = re.compile(
    r"""(?i)\b(?:[a-z0-9_]*(?:password|passwd|secret_key|api_key|client_secret|smtp_password|bind_password|private_key))["']?\s*[:=]\s*["']([^"'\s]{12,})["']"""
)
PLACEHOLDERS_SECRETS = (
    "change-me", "changeme", "exemple", "example", "fictif", "dummy", "placeholder",
    "votre", "your", "xxx", "***", "test", "demo", "fake", "sample", "invalid",
    "remplacer", "secret-de-test", "mot-de-passe",
)

RE_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
RE_ENV_PY = re.compile(
    r"""(?:os\.environ\.get|os\.getenv|_?env(?:_int|_bool|_str|_float|_list)?)\(\s*["'](KIKAN_[A-Z0-9_]+)["']|os\.environ\[\s*["'](KIKAN_[A-Z0-9_]+)["']\s*\]"""
)
RE_ENV_SH = re.compile(r"\$\{?(KIKAN_[A-Z0-9_]+)\b")
RE_NOM_KIKAN = re.compile(r"\b(KIKAN_[A-Z0-9_]+)\b")

VARS_KIKAN_IGNOREES_PREFIXES = ("KIKAN_TEST_", "KIKAN_A11Y_", "KIKAN_E2E_")
VARS_KIKAN_IGNOREES_EXACTES = {
    "KIKAN_PREFIX", "KIKAN_BASE_URL", "KIKAN_VERSION", "KIKAN_API_PORT",
    "KIKAN_CA_DIR", "KIKAN_HTTP_PORT",
}

RE_ROUTE_FASTAPI = re.compile(
    r"""^\s*@(?:router|app)\.(get|post|put|patch|delete|api_route)\(\s*["']([^"']*)["']"""
)
ROUTES_PUBLIQUES_EXEMPTEES = {
    "/health", "/branding", "/branding/icone",
    "/auth/login", "/auth/forgot", "/auth/reset",
    "/auth/sso/login", "/auth/sso/callback", "/auth/sso/exchange",
    "/login", "/forgot", "/reset", "/sso/login", "/sso/callback", "/sso/exchange",
}
GARDES_ACCES = (
    "require_roles", "require_roles_or_404", "writer_guard",
    "get_current_account", "demandeur_dep", "api_auth", "ApiAuth",
    "scope_dep", "exiger_droit", "exiger_session",
)
RE_DEPENDS_AUTRE_QUE_SESSION = re.compile(r"Depends\(\s*(?!get_session\b)[A-Za-z_][A-Za-z0-9_.]*")
RE_ROUTER_DEPENDENCIES = re.compile(r"APIRouter\([\s\S]{0,400}?dependencies\s*=\s*\[[^\]]*Depends\(")

RE_VERROU = re.compile(r"\b(?:with_for_update|pg_(?:try_)?advisory_(?:xact_)?lock(?:_shared)?)\b")
RE_EMAIL = re.compile(r"(?<![A-Za-z0-9._%+-/])([A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+))")
RE_API_V1_VERSION = re.compile(r"""^\s*API_V1_VERSION\s*=\s*["'][^"']+["']""")
RE_OPENAPI_VERSION = re.compile(r'^\s*"version"\s*:\s*"[^"]+"')

# Motifs de chemins classes T2 (sensibles).
T2_PREFIXES_APP = (
    "backend/app/auth", "backend/app/routers/auth",
    "backend/app/confirmations", "backend/app/confirmation_regles", "backend/app/routers/confirmations",
    "backend/app/ordre_verrous", "backend/app/depot_verrou",
    "backend/app/proxies_confiance", "backend/app/journal_securise",
    "backend/app/audit_chaine", "backend/app/audit.py",
    "backend/app/netguard", "backend/app/rgpd", "backend/app/routers/rgpd", "backend/app/purge",
    "backend/app/scope", "backend/app/apitoken", "backend/app/signing",
    "backend/app/sso", "backend/app/ldap_auth",
    "backend/app/jeton_session", "backend/app/jetons_",
)
T2_CONTRAT_V1 = {
    "backend/app/routers/api_v1.py",
    "backend/app/openapi_v1.py",
    "docs/api/openapi-v1.json",
    "docs/api/couverture-v1.yml",
    "scripts/contrat_api_v1.py",
    "scripts/export_openapi_v1.py",
}
T0_RACINE_MD = {
    "AGENTS.md", "CLAUDE.md", "README.md", "CHANGELOG.md",
    "CONTRIBUTING.md", "SPEC.md", "LICENSE",
}


@dataclass
class FichierDiff:
    """Modifications extraites du diff unifie pour un fichier."""

    chemin: str
    statut: str = "modifie"
    ajouts: list[tuple[int, str]] = field(default_factory=list)
    suppressions: list[str] = field(default_factory=list)


@dataclass
class Constat:
    """Un signalement produit par la premiere passe mecanique."""

    controle: str
    gravite: str  # "BLOCAGE" ou "A_RELIRE"
    fichier: str
    ligne: int | None
    message: str


@dataclass
class RapportRevue:
    """Resultat agrege de la premiere passe mecanique."""

    niveau_risque: str
    motifs_risque: list[str]
    fichiers_touches: list[str]
    constats: list[Constat]

    @property
    def blocages(self) -> list[Constat]:
        return [c for c in self.constats if c.gravite == "BLOCAGE"]

    @property
    def a_relire(self) -> list[Constat]:
        return [c for c in self.constats if c.gravite != "BLOCAGE"]


def analyser_diff_unifie(texte_diff: str) -> list[FichierDiff]:
    """Parse un diff unifie git en une liste de FichierDiff."""
    fichiers: list[FichierDiff] = []
    courant: FichierDiff | None = None
    ligne_courante = 0
    en_tete = False  # vrai entre "diff --git" et le premier "@@" : seuls ces lignes decrivent le fichier

    for brut in texte_diff.splitlines():
        if brut.startswith("diff --git "):
            if courant is not None:
                fichiers.append(courant)
            # Format usuel : diff --git a/chemin b/chemin (ou guillemets).
            morceaux = brut.split(" ")
            chemin_b = morceaux[-1].strip('"')
            if chemin_b.startswith("b/"):
                chemin_b = chemin_b[2:]
            courant = FichierDiff(chemin=chemin_b)
            ligne_courante = 0
            en_tete = True
            continue

        if courant is None:
            continue

        if en_tete and brut.startswith("new file mode "):
            courant.statut = "ajoute"
        elif en_tete and brut.startswith("deleted file mode "):
            courant.statut = "supprime"
        elif en_tete and brut.startswith("+++ "):
            cible = brut[4:].strip().strip('"')
            if cible == "/dev/null":
                courant.statut = "supprime"
            elif cible.startswith("b/"):
                courant.chemin = cible[2:]
        elif en_tete and brut.startswith("--- "):
            continue
        elif brut.startswith("@@ "):
            en_tete = False
            m = RE_HUNK.match(brut)
            if m:
                ligne_courante = int(m.group(1))
        elif brut.startswith("+"):
            courant.ajouts.append((ligne_courante, brut[1:]))
            ligne_courante += 1
        elif brut.startswith("-"):
            courant.suppressions.append(brut[1:])
        elif brut.startswith(" "):
            ligne_courante += 1

    if courant is not None:
        fichiers.append(courant)
    return fichiers


def _est_placeholder_secret(valeur: str) -> bool:
    bas = valeur.lower()
    if any(ch in valeur for ch in ("$", "{", "}", "<", ">", "%(")):
        return True
    if any(mot in bas for mot in PLACEHOLDERS_SECRETS):
        return True
    # Valeur composee d'un ou deux caracteres repetes (ex. "aaaaaaaaaaaa").
    if len(set(bas)) <= 3:
        return True
    return False


def _est_fichier_test(chemin: str) -> bool:
    return chemin.startswith(("tests/", "backend/tests/")) or chemin.endswith(".test.js")


def _est_fichier_doc(chemin: str) -> bool:
    return chemin.endswith((".md", ".txt", ".example")) or chemin.startswith("docs/")


def controler_tirets_longs(fichiers: list[FichierDiff]) -> list[Constat]:
    """(a) Bloque tout tiret cadratin (U+2014) ou demi-cadratin (U+2013) ajoute."""
    constats: list[Constat] = []
    for f in fichiers:
        if f.statut == "supprime" or f.chemin in SKIP_TIRETS:
            continue
        for num, ligne in f.ajouts:
            if EM_DASH in ligne or EN_DASH in ligne:
                type_tiret = "cadratin (U+2014)" if EM_DASH in ligne else "demi-cadratin (U+2013)"
                constats.append(Constat(
                    controle="(a) tirets-longs",
                    gravite="BLOCAGE",
                    fichier=f.chemin,
                    ligne=num,
                    message=f"Tiret {type_tiret} ajoute : remplacer par le trait d'union '-'.",
                ))
    return constats


def controler_secrets(fichiers: list[FichierDiff]) -> list[Constat]:
    """(b) Bloque les motifs de secrets evidents ajoutes dans le diff."""
    constats: list[Constat] = []
    for f in fichiers:
        if f.statut == "supprime" or f.chemin in SKIP_SECRETS_FICHIERS:
            continue
        est_test = _est_fichier_test(f.chemin)
        est_doc = _est_fichier_doc(f.chemin)
        for num, ligne in f.ajouts:
            trouve = False
            for libelle, rx in MOTIFS_SECRETS_FORTS:
                if rx.search(ligne):
                    constats.append(Constat(
                        controle="(b) secrets",
                        gravite="BLOCAGE",
                        fichier=f.chemin,
                        ligne=num,
                        message=f"Motif de secret detecte ({libelle}).",
                    ))
                    trouve = True
                    break
            if trouve:
                continue

            m_auth = RE_AUTH_HEADER.search(ligne)
            if m_auth:
                val = m_auth.group(1)
                if not _est_placeholder_secret(val):
                    constats.append(Constat(
                        controle="(b) secrets",
                        gravite="BLOCAGE",
                        fichier=f.chemin,
                        ligne=num,
                        message="En-tete Authorization avec jeton en dur detecte.",
                    ))
                    continue

            if est_test or est_doc:
                continue
            stripped = ligne.lstrip()
            if stripped.startswith(("#", "//", "/*", "*")):
                continue
            m_aff = RE_AFFECTATION_SECRET.search(ligne)
            if m_aff:
                val = m_aff.group(1)
                if not _est_placeholder_secret(val) and "/" not in val and not val.startswith("KIKAN_"):
                    constats.append(Constat(
                        controle="(b) secrets",
                        gravite="BLOCAGE",
                        fichier=f.chemin,
                        ligne=num,
                        message="Secret ou mot de passe en dur suspect dans le code.",
                    ))
    return constats


def _collecter_vars_documentees(racine: Path | None, fichiers: list[FichierDiff]) -> set[str]:
    connues: set[str] = set()
    if racine is not None:
        cibles: list[Path] = []
        for nom in (".env.example", "README.md", "SECURITY.md"):
            p = racine / nom
            if p.is_file():
                cibles.append(p)
        docs_dir = racine / "docs"
        if docs_dir.is_dir():
            cibles.extend(docs_dir.rglob("*.md"))
        for p in cibles:
            try:
                connues.update(RE_NOM_KIKAN.findall(p.read_text(encoding="utf-8", errors="ignore")))
            except OSError:
                continue
    # Prendre aussi en compte les variables ajoutees dans .env.example ou la doc dans cette meme PR.
    for f in fichiers:
        if f.chemin == ".env.example" or _est_fichier_doc(f.chemin):
            for _, ligne in f.ajouts:
                connues.update(RE_NOM_KIKAN.findall(ligne))
    return connues


def _est_var_kikan_ignoree(nom: str) -> bool:
    return nom in VARS_KIKAN_IGNOREES_EXACTES or nom.startswith(VARS_KIKAN_IGNOREES_PREFIXES)


def controler_variables_kikan(
    fichiers: list[FichierDiff],
    racine: Path | None = None,
    vars_connues: set[str] | None = None,
) -> list[Constat]:
    """(c) Signale toute variable KIKAN_* lue dans le code mais absente de .env.example et de la doc."""
    connues = set(vars_connues) if vars_connues is not None else _collecter_vars_documentees(racine, fichiers)
    # Completer avec les ajouts doc/.env.example du diff meme si vars_connues a ete injecte en test.
    if vars_connues is not None:
        for f in fichiers:
            if f.chemin == ".env.example" or _est_fichier_doc(f.chemin):
                for _, ligne in f.ajouts:
                    connues.update(RE_NOM_KIKAN.findall(ligne))

    constats: list[Constat] = []
    deja_signalees: set[tuple[str, str]] = set()
    prefixes_code = ("backend/app/", "frontend/src/", "backup/", "converter/", "scripts/")

    for f in fichiers:
        if f.statut == "supprime" or f.chemin == "scripts/revue_mecanique.py":
            continue
        if not f.chemin.startswith(prefixes_code) and not f.chemin.startswith("docker-compose"):
            continue
        est_py = f.chemin.endswith(".py")
        for num, ligne in f.ajouts:
            if ligne.lstrip().startswith("#"):
                continue
            trouvees: list[str] = []
            if est_py:
                for m in RE_ENV_PY.finditer(ligne):
                    trouvees.append(m.group(1) or m.group(2))
            else:
                trouvees.extend(RE_ENV_SH.findall(ligne))
            for var in trouvees:
                if _est_var_kikan_ignoree(var) or var in connues:
                    continue
                cle = (f.chemin, var)
                if cle in deja_signalees:
                    continue
                deja_signalees.add(cle)
                constats.append(Constat(
                    controle="(c) variables-env",
                    gravite="A_RELIRE",
                    fichier=f.chemin,
                    ligne=num,
                    message=f"Variable `{var}` lue dans le code mais absente de `.env.example` et de la documentation.",
                ))
    return constats


def _lire_lignes_fichier(racine: Path | None, chemin: str) -> list[str] | None:
    if racine is None:
        return None
    p = racine / chemin
    if not p.is_file():
        return None
    try:
        return p.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return None


def _contient_garde_acces(texte: str) -> bool:
    if any(g in texte for g in GARDES_ACCES):
        return True
    return RE_DEPENDS_AUTRE_QUE_SESSION.search(texte) is not None


def controler_routes_fastapi(fichiers: list[FichierDiff], racine: Path | None = None) -> list[Constat]:
    """(d) Signale les nouvelles routes FastAPI sans garde d'acces visible ou sans fichier de test touche."""
    constats: list[Constat] = []
    routes_non_publiques: list[tuple[str, int, str]] = []

    for f in fichiers:
        if f.statut == "supprime":
            continue
        if not (f.chemin.startswith("backend/app/") and f.chemin.endswith(".py")):
            continue

        lignes_disque = _lire_lignes_fichier(racine, f.chemin)
        texte_complet = "\n".join(lignes_disque) if lignes_disque is not None else "\n".join(l for _, l in f.ajouts)
        routeur_protege = RE_ROUTER_DEPENDENCIES.search(texte_complet) is not None

        for idx, (num, ligne) in enumerate(f.ajouts):
            m = RE_ROUTE_FASTAPI.match(ligne)
            if not m:
                continue
            methode = m.group(1).upper()
            chemin_route = m.group(2)
            if chemin_route in ROUTES_PUBLIQUES_EXEMPTEES:
                continue
            routes_non_publiques.append((f.chemin, num, f"{methode} {chemin_route}"))
            if routeur_protege:
                continue

            # Extraire le decorateur + signature (jusqu'a 25 lignes apres le decorateur).
            if lignes_disque is not None and 1 <= num <= len(lignes_disque):
                extrait = "\n".join(lignes_disque[num - 1 : min(len(lignes_disque), num + 25)])
            else:
                extrait = "\n".join(l for _, l in f.ajouts[idx : idx + 25])

            if not _contient_garde_acces(extrait):
                constats.append(Constat(
                    controle="(d) routes-fastapi",
                    gravite="A_RELIRE",
                    fichier=f.chemin,
                    ligne=num,
                    message=f"Nouvelle route `{methode} {chemin_route}` sans garde d'acces visible : verifier controle de role et perimetre.",
                ))

    if routes_non_publiques:
        tests_touches = any(_est_fichier_test(f.chemin) and f.statut != "supprime" for f in fichiers)
        if not tests_touches:
            premier_f, premiere_l, premiere_r = routes_non_publiques[0]
            nb = len(routes_non_publiques)
            constats.append(Constat(
                controle="(d) routes-fastapi",
                gravite="A_RELIRE",
                fichier=premier_f,
                ligne=premiere_l,
                message=(
                    f"{nb} nouvelle(s) route(s) FastAPI (ex. `{premiere_r}`) sans fichier de test ajoute/modifie "
                    "dans la PR (ex. `tests/security_check.py`)."
                ),
            ))
    return constats


def controler_verrous(fichiers: list[FichierDiff], racine: Path | None = None) -> list[Constat]:
    """(e) Signale toute prise de verrou SQL ajoutee hors backend/app/ordre_verrous.py."""
    constats: list[Constat] = []
    for f in fichiers:
        if f.statut == "supprime" or f.chemin == "backend/app/ordre_verrous.py":
            continue
        if not (f.chemin.startswith("backend/app/") and f.chemin.endswith(".py")):
            continue
        lignes_disque = _lire_lignes_fichier(racine, f.chemin)
        texte = "\n".join(lignes_disque) if lignes_disque is not None else "\n".join(l for _, l in f.ajouts)
        importe_ordre = "ordre_verrous" in texte
        for num, ligne in f.ajouts:
            stripped = ligne.lstrip()
            if stripped.startswith("#"):
                continue
            # Ignorer un appel qui figure uniquement dans un commentaire ou entre backticks (docstring).
            code_seul = re.sub(r"`[^`]*`", "", ligne.split("#", 1)[0])
            m = RE_VERROU.search(code_seul)
            if m:
                note_import = (
                    "fichier lie a `ordre_verrous.py`" if importe_ordre
                    else "sans reference a `ordre_verrous.py`"
                )
                constats.append(Constat(
                    controle="(e) ordre-verrous",
                    gravite="A_RELIRE",
                    fichier=f.chemin,
                    ligne=num,
                    message=(
                        f"Prise de verrou `{m.group(0)}` ({note_import}) : "
                        "verifier la hierarchie des 8 rangs (`backend/app/ordre_verrous.py`, `SECURITY.md`)."
                    ),
                ))
    return constats


def _charger_assembler_changelog():
    script = Path(__file__).resolve().parent / "assembler_changelog.py"
    spec = importlib.util.spec_from_file_location("kikan_assembler_changelog", script)
    if spec is None or spec.loader is None:
        return None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def controler_changelog_et_contrat(
    fichiers: list[FichierDiff],
    racine: Path | None = None,
) -> list[Constat]:
    """(f) Controle les fragments changelog/, l'entree CHANGELOG sur modif backend/app/, et la version /v1."""
    constats: list[Constat] = []
    chemins = {f.chemin for f in fichiers}
    backend_touche = [f for f in fichiers if f.chemin.startswith("backend/app/")]

    mod_cl = _charger_assembler_changelog()
    fragment_valide_present = False
    for f in fichiers:
        if f.statut == "supprime" or not f.chemin.startswith("changelog/"):
            continue
        if mod_cl is None:
            continue
        err_chemin = mod_cl.valider_chemin_changelog(f.chemin)
        if err_chemin is not None:
            constats.append(Constat(
                controle="(f) changelog-contrat",
                gravite="BLOCAGE",
                fichier=f.chemin,
                ligne=None,
                message=err_chemin,
            ))
            continue
        nom = PurePosixPath(f.chemin).name
        if f.chemin.startswith("changelog/non-publie/") and not nom.startswith("."):
            contenu: str | None = None
            if racine is not None and (racine / f.chemin).is_file():
                try:
                    contenu = (racine / f.chemin).read_bytes().decode("utf-8")
                except (OSError, UnicodeDecodeError) as exc:
                    constats.append(Constat(
                        controle="(f) changelog-contrat",
                        gravite="BLOCAGE",
                        fichier=f.chemin,
                        ligne=None,
                        message=f"Fragment '{nom}' illisible ou UTF-8 invalide : {exc}",
                    ))
                    continue
            else:
                contenu = "\n".join(ligne for _, ligne in f.ajouts)
            _, errs = mod_cl.valider_contenu_fragment(nom, contenu)
            if errs:
                for err in errs:
                    constats.append(Constat(
                        controle="(f) changelog-contrat",
                        gravite="BLOCAGE",
                        fichier=f.chemin,
                        ligne=None,
                        message=err,
                    ))
            else:
                fragment_valide_present = True

    if backend_touche and "CHANGELOG.md" not in chemins and not fragment_valide_present:
        constats.append(Constat(
            controle="(f) changelog-contrat",
            gravite="A_RELIRE",
            fichier=backend_touche[0].chemin,
            ligne=None,
            message=(
                "Modification dans `backend/app/` sans entree ajoutee dans "
                "`changelog/non-publie/<sujet>.md` (ou `CHANGELOG.md`)."
            ),
        ))

    version_v1_changee = False
    openapi_modifie = False
    nouvelle_route_v1: tuple[int, str] | None = None

    for f in fichiers:
        if f.chemin == "backend/app/routers/api_v1.py":
            for num, ligne in f.ajouts:
                if RE_API_V1_VERSION.match(ligne):
                    version_v1_changee = True
                if nouvelle_route_v1 is None:
                    m = RE_ROUTE_FASTAPI.match(ligne)
                    if m:
                        nouvelle_route_v1 = (num, f"{m.group(1).upper()} {m.group(2)}")
        elif f.chemin == "docs/api/openapi-v1.json":
            openapi_modifie = True
            for _, ligne in f.ajouts:
                if RE_OPENAPI_VERSION.match(ligne):
                    version_v1_changee = True

    if (openapi_modifie or nouvelle_route_v1 is not None) and not version_v1_changee:
        cible = "docs/api/openapi-v1.json" if openapi_modifie else "backend/app/routers/api_v1.py"
        num_l = None if openapi_modifie else nouvelle_route_v1[0]
        constats.append(Constat(
            controle="(f) changelog-contrat",
            gravite="A_RELIRE",
            fichier=cible,
            ligne=num_l,
            message="Changement du contrat `/v1` sans mise a jour visible de `API_V1_VERSION` / `openapi-v1.json` (`version`).",
        ))
    return constats


def _downgrade_est_effectif_ast(source: str) -> bool | None:
    """Retourne True si downgrade() a une implementation reelle, False sinon, None si AST invalide."""
    try:
        arbre = ast.parse(source)
    except SyntaxError:
        return None
    for noeud in arbre.body:
        if isinstance(noeud, ast.FunctionDef) and noeud.name == "downgrade":
            instructions = []
            for stmt in noeud.body:
                if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant):
                    if isinstance(stmt.value.value, str) or stmt.value.value is Ellipsis:
                        continue
                if isinstance(stmt, ast.Pass):
                    continue
                if isinstance(stmt, ast.Raise):
                    exc = stmt.exc
                    nom_exc = ""
                    if isinstance(exc, ast.Call) and isinstance(exc.func, ast.Name):
                        nom_exc = exc.func.id
                    elif isinstance(exc, ast.Name):
                        nom_exc = exc.id
                    if nom_exc == "NotImplementedError":
                        continue
                instructions.append(stmt)
            return len(instructions) > 0
    return False


def _downgrade_est_effectif_diff(lignes_ajoutees: list[tuple[int, str]]) -> bool:
    for idx, (_, ligne) in enumerate(lignes_ajoutees):
        if re.match(r"^\s*def\s+downgrade\s*\(", ligne):
            indent_def = len(ligne) - len(ligne.lstrip())
            for _, suivante in lignes_ajoutees[idx + 1 :]:
                s = suivante.strip()
                if not s or s.startswith("#"):
                    continue
                indent_suiv = len(suivante) - len(suivante.lstrip())
                if indent_suiv <= indent_def:
                    break
                if s in ("pass", "...") or s.startswith(('"""', "'''", "raise NotImplementedError")):
                    continue
                return True
            return False
    return False


def controler_migrations_alembic(fichiers: list[FichierDiff], racine: Path | None = None) -> list[Constat]:
    """(g) Signale toute migration Alembic sans fonction downgrade() effective."""
    constats: list[Constat] = []
    for f in fichiers:
        if f.statut == "supprime":
            continue
        if not (f.chemin.startswith("backend/migrations/versions/") and f.chemin.endswith(".py")):
            continue
        if PurePosixPath(f.chemin).name == "__init__.py":
            continue

        lignes_disque = _lire_lignes_fichier(racine, f.chemin)
        ok: bool | None = None
        if lignes_disque is not None:
            ok = _downgrade_est_effectif_ast("\n".join(lignes_disque))
        if ok is None:
            ok = _downgrade_est_effectif_diff(f.ajouts)

        if not ok:
            constats.append(Constat(
                controle="(g) migration-alembic",
                gravite="A_RELIRE",
                fichier=f.chemin,
                ligne=None,
                message="Migration Alembic sans fonction `downgrade()` effective : verifier la reversibilite.",
            ))
    return constats


def _domaine_email_fictif(domaine: str) -> bool:
    d = domaine.lower().rstrip(".")
    return d in ("exemple.test", "users.noreply.github.com") or d.endswith((".test", ".invalid"))


def controler_emails_tests_captures(fichiers: list[FichierDiff]) -> list[Constat]:
    """(h) Signale toute adresse e-mail hors domaines fictifs (.test, .invalid) dans tests/captures."""
    constats: list[Constat] = []
    for f in fichiers:
        if f.statut == "supprime":
            continue
        est_cible = (
            f.chemin.startswith(("tests/", "backend/tests/", "docs/captures/"))
            or f.chemin == "scripts/demo_data.py"
        )
        if not est_cible or f.chemin == "tests/revue_mecanique_check.py":
            continue
        for num, ligne in f.ajouts:
            for m in RE_EMAIL.finditer(ligne):
                domaine = m.group(2)
                if _domaine_email_fictif(domaine):
                    continue
                constats.append(Constat(
                    controle="(h) emails-fictifs",
                    gravite="A_RELIRE",
                    fichier=f.chemin,
                    ligne=num,
                    # Le domaine seul est cite : la sortie va dans des journaux de CI lisibles par tous.
                    message=f"Adresse e-mail potentiellement reelle (domaine `{domaine}`) : utiliser `@exemple.test`.",
                ))
    return constats


def _est_chemin_t2(chemin: str) -> bool:
    if chemin == "SECURITY.md":
        return True
    if chemin in T2_CONTRAT_V1:
        return True
    if chemin.startswith("backend/migrations/"):
        return True
    return any(chemin.startswith(pref) for pref in T2_PREFIXES_APP)


def _est_chemin_t0(chemin: str) -> bool:
    if _est_chemin_t2(chemin):
        return False
    if chemin in T0_RACINE_MD:
        return True
    if chemin.startswith(("tests/e2e/captures/", "tests/e2e/README")):
        return True  # outillage de captures et sa documentation : aucune assertion de securite
    return chemin.startswith(("docs/", "changelog/", ".github/", ".claude/"))


def classer_niveau_risque(fichiers: list[FichierDiff]) -> tuple[str, list[str]]:
    """(i) Propose le classement T0 / T1 / T2 selon les fichiers touches."""
    chemins = [f.chemin for f in fichiers]
    if not chemins:
        return "T0", ["Aucun fichier modifie"]

    declencheurs_t2 = [c for c in chemins if _est_chemin_t2(c)]
    if declencheurs_t2:
        return "T2", declencheurs_t2

    non_t0 = [c for c in chemins if not _est_chemin_t0(c)]
    if not non_t0:
        return "T0", chemins[:5]

    return "T1", non_t0[:5]


def analyser_pr(
    texte_diff: str,
    racine: Path | None = None,
    vars_connues: set[str] | None = None,
) -> RapportRevue:
    """Execute l'ensemble des controles (a) a (i) sur un diff unifie."""
    fichiers = analyser_diff_unifie(texte_diff)
    niveau, motifs = classer_niveau_risque(fichiers)
    constats: list[Constat] = []
    constats.extend(controler_tirets_longs(fichiers))
    constats.extend(controler_secrets(fichiers))
    constats.extend(controler_variables_kikan(fichiers, racine=racine, vars_connues=vars_connues))
    constats.extend(controler_routes_fastapi(fichiers, racine=racine))
    constats.extend(controler_verrous(fichiers, racine=racine))
    constats.extend(controler_changelog_et_contrat(fichiers, racine=racine))
    constats.extend(controler_migrations_alembic(fichiers, racine=racine))
    constats.extend(controler_emails_tests_captures(fichiers))
    return RapportRevue(
        niveau_risque=niveau,
        motifs_risque=motifs,
        fichiers_touches=[f.chemin for f in fichiers],
        constats=constats,
    )


def _exigence_niveau(niveau: str) -> str:
    if niveau == "T0":
        return "CI verte + verification rapide (docs/captures/CI seuls)."
    if niveau == "T2":
        return "relecture complete, suite complete en local sur pile jetable et second avis independant."
    return "CI verte + relecture du diff + tests cibles."


def formater_markdown(rapport: RapportRevue, base: str = "") -> str:
    """Produit le compte rendu Markdown lisible (terminal et GITHUB_STEP_SUMMARY)."""
    lignes = ["## Premiere passe mecanique", ""]
    if base:
        lignes.append(f"- **Base comparee** : `{base}`")
    lignes.append(f"- **Fichiers touches** : {len(rapport.fichiers_touches)}")
    lignes.append(
        f"- **Niveau de risque propose (i)** : **`{rapport.niveau_risque}`** - {_exigence_niveau(rapport.niveau_risque)}"
    )
    if rapport.motifs_risque:
        apercu = ", ".join(f"`{m}`" for m in rapport.motifs_risque[:6])
        if len(rapport.motifs_risque) > 6:
            apercu += f" (+{len(rapport.motifs_risque) - 6})"
        lignes.append(f"- **Declencheurs** : {apercu}")
    lignes.append(
        f"- **Bilan** : **{len(rapport.blocages)} blocage(s)**, **{len(rapport.a_relire)} point(s) a relire**"
    )
    lignes.append("")

    if rapport.blocages:
        lignes.append("### Blocages (code de retour 1)")
        lignes.append("")
        for c in rapport.blocages:
            loc = f"`{c.fichier}:{c.ligne}`" if c.ligne else f"`{c.fichier}`"
            lignes.append(f"- **{c.controle}** - {loc} : {c.message}")
        lignes.append("")

    if rapport.a_relire:
        lignes.append("### Points a relire (non bloquants)")
        lignes.append("")
        for c in rapport.a_relire:
            loc = f"`{c.fichier}:{c.ligne}`" if c.ligne else f"`{c.fichier}`"
            lignes.append(f"- **{c.controle}** - {loc} : {c.message}")
        lignes.append("")

    if not rapport.blocages and not rapport.a_relire:
        lignes.append("Aucun probleme releve par la premiere passe mecanique.")
        lignes.append("")

    return "\n".join(lignes)


def _obtenir_diff_git(racine: Path, base: str, cible: str) -> str:
    cmd = ["git", "diff", "--unified=0", "--no-color", f"{base}...{cible}"]
    res = subprocess.run(cmd, cwd=racine, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or f"Echec de {' '.join(cmd)}")
    return res.stdout


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Premiere passe mecanique sur le diff d'une PR Kikan.")
    parser.add_argument("--base", default="origin/main", help="Reference git de base (defaut : origin/main)")
    parser.add_argument("--cible", default="HEAD", help="Reference git cible (defaut : HEAD)")
    parser.add_argument("--racine", default=".", help="Racine du depot (defaut : repertoire courant)")
    parser.add_argument("--diff-fichier", default="", help="Lire le diff unifie depuis un fichier au lieu de git")
    parser.add_argument("--sortie-md", default="", help="Ecrire aussi le rapport Markdown dans ce fichier")
    args = parser.parse_args(argv)

    racine = Path(args.racine).resolve()
    try:
        if args.diff_fichier:
            texte_diff = Path(args.diff_fichier).read_text(encoding="utf-8", errors="replace")
            etiquette_base = args.diff_fichier
        else:
            texte_diff = _obtenir_diff_git(racine, args.base, args.cible)
            etiquette_base = f"{args.base}...{args.cible}"
    except (OSError, RuntimeError) as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        return 2

    rapport = analyser_pr(texte_diff, racine=racine)
    md = formater_markdown(rapport, base=etiquette_base)
    print(md)
    if args.sortie_md:
        Path(args.sortie_md).write_text(md, encoding="utf-8")
    return 1 if rapport.blocages else 0


if __name__ == "__main__":
    sys.exit(main())
