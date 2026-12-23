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

"""Revue periodique des droits d'acces : rapport, anomalies, campagnes (voir app/revue_acces.py).

Lecture : tous les roles, dans leur perimetre. Decisions : RH (dans leur perimetre) et informatique.
Lancement, cloture, rapport scelle et confirmation des retraits : informatique.
Recherche dans une revue : POST /revues/{id}/lignes/recherche, terme dans le corps (jamais dans l'adresse ni les journaux d'acces).
La periode de la revue periodique se regle dans Parametrage (routers/revue_periode.py) ; GET /revues/periodique la donne a tous les roles.
"""
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlmodel import Session, func, select

from .. import filestore, rapport_alerte, revue_acces, revue_periode, xlsx_io
from ..accents import echapper_like, replier, sql_replier
from ..auth import get_current_account, require_roles, revalidation, writer_guard
from ..csv_io import cellule_sure, ecrire_csv
from ..plafond_recherche import appliquer_plafond
from ..db import get_session
from ..docname import jour_local
from ..lecture_minimisee import sans_champs, voit_service_et_dates
from ..libelles_export import LIBELLES
from ..models import Account, Application, Entite, RevueAcces, RevueLigne, User
from ..scope import GLOBAL, Scope, scope_dep
from ..trace_export import tracer_export

router = APIRouter(prefix="/revues", tags=["revues"], dependencies=[Depends(writer_guard("rh", "informatique"))])
# Lectures envoyees en POST pour garder le terme de recherche hors de l'adresse : memes droits qu'un GET de `router` (tout compte
# authentifie, dans son perimetre), sans la garde d'ecriture. main.py ne les inscrit pas au journal d'audit, comme un GET.
router_recherche = APIRouter(prefix="/revues", tags=["revues"], dependencies=[Depends(get_current_account)])
LECTURES_PAR_POST = {"/revues/{revue_id}/lignes/recherche"}
PEUT_CLOTURER = require_roles("informatique")

COLONNES = [("matricule", LIBELLES["matricule"]), ("salarie", LIBELLES["salarie"]), ("entite", LIBELLES["entite"]),
            ("service", LIBELLES["service"]), ("statut_salarie", LIBELLES["statut_salarie_revue"]),
            ("application", LIBELLES["application"]), ("acces", LIBELLES["acces"]), ("note", LIBELLES["note"]),
            ("attribue_par", LIBELLES["attribue_par"]), ("date_maj", LIBELLES["date_maj"]), ("anomalie", LIBELLES["anomalie"])]
# Role lecture : memes colonnes dans le JSON et les deux exports, sans le service (app/lecture_minimisee.py).
COLONNES_LECTURE = [c for c in COLONNES if c[0] != "service"]


class RevueIn(BaseModel):
    titre: str = Field(min_length=1, max_length=120)
    echeance: date | None = None
    entite_ids: list[int] = []
    application_ids: list[int] = []


class DecisionIn(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=500)
    decision: str
    commentaire: str | None = Field(default=None, max_length=200)


class RechercheLignesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    q: str = Field(default="", max_length=80)
    decision: Literal["a_traiter", "maintenu", "a_retirer"] | None = None
    anomalies: bool = False
    limit: int = Field(default=200, ge=1, le=1000)
    offset: int = Field(default=0, ge=0)

    @field_validator("offset")
    @classmethod
    def _plafonner_offset(cls, v: int) -> int:
        # Borne int32 PostgreSQL validee ici plutot que via Field(le=...) pour ne pas ajouter `maximum` au schema
        # OpenAPI d'une route /v1 existante (classe en rupture majeure par oasdiff) tout en renvoyant un 422 propre.
        if v > 2_147_483_647:
            raise ValueError("Le décalage ne peut pas dépasser 2 147 483 647")
        return v


class IdsIn(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=500)


def _revue(session: Session, revue_id: int) -> RevueAcces:
    revue = session.get(RevueAcces, revue_id)
    if not revue:
        raise HTTPException(404, "Revue introuvable")
    return revue


@router.get("/anomalies")
def get_anomalies(session: Session = Depends(get_session), scope: Scope = Depends(scope_dep)):
    """Acces actifs qui posent probleme (salarie sorti, date de sortie depassee, application desactivee), dans le perimetre."""
    rows = revue_acces.anomalies(session, scope)
    return {"count": len(rows), "anomalies": rows}


@router.post("/anomalies/retirer", dependencies=[Depends(require_roles("informatique"))])
def post_retirer_anomalie(data: IdsIn, session: Session = Depends(get_session), account: Account = Depends(get_current_account),
                          scope: Scope = Depends(scope_dep)):
    """Retire un ou plusieurs acces en anomalie, directement depuis Anomalies : reserve au role informatique, dans son
    perimetre. Un identifiant inconnu ou hors perimetre refuse tout le lot (404 neutre) ; un acces deja retire, ou actif
    sans anomalie, est liste dans "refuses" sans bloquer le reste du lot."""
    return revue_acces.retirer_anomalies(session, account, data.ids, scope)


def lire_acces(session: Session, scope: Scope, role, entite_id: int | None, application_id: int | None,
               *, limit: int | None = None, offset: int = 0) -> tuple[int, list[dict]]:
    """Rapport "qui a acces a quoi" du perimetre (ecran et /v1) ; entite hors perimetre : 404. Role lecture : sans le service."""
    if entite_id is not None and not scope.allows(entite_id):
        raise HTTPException(404, "Entité introuvable")
    total, rows = revue_acces.acces_pagine(session, scope, entite_id, application_id, limit=limit, offset=offset)
    if not voit_service_et_dates(role):
        rows = [sans_champs(r, "service") for r in rows]
    return total, rows


@router.get("/acces")
def get_acces(format: str = Query("json", pattern="^(json|csv|xlsx)$"), entite_id: int | None = None,
              application_id: int | None = None, limit: int | None = Query(None, ge=1, le=1000),
              offset: int = Query(0, ge=0, le=2_147_483_647),
              session: Session = Depends(get_session), scope: Scope = Depends(scope_dep),
              account: Account = Depends(get_current_account)):
    """Rapport "qui a acces a quoi", dans le perimetre (filtres : entite, application ; export CSV ou Excel). Role lecture :
    sans le service du salarie."""
    page_limit = limit if format == "json" else None
    page_offset = offset if format == "json" else 0
    total, rows = lire_acces(session, scope, account.role, entite_id, application_id,
                             limit=page_limit, offset=page_offset)
    colonnes = COLONNES if voit_service_et_dates(account.role) else COLONNES_LECTURE
    jour = jour_local().isoformat()
    if format == "json":
        return {"date": jour, "count": total, "rows": rows}
    if format == "csv":
        mime = "text/csv; charset=utf-8"
        contenu = ecrire_csv([[label for _, label in colonnes], *([cellule_sure(r[k]) for k, _ in colonnes] for r in rows)])
    else:
        mime = xlsx_io.XLSX_MIME
        colonne_date = [k for k, _ in colonnes].index("date_maj")
        contenu = xlsx_io.build_table("Acces", [label for _, label in colonnes], [[r[k] for k, _ in colonnes] for r in rows],
                                      {colonne_date})
    tracer_export(session, account, scope, "export_acces", format=format, lignes=len(rows),
                  filtre=entite_id is not None or application_id is not None)
    return Response(contenu, media_type=mime,
                    headers={"Content-Disposition": f'attachment; filename="kikan-acces-{jour}.{format}"'})


@router.get("/periodique")
def get_periodique(session: Session = Depends(get_session), scope: Scope = Depends(scope_dep)):
    """Revue periodique : periode, derniere revue complete, prochaine echeance et etat, echeances des applications a periode propre
    du perimetre (des noms d'applications, des dates et des durees, tous les roles)."""
    return revue_acces.situation_periodique(session, scope=scope)


def _perimetre_libelle(perimetre: dict | None, complete: bool, entites: dict, applications: dict) -> str:
    """Chaine vide pour une revue complete ; sinon les applications et entites retenues, par exemple : ERP, toutes entites.
    Jamais la sentinelle technique ENTITE_HORS_PERIMETRE_SUPPORT (revue_acces.perimetre_public)."""
    perimetre = revue_acces.perimetre_public(perimetre) or {}
    apps = ", ".join(applications.get(i, f"#{i}") for i in perimetre.get("applications", [])) or "toutes applications"
    ents = "salariés sans entité" if perimetre.get("sans_entite") else (
        ", ".join(entites.get(i, f"#{i}") for i in perimetre.get("entites", [])) or "toutes entités")
    return "" if complete else f"{apps}, {ents}"


def lister_revues(session: Session, scope: Scope) -> list[dict]:
    """Revues visibles dans le perimetre (au moins une ligne, ou portee globale) : ecran et /v1."""
    entites = {e.id: e.nom for e in session.exec(select(Entite)).all()}
    applications = {a.id: a.nom for a in session.exec(select(Application)).all()}
    globales = revue_acces.applications_globales(session)
    out = []
    for r in session.exec(select(RevueAcces).order_by(RevueAcces.id.desc())).all():
        c = revue_acces.compteurs(session, r.id, scope)
        if c["total"] or scope.globale:
            complete = revue_periode.est_complete(r.perimetre, globales)
            out.append({"id": r.id, "titre": r.titre, "statut": r.statut, "cree_le": r.cree_le, "cree_par": r.cree_par, "echeance": r.echeance,
                        "cloture_le": r.cloture_le, "cloture_par": r.cloture_par, "rapport": bool(r.rapport_ref),
                        "complete": complete, "perimetre_libelle": _perimetre_libelle(r.perimetre, complete, entites, applications), **c})
    return out


@router.get("")
def list_revues(session: Session = Depends(get_session), scope: Scope = Depends(scope_dep)):
    return lister_revues(session, scope)


@router.post("", status_code=201, dependencies=[Depends(require_roles("informatique"))])
def create_revue(data: RevueIn, session: Session = Depends(get_session), account: Account = Depends(get_current_account)):
    revue = revue_acces.creer(session, account, data.titre.strip(), data.echeance, data.entite_ids, data.application_ids)
    return {"id": revue.id, "titre": revue.titre, **revue_acces.compteurs(session, revue.id, Scope(True))}


@router.get("/retraits", dependencies=[Depends(require_roles("informatique"))])
def list_retraits(session: Session = Depends(get_session)):
    """Acces passes a "non" dans Kikan et dont le retrait reste a faire (ou a confirmer) dans l'application concernee."""
    return revue_acces.retraits(session)


@router.post("/retraits/confirmer", dependencies=[Depends(require_roles("informatique"))])
def confirm_retraits(data: IdsIn, session: Session = Depends(get_session), account: Account = Depends(get_current_account)):
    return {"confirmes": revue_acces.confirmer_retraits(session, account, data.ids)}


def revue_visible(session: Session, scope: Scope, revue_id: int) -> tuple[RevueAcces, dict]:
    """Revue et compteurs du perimetre ; 404 identique pour une revue inexistante et une revue sans ligne dans le perimetre."""
    r = _revue(session, revue_id)
    c = revue_acces.compteurs(session, r.id, scope)
    if not c["total"] and not scope.globale:
        raise HTTPException(404, "Revue introuvable")
    return r, c


@router.get("/{revue_id}")
def get_revue(revue_id: int, session: Session = Depends(get_session), scope: Scope = Depends(scope_dep)):
    r, c = revue_visible(session, scope, revue_id)
    return {"id": r.id, "titre": r.titre, "statut": r.statut, "cree_le": r.cree_le, "cree_par": r.cree_par, "echeance": r.echeance, "cloture_le": r.cloture_le,
            "cloture_par": r.cloture_par, "perimetre": revue_acces.perimetre_public(r.perimetre), "rapport": bool(r.rapport_ref),
            "empreinte": r.rapport_empreinte, **c}


def chercher_lignes(session: Session, scope: Scope, revue_id: int, data: RechercheLignesIn) -> tuple[int, list]:
    """Lignes (RevueLigne, User) de la revue dans le perimetre, filtrees et paginees, et leur total : ecran et /v1."""
    decision, anomalies, q = data.decision, data.anomalies, data.q

    def filtre(stmt):
        stmt = scope.where(stmt.join(User, User.id == RevueLigne.user_id, isouter=True).where(RevueLigne.revue_id == revue_id), RevueLigne.entite_id)
        if decision:
            stmt = stmt.where(RevueLigne.decision == decision)
        if anomalies:
            stmt = stmt.where(RevueLigne.anomalie.is_not(None))
        if q:  # sans tenir compte des accents ni de la casse : "operateur" trouve "Opérateur" ; % et _ sont litteraux
            like = f"%{echapper_like(replier(q))}%"
            stmt = stmt.where(
                sql_replier(RevueLigne.application).like(like, escape="!")
                | sql_replier(func.coalesce(RevueLigne.matricule, "")).like(like, escape="!")
                | sql_replier(func.coalesce(User.nom, "")).like(like, escape="!")
                | sql_replier(func.coalesce(User.prenom, "")).like(like, escape="!")
            )
        return stmt

    total = session.exec(filtre(select(func.count(RevueLigne.id)).select_from(RevueLigne))).one()
    rows = session.exec(filtre(select(RevueLigne, User)).order_by(RevueLigne.id).offset(data.offset).limit(data.limit)).all()
    return total, rows


def libelle_salarie(u: User | None) -> str | None:
    return f"{u.prenom} {u.nom}".strip() if u else None


@router_recherche.post("/{revue_id}/lignes/recherche")
def rechercher_lignes(revue_id: int, data: RechercheLignesIn, session: Session = Depends(get_session), scope: Scope = Depends(scope_dep),
                      account: Account = Depends(get_current_account)):
    """Lignes de la revue dans le perimetre, filtrees (decision, anomalies, nom, prenom, matricule ou application) et paginees.
    POST pour que le terme de recherche reste dans le corps : il ne passe ni dans les journaux d'acces (Nginx, uvicorn) ni dans
    l'historique du navigateur. Remplace GET /revues/{id}/lignes?q=, avec les memes droits."""
    revue_visible(session, scope, revue_id)
    appliquer_plafond(account)  # apres la portee : une revue hors perimetre reste un 404, jamais un 429
    total, rows = chercher_lignes(session, scope, revue_id, data)
    return {"total": total, "lignes": [
        {"id": l.id, "matricule": l.matricule, "salarie": libelle_salarie(u), "application": l.application, "note": l.note,
         "anomalie": l.anomalie, "decision": l.decision, "commentaire": l.commentaire, "decide_par": l.decide_par, "decide_le": l.decide_le,
         "retrait": l.retrait} for l, u in rows]}


@router.post("/{revue_id}/decisions")
def post_decisions(revue_id: int, data: DecisionIn, session: Session = Depends(get_session), scope: Scope = Depends(scope_dep),
                   account: Account = Depends(get_current_account)):
    r, _ = revue_visible(session, scope, revue_id)
    return {"mises_a_jour": revue_acces.decider(session, account, scope, r, data.ids, data.decision, data.commentaire)}


@router.post("/{revue_id}/cloturer", dependencies=[Depends(PEUT_CLOTURER)])
def post_cloturer(revue_id: int, session: Session = Depends(get_session), account: Account = Depends(get_current_account),
                  verifier_auteur=Depends(revalidation(PEUT_CLOTURER))):
    return revue_acces.cloturer(session, account, _revue(session, revue_id), verifier_auteur)


def rapport_verifie(r: RevueAcces, session: Session, acteur: str, detail: str | None = None) -> bytes:
    """PDF scelle de la revue, relu et compare a son empreinte (ecran et /v1) : 404 avant cloture, 503 stockage, 409 altere.
    Un rapport altere est trace et signale aux comptes informatique (rapport_alerte) ; le 409 reste neutre."""
    if not r.rapport_ref:
        raise HTTPException(404, "Le rapport n'existe qu'une fois la revue clôturée")
    try:
        data = filestore.read_document(r.rapport_ref)
    except filestore.StorageError as exc:
        raise HTTPException(503, f"Rapport momentanément indisponible : {exc}") from exc
    if filestore.sha256_hex(data) != r.rapport_empreinte:
        rapport_alerte.signaler(session, r.id, acteur, detail)
        raise HTTPException(409, "Le rapport stocké ne correspond plus à son empreinte : document altéré")
    return data


@router.get("/{revue_id}/rapport", dependencies=[Depends(require_roles("informatique"))])
def get_rapport(revue_id: int, session: Session = Depends(get_session), account: Account = Depends(get_current_account)):
    r = _revue(session, revue_id)
    data = rapport_verifie(r, session, account.username)
    tracer_export(session, account, GLOBAL, "export_revue_rapport", format="pdf",
                  lignes=revue_acces.lignes_du_rapport(session, revue_id), cible=f"revues/{revue_id}")
    return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="revue-acces-{revue_id}.pdf"'})
