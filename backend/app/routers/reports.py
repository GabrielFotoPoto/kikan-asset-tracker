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
from collections.abc import Callable

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, Spacer

from .. import xlsx_io
from ..scope import GLOBAL, Scope, scope_dep
from ..theme import BLEU_MARQUE
from ..pdf_balise import DocBalise, ajouter_structure
from ..pdf_template import footer_callback, header_flowables, load_template, mentions_flowables
from sqlmodel import Session, select

from ..auth import get_current_account
from ..csv_io import cellule_sure, ecrire_csv
from ..db import get_session
from ..detentions import conditions_detention
from ..docname import jour_local
from ..lecture_minimisee import sans_champs, voit_service_et_dates
from ..libelles_export import LIBELLES
from ..models import Account, Asset, Assignment, AssignmentAsset, Entite, User
from ..polices_pdf import feuille_de_styles, style_tableau, tableau_ajuste
from ..trace_export import production_pdf_bornee, tracer_export

router = APIRouter(
    prefix="/reports", tags=["reports"],
    dependencies=[Depends(get_current_account)],
)

COLUMNS = [(cle, LIBELLES[cle]) for cle in (
    "entite", "service", "matricule", "nom", "prenom", "statut_salarie", "type", "marque", "modele",
    "numero_serie", "identifiant_interne", "date_remise",
)]
# Role lecture : memes colonnes a l'ecran et dans les trois exports, sans le service (app/lecture_minimisee.py).
COLUMNS_LECTURE = [c for c in COLUMNS if c[0] != "service"]


def lignes_detention(session: Session, entite_id: int | None, service: str | None, scope: Scope = GLOBAL,
                     *, scope_materiel: Scope = GLOBAL) -> list[dict]:
    stmt = (
        select(Asset, Assignment, User)
        .join(AssignmentAsset, AssignmentAsset.asset_id == Asset.id)
        .join(Assignment, Assignment.id == AssignmentAsset.assignment_id)
        .join(User, User.id == Assignment.user_id)
        .where(*conditions_detention())
    )
    stmt = scope_materiel.where(scope.users(stmt), Asset.entite_id)
    if entite_id is not None:
        stmt = stmt.where(User.entite_id == entite_id)
    if service:
        stmt = stmt.where(User.service == service)
    entites = {e.id: e for e in session.exec(select(Entite)).all()}
    rows = []
    for asset, assignment, user in session.exec(stmt).all():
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


def _csv(rows: list[dict], columns: list[tuple[str, str]] = COLUMNS) -> bytes:
    return ecrire_csv([[label for _, label in columns], *([cellule_sure(r[key]) for key, _ in columns] for r in rows)])


def _pdf(rows: list[dict], jour: str, template: dict | None = None, columns: list[tuple[str, str]] = COLUMNS,
         controler: Callable[[], None] = lambda: None) -> bytes:
    """`controler` est appele a chaque page : une exception arrete la production."""
    buf = io.BytesIO()
    doc = DocBalise(buf, pagesize=landscape(A4), title="Détentions de matériel")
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

    def a_chaque_page(canvas, document) -> None:
        controler()
        if footer:
            footer(canvas, document)

    doc.build(story, onFirstPage=a_chaque_page, onLaterPages=a_chaque_page)
    return ajouter_structure(buf.getvalue(), doc.etat.racine, doc.title)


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
    rows = lignes_detention(session, entite_id, service, scope)
    if columns is COLUMNS_LECTURE:
        rows = [sans_champs(r, "service") for r in rows]
    jour = jour_local().isoformat()
    if format == "json":
        return {"date": jour, "count": len(rows), "rows": rows}
    if format == "csv":
        contenu, mime = _csv(rows, columns), "text/csv; charset=utf-8"
    elif format == "xlsx":
        contenu, mime = xlsx_io.build_table(
            "Detentions", [label for _, label in columns], [[r[key] for key, _ in columns] for r in rows],
            date_columns={[k for k, _ in columns].index("date_remise")}), xlsx_io.XLSX_MIME
    else:
        with production_pdf_bornee() as controler:
            contenu, mime = _pdf(rows, jour, load_template(session), columns, controler), "application/pdf"
    tracer_export(session, account, scope, "export_detentions", format=format, lignes=len(rows),
                  filtre=entite_id is not None or bool(service))
    return Response(content=contenu, media_type=mime, headers={
        "Content-Disposition": f'attachment; filename="kikan-detentions-{jour}.{format}"'})
