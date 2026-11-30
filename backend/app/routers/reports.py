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

"""Reporting : detentions a l'instant T, export CSV et PDF."""
import io
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from .. import xlsx_io
from ..scope import GLOBAL, Scope, scope_dep
from ..theme import BLEU_MARQUE
from ..pdf_template import footer_callback, header_flowables, load_template, mentions_flowables
from sqlmodel import Session, select

from ..auth import get_current_account
from ..csv_io import ecrire_csv
from ..db import get_session
from ..lecture_minimisee import sans_champs, voit_service_et_dates
from ..models import Account, Asset, AssetStatus, Assignment, AssignmentAsset, Entite, User
from ..polices_pdf import feuille_de_styles, style_tableau, tableau_ajuste

router = APIRouter(
    prefix="/reports", tags=["reports"],
    dependencies=[Depends(get_current_account)],
)

COLUMNS = [
    ("entite", "Entite"),
    ("service", "Service"),
    ("matricule", "Matricule"),
    ("nom", "Nom"),
    ("prenom", "Prenom"),
    ("statut_salarie", "Statut"),
    ("type", "Type"),
    ("marque", "Marque"),
    ("modele", "Modele"),
    ("numero_serie", "N serie"),
    ("identifiant_interne", "Id interne"),
    ("date_remise", "Remise"),
]
# Role lecture : memes colonnes a l'ecran et dans les trois exports, sans le service (app/lecture_minimisee.py).
COLUMNS_LECTURE = [c for c in COLUMNS if c[0] != "service"]


def _rows(session: Session, entite_id: int | None, service: str | None, scope: Scope = GLOBAL) -> list[dict]:
    encours = {a.id: a for a in session.exec(
        select(Assignment).where(Assignment.statut == "en_cours")).all()}
    asset_to_assignment = {}
    for link in session.exec(select(AssignmentAsset)).all():
        if link.assignment_id in encours:
            asset_to_assignment[link.asset_id] = encours[link.assignment_id]

    entites = {e.id: e for e in session.exec(select(Entite)).all()}
    rows = []
    for asset in session.exec(select(Asset).where(Asset.statut == AssetStatus.affecte)).all():
        assignment = asset_to_assignment.get(asset.id)
        if not assignment:
            continue
        user = session.get(User, assignment.user_id)
        if not user:
            continue
        if not scope.allows(user.entite_id):
            continue
        if entite_id is not None and user.entite_id != entite_id:
            continue
        if service and (user.service or "") != service:
            continue
        rows.append({
            "entite": entites[user.entite_id].nom if user.entite_id in entites else "",
            "service": user.service or "",
            "matricule": user.matricule or "",
            "nom": user.nom,
            "prenom": user.prenom,
            "statut_salarie": user.statut.value if hasattr(user.statut, "value") else user.statut,
            "type": asset.type or "",
            "marque": asset.marque or "",
            "modele": asset.modele or "",
            "numero_serie": asset.numero_serie or "",
            "identifiant_interne": asset.identifiant_interne or "",
            "date_remise": assignment.date_remise.strftime("%Y-%m-%d") if assignment.date_remise else "",
        })
    rows.sort(key=lambda r: (r["entite"], r["nom"], r["prenom"]))
    return rows


def _safe_cell(value) -> str:
    """Neutralise l'injection de formules : un tableur interprete =, +, -, @ en debut de cellule."""
    text = "" if value is None else str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def _csv(rows: list[dict], columns: list[tuple[str, str]] = COLUMNS) -> bytes:
    return ecrire_csv([[label for _, label in columns], *([_safe_cell(r[key]) for key, _ in columns] for r in rows)])


def _pdf(rows: list[dict], jour: str, template: dict | None = None, columns: list[tuple[str, str]] = COLUMNS) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), title="Détentions de matériel")
    styles = feuille_de_styles()
    story = [
        *header_flowables(template, styles),
        Paragraph("Détentions de matériel par salarié", styles["Title"]),
        Paragraph(f"Édité le {jour} - {len(rows)} ligne(s)", styles["Normal"]),
        Spacer(1, 6 * mm),
    ]
    largeur = doc.width / len(columns)
    table = tableau_ajuste([label for _, label in columns], [[r[key] for key, _ in columns] for r in rows],
                           [largeur] * len(columns))
    table.setStyle(style_tableau([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(BLEU_MARQUE)),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
        ("FONTSIZE", (0, 0), (-1, -1), 7),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#eef2f7")]),
    ]))
    story.append(table)
    story.extend(mentions_flowables(template, styles))
    footer = footer_callback(template, landscape(A4))
    if footer:
        doc.build(story, onFirstPage=footer, onLaterPages=footer)
    else:
        doc.build(story)
    return buf.getvalue()


@router.get("/holdings")
def holdings_report(
    format: str = Query("json", pattern="^(json|csv|pdf|xlsx)$"),
    entite_id: int | None = None,
    service: str | None = None,
    session: Session = Depends(get_session),
    scope: Scope = Depends(scope_dep),
    account: Account = Depends(get_current_account),
):
    columns = COLUMNS
    if not voit_service_et_dates(account.role):
        # Role lecture : ni colonne Service, ni filtre par service (filtrer redonnerait le service de chacun).
        if service is not None:
            raise HTTPException(400, "Paramètre non pris en charge")
        columns = COLUMNS_LECTURE
    rows = _rows(session, entite_id, service, scope)
    if columns is COLUMNS_LECTURE:
        rows = [sans_champs(r, "service") for r in rows]
    jour = date.today().isoformat()
    if format == "csv":
        return Response(
            content=_csv(rows, columns),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="kikan-detentions-{jour}.csv"'},
        )
    if format == "xlsx":
        content = xlsx_io.build_table(
            "Detentions", [label for _, label in columns], [[r[key] for key, _ in columns] for r in rows],
            date_columns={[k for k, _ in columns].index("date_remise")})
        return Response(
            content=content,
            media_type=xlsx_io.XLSX_MIME,
            headers={"Content-Disposition": f'attachment; filename="kikan-detentions-{jour}.xlsx"'},
        )
    if format == "pdf":
        return Response(
            content=_pdf(rows, jour, load_template(session), columns),
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="kikan-detentions-{jour}.pdf"'},
        )
    return {"date": jour, "count": len(rows), "rows": rows}
