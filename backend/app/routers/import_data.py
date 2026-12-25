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

"""Import CSV (reprise de l'existant) : simulation, import, modeles. L'import ne fait que CREER."""
import hashlib
import os
from datetime import datetime

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile
from sqlmodel import Session, select
from starlette.concurrency import run_in_threadpool

from ..audit import ATTENTE_LOT_SEC, audit, sceller, trace, traces_reportees
from ..auth import get_current_account, require_roles, writer_guard
from ..csv_io import ecrire_csv
from ..asset_catalog import AssetCatalog
from ..catalogs import canonical_service, canonical_type
from ..db import get_session
from .. import acces_service, import_undo, integration, xlsx_io
from ..hierarchie_entites import motif_parent_invalide
from ..importer import aligner_entetes, as_bool, as_date, as_str, read_csv, refus_creation_entite, refus_entite
from ..models import (
    Account,
    Application,
    Asset,
    AssetStatus,
    Assignment,
    AssignmentAsset,
    EmployeeStatus,
    Entite,
    ImportLot,
    User,
    UserApplication,
)
from ..resultats import CREE
from ..scope import Scope, scope_dep

router = APIRouter(
    prefix="/import", tags=["import"],
    dependencies=[Depends(writer_guard("informatique"))],
)

MAX_IMPORT_BYTES = int(os.environ.get("KIKAN_MAX_IMPORT_MB", "5")) * 1024 * 1024
MAX_IMPORT_ROWS = int(os.environ.get("KIKAN_MAX_IMPORT_ROWS", "20000"))
MAX_DETAILS = 1000  # lignes detaillees renvoyees (les compteurs restent exacts)


def col(nom: str, obligatoire: bool, aide: str) -> dict:
    return {"nom": nom, "obligatoire": obligatoire, "aide": aide}


# Source de verite des fichiers d'import : colonnes, aide affichee dans l'interface, modeles telechargeables.
SPECS: dict[str, dict] = {
    "entites": {
        "ordre": 1, "titre": "Entités / filiales",
        "description": "Les filiales et entités du groupe. Une entité dont le code existe déjà est ignorée. L'entité "
                       "parente doit exister (déjà enregistrée ou plus haut dans le fichier) et ne pas créer de boucle.",
        "colonnes": [
            col("code", True, "Code unique de l'entité (ex. FILIALE-A)"),
            col("nom", True, "Nom affiché"),
            col("code_parent", False, "Code de l'entité parente (vide pour la racine)"),
            col("actif", False, "oui ou non (oui par défaut)"),
        ],
        "exemples": [["GROUPE", "Groupe Exemple", "", "oui"], ["SIEGE", "Groupe Exemple (siège)", "GROUPE", "oui"]],
    },
    "applications": {
        "ordre": 2, "titre": "Applications",
        "description": "Le catalogue des applications. Une application déjà présente (même nom, même entité) est ignorée.",
        "colonnes": [
            col("nom", True, "Nom de l'application"),
            col("description", False, "Description libre"),
            col("code_entite", False, "Code de l'entité concernée (vide = toutes)"),
            col("actif", False, "oui ou non (oui par défaut)"),
        ],
        "exemples": [["ERP Gestion", "ERP de gestion", "GROUPE", "oui"], ["Messagerie", "Microsoft 365", "GROUPE", "oui"]],
    },
    "utilisateurs": {
        "ordre": 3, "titre": "Salariés",
        "description": "Les salariés. Un salarié dont le matricule ou l'e-mail existe déjà est ignoré. Les entités doivent exister.",
        "colonnes": [
            col("matricule", False, "Matricule unique (recommandé : sert de lien avec les autres fichiers)"),
            col("nom", True, "Nom"),
            col("prenom", True, "Prénom"),
            col("email", False, "Adresse e-mail"),
            col("code_entite", False, "Code de l'entité (doit exister)"),
            col("service", False, "Service ou département"),
            col("date_arrivee", False, "Date AAAA-MM-JJ"),
            col("statut", False, "actif, sorti ou en_depart (actif par défaut)"),
        ],
        "exemples": [
            ["E001", "Durand", "Claude", "claude.durand@exemple.fr", "SIEGE", "Comptabilité", "2026-09-01", "actif"],
            ["E002", "Martin", "Dominique", "dominique.martin@exemple.fr", "FILIALE-A", "Logistique", "2026-10-15", "actif"],
        ],
    },
    "materiel": {
        "ordre": 4, "titre": "Matériel",
        "description": "Les actifs. Un numéro de série déjà présent est signalé en erreur.",
        "colonnes": [
            col("identifiant_interne", False, "Identifiant interne unique (sert aux affectations)"),
            col("type", False, "PC portable, Smartphone, ..."),
            col("marque", False, "Marque"),
            col("modele", False, "Modèle"),
            col("numero_serie", False, "Numéro de série (unique)"),
            col("date_achat", False, "Date AAAA-MM-JJ"),
            col("fin_garantie", False, "Date AAAA-MM-JJ"),
            col("echeance_renouvellement", False, "Date AAAA-MM-JJ"),
            col("statut", False, "stock, affecté, rendu... (stock par défaut)"),
            col("code_entite", False, "Code de l'entité (doit exister)"),
            col("notes", False, "Notes libres"),
        ],
        "exemples": [
            ["PC-0001", "PC portable", "Dell", "Latitude 5550", "SN-DELL-0001", "2025-06-10", "2028-06-10", "2029-06-10", "stock", "SIEGE", ""],
            ["PC-0002", "PC portable", "Lenovo", "ThinkPad T14", "SN-LEN-0002", "2026-02-20", "2029-02-20", "2030-02-20", "stock", "FILIALE-A", ""],
        ],
    },
    "affectations": {
        "ordre": 5, "titre": "Affectations (qui détient quoi)",
        "description": "Un salarié reçoit tous ses actifs en une affectation. Salariés et actifs doivent exister, l'actif ne doit pas déjà être affecté.",
        "colonnes": [
            col("matricule_utilisateur", True, "Matricule du salarié (doit exister)"),
            col("identifiant_interne_actif", True, "Identifiant interne de l'actif (doit exister)"),
            col("date_remise", False, "Date AAAA-MM-JJ"),
        ],
        "exemples": [["E001", "PC-0001", "2026-09-01"], ["E001", "TEL-0001", "2026-09-01"]],
    },
    "acces_applicatifs": {
        "ordre": 6, "titre": "Accès applicatifs",
        "description": "Les accès par salarié. Un accès déjà présent (même salarié, même application) est ignoré.",
        "colonnes": [
            col("matricule_utilisateur", True, "Matricule du salarié (doit exister)"),
            col("application", True, "Nom de l'application (doit exister)"),
            col("acces", False, "oui ou non (oui par défaut)"),
            col("note", False, "Précision libre (ex. profil, droits)"),
        ],
        "exemples": [["E001", "ERP Gestion", "oui", "Utilisateur standard"], ["E001", "Messagerie", "oui", ""]],
    },
}
KINDS = list(SPECS)


class Report:
    def __init__(self, kind: str, dry_run: bool):
        self.kind = kind
        self.dry_run = dry_run
        self.total = 0
        self.imported = 0
        self.skipped = 0
        self.errors: list[dict] = []
        self.errors_total = 0
        self.lignes: list[dict] = []
        self.extra: dict = {}
        self.acces_crees: list = []   # changements a tracer (acces_regles.Changement), jamais dans la reponse
        self.sans_attente = False   # clic /v1 : la ligne Confirmation est deja verrouillee
        self.statuts_avant: dict[str, str] | None = None   # import d'affectations : statuts des actifs avant remise

    def _line(self, ligne: int, action: str, message: str):
        if len(self.lignes) < MAX_DETAILS:
            self.lignes.append({"ligne": ligne, "action": action, "message": message})

    def error(self, ligne: int, message: str):
        self.errors_total += 1
        if len(self.errors) < MAX_DETAILS:
            self.errors.append({"ligne": ligne, "message": message})

    def created(self, ligne: int, message: str):
        self._line(ligne, "creer", message)

    def skip(self, ligne: int, message: str):
        self.skipped += 1
        self._line(ligne, "ignorer", message)

    def remap(self, numbers: list[int]) -> None:
        """Remet les numeros de ligne du classeur (les lignes vides ignorees decalent la numerotation)."""
        def real(i: int) -> int:
            return numbers[i - 2] if 0 <= i - 2 < len(numbers) else i
        for e in self.errors:
            e["ligne"] = real(e["ligne"])
        for l in self.lignes:
            l["ligne"] = real(l["ligne"])

    def dict(self):
        return {
            "kind": self.kind,
            "dry_run": self.dry_run,
            "total": self.total,
            "imported": self.imported,
            "skipped": self.skipped,
            "errors": self.errors,
            "errors_total": self.errors_total,
            "lignes": self.lignes,
            "tronque": self.errors_total > len(self.errors) or (self.imported + self.skipped) > len(self.lignes),
            **self.extra,
        }


def _formula_row(rep: "Report", i: int, row: dict) -> bool:
    """Ligne dont une cellule est une formule sans valeur enregistree : jamais importee."""
    cols = row.get("__formule")
    if not cols:
        return False
    rep.error(i, f"formule sans valeur enregistrée (colonne : {cols}) : ouvrez le classeur dans Excel, "
                 "enregistrez-le puis déposez-le de nouveau")
    return True


def _entite_map(session: Session) -> dict[str, int]:
    return {e.code: e.id for e in session.exec(select(Entite)).all()}


def _entite_ligne(rep: "Report", i: int, row: dict, emap: dict[str, int], scope: Scope) -> tuple[bool, int | None]:
    """(ligne acceptee, id de l'entite) : une entite inconnue ou hors du perimetre du compte met la ligne en erreur."""
    code = as_str(row.get("code_entite"))
    entite_id = emap.get(code) if code else None
    motif = refus_entite(scope, code, entite_id)
    if motif:
        rep.error(i, motif)
        return False, None
    return True, entite_id


# Chaque import recoit la portee du compte (defense en profondeur : seul l'informatique importe, et sa portee est toujours
# globale). L'entite parente suit la regle de la creation a l'ecran ; les lignes deja ajoutees sont visibles (autoflush).
def _import_entites(rows, session, rep, scope):
    existing = set(_entite_map(session).keys())

    def par_code(code: str) -> Entite | None:
        return session.exec(select(Entite).where(Entite.code == code)).first()

    motif_portee = refus_creation_entite(scope)
    for i, row in enumerate(rows, start=2):
        rep.total += 1
        if motif_portee:
            rep.error(i, motif_portee)
            continue
        if _formula_row(rep, i, row):
            continue
        code = as_str(row.get("code"))
        nom = as_str(row.get("nom"))
        if not code or not nom:
            rep.error(i, "code et nom obligatoires")
            continue
        if code in existing:
            rep.skip(i, f"entité déjà présente : {code}")
            continue
        code_parent = as_str(row.get("code_parent"))
        motif = motif_parent_invalide(code, code_parent, None, par_code)
        if motif:
            rep.error(i, motif)
            continue
        obj = Entite(code=code, nom=nom, code_parent=code_parent, actif=as_bool(row.get("actif")))
        session.add(obj)
        existing.add(code)
        rep.imported += 1
        rep.created(i, f"{code} - {nom}")


def _import_applications(rows, session, rep, scope):
    emap = _entite_map(session)
    existing = {((a.nom or "").lower(), a.entite_id) for a in session.exec(select(Application)).all()}
    for i, row in enumerate(rows, start=2):
        rep.total += 1
        if _formula_row(rep, i, row):
            continue
        nom = as_str(row.get("nom"))
        if not nom:
            rep.error(i, "nom obligatoire")
            continue
        ok, entite_id = _entite_ligne(rep, i, row, emap, scope)
        if not ok:
            continue
        if (nom.lower(), entite_id) in existing:
            rep.skip(i, f"application déjà présente : {nom}")
            continue
        session.add(Application(nom=nom, description=as_str(row.get("description")),
                                entite_id=entite_id, actif=as_bool(row.get("actif"))))
        existing.add((nom.lower(), entite_id))
        rep.imported += 1
        rep.created(i, nom)


def _import_utilisateurs(rows, session, rep, scope):
    integration.verrouiller_identifiants(session, rows)   # avant de lire les valeurs deja prises
    emap = _entite_map(session)
    existing_mat, existing_email = set(), set()
    for mat, email in session.exec(select(User.matricule, User.email)).all():
        if mat:
            existing_mat.add(mat)
        if email:
            existing_email.add(email.lower())
    for i, row in enumerate(rows, start=2):
        rep.total += 1
        if _formula_row(rep, i, row):
            continue
        nom, prenom = as_str(row.get("nom")), as_str(row.get("prenom"))
        if not nom or not prenom:
            rep.error(i, "nom et prénom obligatoires")
            continue
        matricule = as_str(row.get("matricule"))
        if matricule and matricule in existing_mat:
            rep.skip(i, f"matricule déjà présent : {matricule}")
            continue
        email = as_str(row.get("email"))
        if email and email.lower() in existing_email:
            rep.skip(i, f"e-mail déjà présent : {email}")
            continue
        ok, entite_id = _entite_ligne(rep, i, row, emap, scope)
        if not ok:
            continue
        try:
            statut = EmployeeStatus(as_str(row.get("statut")) or "actif")
        except ValueError:
            rep.error(i, f"statut invalide: {row.get('statut')}")
            continue
        try:
            date_arr = as_date(row.get("date_arrivee"))
        except ValueError:
            rep.error(i, "date_arrivee invalide (attendu AAAA-MM-JJ)")
            continue
        session.add(User(matricule=matricule, nom=nom, prenom=prenom, entite_id=entite_id,
                         email=email, service=canonical_service(session, as_str(row.get("service"))),
                         statut=statut, date_arrivee=date_arr))
        if matricule:
            existing_mat.add(matricule)
        if email:
            existing_email.add(email.lower())
        rep.imported += 1
        rep.created(i, f"{prenom} {nom}" + (f" ({matricule})" if matricule else ""))


def _import_materiel(rows, session, rep, scope):
    emap = _entite_map(session)
    existing_sn = {a.numero_serie for a in session.exec(select(Asset)).all() if a.numero_serie}
    existing_id = {a.identifiant_interne for a in session.exec(select(Asset)).all() if a.identifiant_interne}
    catalog = AssetCatalog(session)  # un seul instantane pour tout le fichier : les variantes se rejoignent
    for i, row in enumerate(rows, start=2):
        rep.total += 1
        if _formula_row(rep, i, row):
            continue
        sn = as_str(row.get("numero_serie"))
        ident = as_str(row.get("identifiant_interne"))
        if sn and sn in existing_sn:
            rep.error(i, f"numéro de série déjà présent: {sn}")
            continue
        if ident and ident in existing_id:
            rep.error(i, f"identifiant interne déjà présent: {ident}")
            continue
        ok, entite_id = _entite_ligne(rep, i, row, emap, scope)
        if not ok:
            continue
        try:
            statut = AssetStatus(as_str(row.get("statut")) or "stock")
            d_achat = as_date(row.get("date_achat"))
            d_gar = as_date(row.get("fin_garantie"))
            d_ren = as_date(row.get("echeance_renouvellement"))
        except ValueError as exc:
            rep.error(i, f"valeur invalide: {exc}")
            continue
        marque = catalog.canon_marque(as_str(row.get("marque")))
        modele = catalog.canon_modele(marque, as_str(row.get("modele")))
        session.add(Asset(
            identifiant_interne=as_str(row.get("identifiant_interne")),
            type=canonical_type(session, as_str(row.get("type"))), marque=marque,
            modele=modele, numero_serie=sn,
            date_achat=d_achat, fin_garantie=d_gar, echeance_renouvellement=d_ren,
            statut=statut, entite_id=entite_id, notes=as_str(row.get("notes")),
            source="import",
        ))
        if sn:
            existing_sn.add(sn)
        if ident:
            existing_id.add(ident)
        rep.imported += 1
        rep.created(i, " ".join(x for x in (as_str(row.get("type")), as_str(row.get("marque")),
                                            as_str(row.get("modele")), sn) if x))


def _import_affectations(rows, session, rep, scope):
    # Hors du perimetre du compte, un salarie ou un actif est "inconnu", comme un element inexistant.
    fiches = scope.users(select(User))
    materiels = scope.where(select(Asset), Asset.entite_id)
    if not rep.dry_run:
        # Salaries puis materiels du fichier, chacun par identifiant et avant de les lire (app/ordre_verrous.py) : une remise, une
        # suppression ou une reforme attend, et l'import voit ce qu'elles ont ecrit.
        matricules, idents = ({v for row in rows if (v := as_str(row.get(colonne))) and "\x00" not in v}
                              for colonne in ("matricule_utilisateur", "identifiant_interne_actif"))
        fiches, materiels = (
            stmt.where(colonne.in_(valeurs)).order_by(cle).with_for_update(key_share=True, nowait=rep.sans_attente)
            .execution_options(populate_existing=True)
            for stmt, colonne, valeurs, cle in ((fiches, User.matricule, matricules, User.id),
                                                (materiels, Asset.identifiant_interne, idents, Asset.id)))
    users = {u.matricule: u for u in session.exec(fiches).all() if u.matricule}
    assets = {a.identifiant_interne: a for a in session.exec(materiels).all() if a.identifiant_interne}
    rep.statuts_avant = {str(a.id): a.statut.value for a in assets.values()}   # lus sous verrou : l'annulation les remet
    # Regroupe par salarie : une affectation par salarie avec tous ses actifs.
    groupes: dict[str, dict] = {}
    seen: set[str] = set()
    for i, row in enumerate(rows, start=2):
        rep.total += 1
        if _formula_row(rep, i, row):
            continue
        mat = as_str(row.get("matricule_utilisateur"))
        ident = as_str(row.get("identifiant_interne_actif"))
        if not mat or not ident:
            rep.error(i, "matricule_utilisateur et identifiant_interne_actif obligatoires")
            continue
        if mat not in users:
            rep.error(i, f"salarié inconnu: {mat}")
            continue
        if ident not in assets:
            rep.error(i, f"actif inconnu: {ident}")
            continue
        asset = assets[ident]
        if asset.statut == AssetStatus.affecte or ident in seen:
            rep.error(i, f"actif déjà affecté: {ident}")
            continue
        try:
            d = as_date(row.get("date_remise"))
        except ValueError:
            rep.error(i, "date_remise invalide")
            continue
        seen.add(ident)
        g = groupes.setdefault(mat, {"user": users[mat], "assets": [], "date": None, "lignes": []})
        g["assets"].append(asset)
        g["lignes"].append((i, ident))
        if d and (g["date"] is None or d < g["date"]):
            g["date"] = d

    for mat, g in groupes.items():
        when = datetime.combine(g["date"], datetime.min.time()) if g["date"] else datetime.utcnow()
        assignment = Assignment(user_id=g["user"].id, date_remise=when,
                                statut="en_cours", cree_par="import")
        session.add(assignment)
        session.flush()  # pour obtenir l'id sans commit
        for asset in g["assets"]:
            asset.statut = AssetStatus.affecte
            session.add(asset)
            session.add(AssignmentAsset(assignment_id=assignment.id, asset_id=asset.id))
            rep.imported += 1
        for ligne, ident in g["lignes"]:
            rep.created(ligne, f"{ident} remis à {mat}")


def _import_acces(rows, session, rep, scope):
    stmt = scope.users(select(User))   # hors perimetre : inconnu
    if not rep.dry_run:
        # Salaries du fichier verrouilles par identifiant (app/ordre_verrous.py), avant de lire leurs acces : sinon les lignes
        # inserees les prendraient dans l'ordre du fichier. Mode "no key" : une creation de ticket ou de remise n'attend pas.
        matricules = {m for row in rows if (m := as_str(row.get("matricule_utilisateur"))) and "\x00" not in m}   # NUL : inconnu
        stmt = (stmt.where(User.matricule.in_(matricules)).order_by(User.id)
                .with_for_update(key_share=True, nowait=rep.sans_attente).execution_options(populate_existing=True))
    users = {u.matricule: u for u in session.exec(stmt).all() if u.matricule}
    # Catalogue commun (sans entite) et applications des entites du perimetre, comme la liste des applications.
    apps = {a.nom: a for a in session.exec(select(Application)).all() if a.entite_id is None or scope.allows(a.entite_id)}
    existing = {(x.user_id, x.application_id) for x in session.exec(select(UserApplication)).all()}
    for i, row in enumerate(rows, start=2):
        rep.total += 1
        if _formula_row(rep, i, row):
            continue
        mat = as_str(row.get("matricule_utilisateur"))
        app_nom = as_str(row.get("application"))
        if not mat or not app_nom:
            rep.error(i, "matricule_utilisateur et application obligatoires")
            continue
        if mat not in users:
            rep.error(i, f"salarié inconnu: {mat}")
            continue
        if app_nom not in apps:
            rep.error(i, f"application inconnue: {app_nom}")
            continue
        key = (users[mat].id, apps[app_nom].id)
        if key in existing:
            rep.skip(i, f"accès déjà présent : {mat} / {app_nom}")
            continue
        accorde, note = as_bool(row.get("acces")), as_str(row.get("note"))
        session.add(UserApplication(user_id=key[0], application_id=key[1], acces=accorde, note=note, attribue_par="import"))
        rep.acces_crees.append((*key, None, (accorde, note)))
        existing.add(key)
        rep.imported += 1
        rep.created(i, f"{mat} / {app_nom}")


HANDLERS = {
    "entites": _import_entites,
    "applications": _import_applications,
    "utilisateurs": _import_utilisateurs,
    "materiel": _import_materiel,
    "affectations": _import_affectations,
    "acces_applicatifs": _import_acces,
}


@router.get("/specs", dependencies=[Depends(require_roles("informatique"))])
def import_specs():
    """Description des fichiers d'import (ordre conseille, colonnes, aide)."""
    return [{"kind": k, **v} for k, v in sorted(SPECS.items(), key=lambda kv: kv[1]["ordre"])]


def _choices(kind: str) -> dict[str, list[str]]:
    """Listes deroulantes du modele Excel."""
    choices = {"actif": ["oui", "non"], "acces": ["oui", "non"]}
    if kind == "utilisateurs":
        choices["statut"] = [s.value for s in EmployeeStatus]
    if kind == "materiel":
        choices["statut"] = [s.value for s in AssetStatus]
    return choices


@router.get("/modeles/{kind}", dependencies=[Depends(require_roles("informatique"))])
def import_template(kind: str, format: str = Query("csv", pattern="^(csv|xlsx)$")):
    """Modele CSV (UTF-8 avec BOM, separateur ;) ou classeur Excel, prets a remplir."""
    spec = SPECS.get(kind)
    if not spec:
        raise HTTPException(404, f"Type inconnu. Attendu: {', '.join(KINDS)}")
    if format == "xlsx":
        return Response(xlsx_io.build_template(spec, _choices(kind)), media_type=xlsx_io.XLSX_MIME,
                        headers={"Content-Disposition": f'attachment; filename="{kind}.xlsx"'})
    body = ecrire_csv([[c["nom"] for c in spec["colonnes"]], *spec["exemples"]])
    return Response(body, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{kind}.csv"'})


@router.post("/{kind}")
async def import_csv(
    kind: str,
    file: UploadFile = File(...),
    dry_run: bool = False,
    strict: bool = False,
    attendu: str | None = None,
    session: Session = Depends(get_session),
    account: Account = Depends(get_current_account),
    scope: Scope = Depends(scope_dep),
):
    """Simulation (dry_run) ou import reel.

    strict : si au moins une ligne est en erreur, rien n'est importe (tout ou rien).
    attendu : empreinte SHA-256 renvoyee par la simulation ; l'import est refuse si le fichier a change.
    """
    if kind not in HANDLERS:
        raise HTTPException(400, f"Type inconnu. Attendu: {', '.join(KINDS)}")
    raw = await file.read(MAX_IMPORT_BYTES + 1)
    if len(raw) > MAX_IMPORT_BYTES:
        raise HTTPException(413, f"Fichier trop volumineux (maximum {MAX_IMPORT_BYTES // 1024 // 1024} Mo)")
    # Lecture et ecritures dans un fil, comme une route synchrone : attendre un verrou (unicite des salaries) dans la boucle
    # d'evenements figerait toute l'API, y compris la requete qui tient ce verrou.
    return await run_in_threadpool(_importer, kind, raw, dry_run, strict, attendu, session, account, scope)


def _importer(kind: str, raw: bytes, dry_run: bool, strict: bool, attendu: str | None, session: Session, account: Account,
              scope: Scope, *, acteur: str | None = None, confirme_par: str | None = None, commit: bool = True) -> dict:
    """Import d'un fichier : ecran et /v1. commit=False (clic d'une confirmation /v1) : rien n'est valide ici, la
    confirmation valide ou annule son point de sauvegarde. acteur : jeton /v1, confirme_par : la personne qui a clique."""
    acteur = acteur or account.username
    digest = hashlib.sha256(raw).hexdigest()
    if attendu and attendu != digest:
        raise HTTPException(409, "Le fichier a changé depuis la simulation : relancez la simulation.")
    if xlsx_io.is_xlsx(raw) or xlsx_io.is_legacy_office(raw):
        try:
            rows, headers, info = xlsx_io.read_xlsx(raw, MAX_IMPORT_ROWS)
        except xlsx_io.XlsxError as exc:
            msg = str(exc)
            if msg == (
                "Format Excel ancien (.xls) ou classeur protégé par mot de passe : "
                "enregistrez-le en .xlsx sans mot de passe, ou en CSV."
            ):
                raise HTTPException(
                    400,
                    "Format Excel ancien (.xls) ou classeur protégé par mot de passe : "
                    "enregistrez-le en .xlsx sans mot de passe, ou en CSV.",
                ) from exc
            if msg == "Classeur refusé (archive anormalement volumineuse).":
                raise HTTPException(400, "Classeur refusé (archive anormalement volumineuse).") from exc
            if msg == "Ce fichier n'est pas un classeur Excel (.xlsx).":
                raise HTTPException(400, "Ce fichier n'est pas un classeur Excel (.xlsx).") from exc
            if msg == "Les classeurs avec macros sont refusés : enregistrez-les en .xlsx sans macro, ou en CSV.":
                raise HTTPException(
                    400,
                    "Les classeurs avec macros sont refusés : enregistrez-les en .xlsx sans macro, ou en CSV.",
                ) from exc
            if msg == "Le classeur contient des liens vers d'autres fichiers : collez les valeurs puis enregistrez-le.":
                raise HTTPException(
                    400,
                    "Le classeur contient des liens vers d'autres fichiers : collez les valeurs puis enregistrez-le.",
                ) from exc
            if msg == "Le classeur ne contient aucune feuille visible.":
                raise HTTPException(400, "Le classeur ne contient aucune feuille visible.") from exc
            if msg == "La feuille est vide.":
                raise HTTPException(400, "La feuille est vide.") from exc
            if msg == "La première ligne de la feuille doit contenir les en-têtes de colonnes.":
                raise HTTPException(
                    400,
                    "La première ligne de la feuille doit contenir les en-têtes de colonnes.",
                ) from exc
            raise HTTPException(400, "Classeur Excel illisible ou corrompu.") from exc
        except Exception as exc:  # noqa: BLE001  (XML invalide, archive tronquee...)
            raise HTTPException(400, "Classeur Excel illisible ou corrompu.") from exc
    else:
        try:
            rows, headers, info = read_csv(raw)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(400, f"CSV illisible: {exc}")
    numbers = info.pop("numeros_lignes", None)
    if len(rows) > MAX_IMPORT_ROWS:
        raise HTTPException(413, f"Trop de lignes (maximum {MAX_IMPORT_ROWS})")

    spec = SPECS[kind]
    known = {c["nom"] for c in spec["colonnes"]}
    rows, headers = aligner_entetes(rows, headers, known)
    missing = [c["nom"] for c in spec["colonnes"] if c["obligatoire"] and c["nom"] not in headers]
    if missing:
        absentes = ", ".join(missing)
        trouvees = ", ".join(headers) or "aucune"
        raise HTTPException(
            400,
            f"Colonnes obligatoires absentes : {absentes}. Colonnes trouvées : {trouvees}",
        )
    if not rows:
        raise HTTPException(400, "Le fichier ne contient aucune ligne de données")

    rep = Report(kind, dry_run)
    rep.sans_attente = not commit
    rep.extra = {"sha256": digest, "colonnes_ignorees": [h for h in headers if h and h not in known], **info}
    tracker = None if dry_run else import_undo.Tracker(session)  # lignes creees par cet import (pour pouvoir l'annuler)
    try:
        HANDLERS[kind](rows, session, rep, scope)
        if tracker:
            session.flush()
    finally:
        if tracker:
            tracker.close()
    if numbers is not None:
        rep.remap(numbers)

    if dry_run:
        session.rollback()
    elif strict and rep.errors_total:
        if commit:
            session.rollback()
        audit(acteur, "import_refuse", target=kind, confirme_par=confirme_par,
              detail=f"lignes={rep.total} erreurs={rep.errors_total} sha256={digest[:12]}")
        raise HTTPException(409, f"Import refusé : {rep.errors_total} ligne(s) en erreur. "
                                 "Corrigez le fichier puis relancez la simulation.")
    else:
        lot = import_undo.record(session, kind, account.username, digest, tracker, rep.statuts_avant)
        session.flush()
        if lot is not None:
            rep.extra["lot_id"] = lot.id
    detail = (f"lignes={rep.total} creees={rep.imported} ignorees={rep.skipped} "
              f"erreurs={rep.errors_total} sha256={digest[:12]}")
    if not dry_run and commit:   # traces ecrites en dernier, dans la transaction de l'import : journal occupe, rien n'est importe
        with traces_reportees(session) as traces:
            _tracer_acces_importes(session, acteur, lot, rep, confirme_par)
        sceller(session, traces + [trace(acteur, "import_reel", target=kind, confirme_par=confirme_par, detail=detail)],
                attente_sec=ATTENTE_LOT_SEC)
        session.commit()
    elif not dry_run:   # clic /v1 : la confirmation compare encore le resultat ; la trace ne part qu'une fois l'import valide
        _tracer_acces_importes(session, acteur, lot, rep, confirme_par)
        rep.extra["trace"] = ("import_reel", kind, detail)
    elif commit:
        audit(acteur, "import_simulation", target=kind, confirme_par=confirme_par, detail=detail)
    else:
        rep.extra["trace"] = ("import_reel", kind, detail)
    return rep.dict()


def _tracer_acces_importes(session: Session, acteur: str, lot: ImportLot | None, rep: "Report", confirme_par: str | None) -> None:
    if lot is not None:
        acces_service.tracer_en_masse(session, acteur, "acces_applicatif", CREE, rep.acces_crees,
                                      target=f"imports/lot/{lot.id}", confirme_par=confirme_par)


# --- Annulation d'un import ---

def _lot(session: Session, lot_id: int) -> ImportLot:
    lot = session.get(ImportLot, lot_id)
    if not lot:
        raise HTTPException(404, "Import introuvable")
    return lot


@router.get("/lots", dependencies=[Depends(require_roles("informatique"))])
def list_lots(limit: int = Query(30, ge=1, le=200), session: Session = Depends(get_session)):
    """Derniers imports reels (le plus recent d'abord)."""
    rows = session.exec(select(ImportLot).order_by(ImportLot.id.desc()).limit(limit)).all()
    return [{"id": r.id, "kind": r.kind, "titre": SPECS.get(r.kind, {}).get("titre", r.kind), "cree_le": r.cree_le,
             "cree_par": r.cree_par, "nb_creees": r.nb_creees, "statut": r.statut, "annule_le": r.annule_le,
             "annule_par": r.annule_par} for r in rows]


@router.get("/lots/{lot_id}/annulation", dependencies=[Depends(require_roles("informatique"))])
def simulate_undo(lot_id: int, session: Session = Depends(get_session), scope: Scope = Depends(scope_dep)):
    """Ce que l'annulation supprimerait et ce qui l'empeche (aucune ecriture)."""
    return import_undo.analyser(session, _lot(session, lot_id), scope)


@router.post("/lots/{lot_id}/annuler", dependencies=[Depends(require_roles("informatique"))])
def undo_import(lot_id: int, session: Session = Depends(get_session), account: Account = Depends(get_current_account),
                scope: Scope = Depends(scope_dep)):
    """Annule un import : supprime ce qu'il a cree, tout ou rien ; refuse si un element est deja utilise ailleurs ou hors du
    perimetre du compte (jamais d'annulation partielle)."""
    lot = _lot(session, lot_id)
    if lot.statut != "actif":
        raise HTTPException(409, "Cet import est déjà annulé")
    if import_undo.hors_perimetre(session, lot, scope):
        audit(account.username, "import_annulation_refusee", target=f"lot/{lot.id}", status=409, detail=f"{lot.kind} : hors perimetre")
        raise HTTPException(409, import_undo.MOTIF_HORS_PERIMETRE)
    import_undo.verrouiller(session, lot)   # analyser sous verrou : un import ou une remise en cours est vu, pas heurte
    plan = import_undo.analyser(session, lot, scope)
    if plan["statut"] != "actif":   # annule pendant l'attente
        raise HTTPException(409, "Cet import est déjà annulé")
    if plan["bloquants"]:
        audit(account.username, "import_annulation_refusee", target=f"lot/{lot.id}", status=409, detail=lot.kind)
        bloquants = " ; ".join(plan["bloquants"])
        raise HTTPException(
            409,
            f"Annulation impossible : {bloquants}. Ces éléments sont déjà utilisés : annulez d'abord ce qui en dépend, ou conservez-les.",
        )
    with traces_reportees(session) as traces:
        result = import_undo.annuler(session, lot, account.username, commit=False)
    sceller(session, traces + [trace(account.username, "import_annule", target=f"lot/{lot.id}",
                                     detail=f"{lot.kind} : {result['supprimes']} ligne(s) supprimee(s)")],
            attente_sec=ATTENTE_LOT_SEC)
    session.commit()
    if result.pop("tickets_purges"):
        from .. import purge as purge_svc
        purge_svc.deplacer_en_attente(session, account.username)
    return {**result, "id": lot.id}
