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

"""Parametrage des e-mails (serveur SMTP, rappels, rapport mensuel) : informatique uniquement."""
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StrictInt, field_validator, model_validator
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from .. import appsettings, mailer, netguard, reminders
from ..audit import audit, audit_scelle
from ..auth import require_roles
from ..db import get_session
from ..i18n import tr
from ..langue import LANGUE_DEFAUT, langue_instance
from ..mailer import MailError
from ..models import Account
from ..rules import detail_champs

router = APIRouter(prefix="/mail", tags=["mail"], dependencies=[Depends(require_roles("informatique"))])


class MailConfigIn(BaseModel):
    actif: bool = False
    hote: str = Field(default="", max_length=253)
    port: int = Field(default=25, ge=1, le=65535)
    securite: Literal["aucune", "starttls", "ssl"] = "aucune"
    utilisateur: str = Field(default="", max_length=200)
    expediteur: str = Field(default="", max_length=254)
    verifier_cert: bool = True
    liste: str = Field(default="", max_length=254)
    heure: int = Field(default=7, ge=0, le=23)
    renouv: bool = False
    renouv_jours: int = Field(default=90, ge=1, le=730)
    relance_renouv_jours: StrictInt | None = Field(default=None, ge=mailer.RELANCE_RENOUV_BORNES[0],
                                                   le=mailer.RELANCE_RENOUV_BORNES[1])
    depart: bool = False
    depart_jours: int = Field(default=14, ge=1, le=90)
    relance_jours: StrictInt | None = Field(default=None, ge=mailer.RELANCE_JOURS_BORNES[0],
                                            le=mailer.RELANCE_JOURS_BORNES[1])
    securite_dpo_heures: StrictInt | None = Field(default=None, ge=mailer.SECURITE_DPO_BORNES[0],
                                                  le=mailer.SECURITE_DPO_BORNES[1])
    nonrestit: bool = False
    nonrestit_sem: int = Field(default=2, ge=1, le=12)
    purge: bool = True
    purge_sem: int = Field(default=1, ge=1, le=12)
    revue: bool = True
    besoins: bool = False
    besoins_jours: int = Field(default=14, ge=1, le=90)
    rapport: bool = False
    rapport_jour: int = Field(default=1, ge=1, le=28)
    rapport_pj: Literal["aucune", "xlsx", "pdf"] = "aucune"

    @field_validator("hote", "utilisateur", "expediteur", "liste")
    @classmethod
    def strip(cls, v: str) -> str:
        v = (v or "").strip()
        if any(c in v for c in "\r\n\x00"):
            raise ValueError("caractère interdit")
        return v

    @model_validator(mode="after")
    def _relances_non_nulles(self) -> "MailConfigIn":
        for champ in ("relance_renouv_jours", "relance_jours", "securite_dpo_heures"):
            if champ in self.model_fields_set and getattr(self, champ) is None:
                raise ValueError(f"{champ} doit être un entier valide")
        return self


KEYS = {  # champ de l'API -> cle de reglage
    "actif": "mail_actif", "hote": "mail_hote", "port": "mail_port", "securite": "mail_securite",
    "utilisateur": "mail_utilisateur", "expediteur": "mail_expediteur", "verifier_cert": "mail_verifier_cert",
    "liste": "mail_liste", "heure": "mail_heure", "renouv": "rappel_renouv", "renouv_jours": "rappel_renouv_jours",
    "relance_renouv_jours": "rappel_relance_renouv_jours",
    "depart": "rappel_depart", "depart_jours": "rappel_depart_jours", "relance_jours": "rappel_relance_jours",
    "securite_dpo_heures": "rappel_securite_dpo_heures",
    "nonrestit": "rappel_nonrestit",
    "nonrestit_sem": "rappel_nonrestit_sem", "purge": "rappel_purge", "purge_sem": "rappel_purge_sem", "revue": "rappel_revue", "besoins": "rappel_besoins", "besoins_jours": "rappel_besoins_jours", "rapport": "rapport_actif", "rapport_jour": "rapport_jour",
    "rapport_pj": "rapport_pj",
}


def vue_config(session: Session) -> dict:
    """Reglages et etat des e-mails : ecran E-mails et /v1 (qui en retire serveur, compte et adresses)."""
    cfg = mailer.load_config(session)
    return {
        "config": {f: getattr(cfg, f) for f in KEYS},
        "mot_de_passe_defini": bool(mailer.password()),
        "lien_defini": bool(mailer.public_url()),
        "pret": cfg.pret,
        "derniere_execution": appsettings.get(session, "mail_derniere_execution"),
        "dernier_resultat": appsettings.get(session, "mail_dernier_resultat"),
        "derniere_erreur": appsettings.get(session, "mail_derniere_erreur"),
    }


@router.get("/config")
def get_config(session: Session = Depends(get_session)):
    return vue_config(session)


def appliquer_config(session: Session, data: MailConfigIn, *, verifier_hote: bool = True) -> list[str]:
    """Controle et enregistre les reglages (sans commit) : ecran E-mails et /v1. Retourne les champs modifies.
    verifier_hote=False (/v1, qui ne change jamais le serveur) : pas de resolution DNS du serveur deja enregistre."""
    if data.hote and not mailer.HOST_RE.match(data.hote):
        raise HTTPException(400, "Nom de serveur invalide")
    refus = netguard.probleme_hote(data.hote) if verifier_hote else None
    if refus:
        raise HTTPException(400, refus)
    if data.expediteur and not mailer.valid_address(data.expediteur):
        raise HTTPException(400, "Adresse d'expéditeur invalide")
    if data.liste and not mailer.valid_address(data.liste):
        raise HTTPException(400, "Adresse de liste invalide")
    if data.actif and (not data.hote or not data.expediteur):
        raise HTTPException(400, "Le serveur et l'expéditeur sont requis pour activer les e-mails")
    appsettings.verrouiller(session, tuple(sorted(KEYS.values())))
    before = mailer.load_config(session)
    optionnels = {
        "relance_renouv_jours": data.relance_renouv_jours if data.relance_renouv_jours is not None else before.relance_renouv_jours,
        "relance_jours": data.relance_jours if data.relance_jours is not None else before.relance_jours,
        "securite_dpo_heures": data.securite_dpo_heures if data.securite_dpo_heures is not None else before.securite_dpo_heures,
    }
    changed = []
    for field, key in KEYS.items():
        new = optionnels[field] if field in optionnels else getattr(data, field)
        if getattr(before, field) != new:
            changed.append(field)
        appsettings.put(session, key, ("1" if new else "0") if isinstance(new, bool) else str(new))
    return changed


@router.put("/config")
def put_config(data: MailConfigIn, session: Session = Depends(get_session),
               admin: Account = Depends(require_roles("informatique"))):
    changed = appliquer_config(session, data)
    try:
        audit_scelle(session, admin.username, "mail_reglages", target="parametres/messagerie", detail=detail_champs(changed))
        session.commit()
    except IntegrityError as exc:  # premiere ecriture d'une cle encore absente par deux comptes en meme temps
        session.rollback()
        raise HTTPException(409, "Les réglages de messagerie ont été modifiés entre-temps : réessayez.") from exc
    return vue_config(session)


def _fail(exc: MailError) -> HTTPException:
    return HTTPException(502, str(exc))


def envoyer_test(cfg, destinataire: str, langue: str = LANGUE_DEFAUT) -> None:
    """Message de test (ecran E-mails et /v1). MailError si l'envoi echoue."""
    sujet = tr("mails_securite.test.sujet", langue)
    corps = tr("mails_securite.test.corps", langue, echappement=mailer.echapper_parametre,
               hote=cfg.hote, port=cfg.port)
    mailer.send(cfg, [destinataire], sujet, corps)


@router.post("/test")
def send_test(session: Session = Depends(get_session), admin: Account = Depends(require_roles("informatique"))):
    """Message de test vers l'adresse du compte connecte (a defaut, l'adresse de liste)."""
    cfg = mailer.load_config(session)
    to = (admin.email or "").strip() or cfg.liste
    if not mailer.valid_address(to):
        raise HTTPException(400, "Renseignez l'e-mail de votre compte (page Comptes) ou l'adresse de liste")
    try:
        envoyer_test(cfg, to, langue_instance(session))
    except MailError as exc:
        audit(admin.username, "mail_test", status=502, detail="echec")
        raise _fail(exc) from exc
    audit(admin.username, "mail_test", status=200)
    return {"ok": True, "destinataire": to}


@router.get("/apercu")
def preview(session: Session = Depends(get_session)):
    """Ce qui serait envoye maintenant (sans envoyer)."""
    cfg = mailer.load_config(session)
    return {"rappels": reminders.run_reminders(session, cfg, datetime.now(), dry_run=True)["destinataires"],
            "rapport": reminders.report_recipients(session, cfg)}


class RunIn(BaseModel):
    rappels: bool = True
    rapport: bool = False


@router.post("/executer")
def run_now(data: RunIn, session: Session = Depends(get_session),
            admin: Account = Depends(require_roles("informatique"))):
    cfg = mailer.load_config(session)
    if not cfg.actif or not cfg.pret:
        raise HTTPException(409, "Activez et configurez les e-mails d'abord")
    # Le cycle prend ses propres connexions au pool principal : rendre d'abord celle de la requete (aucun emprunt imbrique).
    session.rollback()
    result = reminders.tick(force_rappels=data.rappels, force_rapport=data.rapport, manual=True)
    if result is None:
        raise HTTPException(409, "Un autre cycle est en cours")
    audit(admin.username, "mail_execution_manuelle", detail=", ".join(result) or "rien a envoyer")
    session.expire_all()
    return {"resultat": result, **vue_config(session)}
