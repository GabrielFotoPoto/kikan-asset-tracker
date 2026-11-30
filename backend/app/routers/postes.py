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

"""Parametrage > Postes (lot 0b-2) : gestion de la liste fermee des postes, reservee au role informatique.

Ajout, modification (libelle, alias, activation), changement de code avec apercu du nombre de salaries concernes.
Jamais de suppression. Chaque ecriture est tracee dans le journal d'audit (codes et champs, jamais de nom de salarie).
"""
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlmodel import Session, select

from .. import postes, postes_demandes
from ..audit import audit
from ..auth import get_current_account, require_roles
from ..csv_io import mention_encodage
from ..db import get_session
from ..models import Account, Poste, PosteDemande, utcnow

router = APIRouter(
    prefix="/parametres/postes", tags=["parametres"],
    dependencies=[Depends(require_roles("informatique"))],
)

# Lecture pour la fiche salarie : rh et informatique (codes et libelles seulement, aucun nombre ni nom de salarie). Le role
# lecture ne recoit plus le poste des salaries (app/vue_salarie.py) et n'a aucun ecran qui s'en sert : 403.
router_lecture = APIRouter(
    prefix="/postes", tags=["postes"],
    dependencies=[Depends(require_roles("informatique", "rh"))],
)

# Demandes d'ajout : roles rh et informatique (chacun voit ses propres demandes ; le traitement est dans /parametres).
router_demandes = APIRouter(
    prefix="/postes/demandes", tags=["postes"],
    dependencies=[Depends(require_roles("informatique", "rh"))],
)

# Bornes larges a l'entree (la validation fine, avec un message clair, est dans app/postes.py).
_TEXTE = 400


class PosteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    libelle: str = Field(max_length=_TEXTE)
    code: str | None = Field(default=None, max_length=_TEXTE, description="Vide : propose depuis le libelle")
    alias: list[str] = Field(default_factory=list, max_length=postes.MAX_NB_ALIAS)


class PosteMaj(BaseModel):
    model_config = ConfigDict(extra="forbid")
    libelle: str = Field(max_length=_TEXTE)
    alias: list[str] = Field(default_factory=list, max_length=postes.MAX_NB_ALIAS)
    actif: bool = True


class CodeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(max_length=_TEXTE)
    apercu: bool = Field(default=False, description="Vrai : controle et compte les salaries concernes, sans rien modifier")
    salaries: int | None = Field(default=None, ge=0, description="Nombre de salaries annonce lors de la confirmation")


class DemandeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    libelle: str = Field(max_length=_TEXTE)
    motif: str | None = Field(default=None, max_length=_TEXTE)


class AcceptationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    libelle: str = Field(max_length=_TEXTE, description="Libelle du poste cree (corrigeable)")
    code: str | None = Field(default=None, max_length=_TEXTE)
    alias: list[str] = Field(default_factory=list, max_length=postes.MAX_NB_ALIAS)
    commentaire: str | None = Field(default=None, max_length=_TEXTE)


class ImportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fichier: str | None = Field(default=None, max_length=postes.IMPORT_MAX_BASE64,
                                description="Octets du fichier CSV en base64 (UTF-8 avec ou sans BOM, ou Windows-1252) : code;libelle;alias")
    contenu: str | None = Field(default=None, max_length=postes.IMPORT_MAX_CARACTERES,
                                description="Texte du fichier deja decode (a la place de fichier) : code;libelle;alias")
    simulation: bool = True
    empreinte: str | None = Field(default=None, max_length=64, description="Empreinte renvoyee par la simulation (import reel)")


class RefusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    commentaire: str | None = Field(default=None, max_length=_TEXTE)


def _erreur(exc: Exception) -> HTTPException:
    """Refus a renvoyer : le motif d'un refus prevu, un message neutre pour toute autre exception (detail au journal)."""
    motif = postes.motif_affichable(exc)
    if isinstance(exc, postes_demandes.DemandeInterdite):
        return HTTPException(403, motif)
    if isinstance(exc, postes_demandes.TropDeDemandes):
        return HTTPException(429, motif)
    return HTTPException(409 if isinstance(exc, postes.PosteConflit) else 422, motif)


def _poste(session: Session, poste_id: int) -> Poste:
    poste = session.get(Poste, poste_id)
    if not poste:
        raise HTTPException(404, "Poste introuvable")
    return poste


@router_demandes.post("", status_code=202, name="demander_poste")
def demander(data: DemandeIn, session: Session = Depends(get_session), account: Account = Depends(get_current_account)):
    """Demande d'ajout : n'ajoute rien a la liste tant que le role informatique ne l'a pas acceptee. 409 si doublon, 429 au-dela
    de postes_demandes.MAX_EN_ATTENTE demandes en attente."""
    try:
        demande = postes_demandes.creer(session, data.libelle, data.motif, account_id=account.id)
    except ValueError as exc:
        raise _erreur(exc) from exc
    session.commit()
    audit(account.username, "poste_demande", target=f"poste_demandes/{demande.id}", detail="demande d'ajout de poste")
    return {"id": demande.id, "statut": demande.statut}


@router_demandes.get("/miennes", name="mes_demandes_poste")
def miennes(session: Session = Depends(get_session), account: Account = Depends(get_current_account)):
    """Demandes du compte connecte, recentes d'abord ; a_signaler : traitee et pas encore notifiee dans l'application."""
    rows = session.exec(select(PosteDemande).where(PosteDemande.demande_par_account_id == account.id)
                        .order_by(PosteDemande.cree_le.desc(), PosteDemande.id.desc())).all()
    return [{**postes_demandes.vue_demandeur(d), "a_signaler": d.statut != "en_attente" and d.vu_le is None,
             "message": postes_demandes.message_traitement(d) if d.statut != "en_attente" else None} for d in rows]


@router_demandes.post("/{demande_id}/annuler", name="annuler_demande_poste")
def annuler(demande_id: int, session: Session = Depends(get_session), account: Account = Depends(get_current_account)):
    """Le demandeur retire sa demande en attente (y compris celle faite pour lui par son assistant). 404 pour la demande
    d'un autre compte comme pour une inconnue, 409 si elle est deja traitee."""
    try:
        demande = postes_demandes.annuler(session, demande_id, account)
    except postes_demandes.DemandeIntrouvable as exc:
        raise HTTPException(404, "Demande introuvable") from exc
    except ValueError as exc:
        raise _erreur(exc) from exc
    session.commit()
    audit(account.username, "poste_demande_annulee", target=f"poste_demandes/{demande.id}", detail="demande retiree par le demandeur")
    return postes_demandes.vue_demandeur(demande)


@router_demandes.post("/vues", name="demandes_poste_vues")
def vues(session: Session = Depends(get_session), account: Account = Depends(get_current_account)):
    """Le compte a ete prevenu (notification affichee) : ses demandes traitees ne seront plus signalees."""
    rows = session.exec(select(PosteDemande).where(PosteDemande.demande_par_account_id == account.id,
                                                   PosteDemande.statut != "en_attente", PosteDemande.vu_le.is_(None))).all()
    for d in rows:
        d.vu_le = utcnow()
        session.add(d)
    session.commit()
    return {"vues": len(rows)}


@router.get("/demandes", name="demandes_poste")
def demandes(session: Session = Depends(get_session), account: Account = Depends(get_current_account)):
    """Demandes en attente (anciennes d'abord), puis traitees (12 derniers mois, recentes d'abord)."""
    attente = session.exec(select(PosteDemande).where(PosteDemande.statut == "en_attente").order_by(PosteDemande.cree_le, PosteDemande.id)).all()
    traitees = session.exec(select(PosteDemande).where(PosteDemande.statut != "en_attente")
                            .order_by(PosteDemande.traite_le.desc(), PosteDemande.id.desc())).all()
    return {"en_attente": postes_demandes.vues_validateur(session, attente, account),
            "traitees": postes_demandes.vues_validateur(session, traitees, account)}


def _demande(session: Session, demande_id: int) -> PosteDemande:
    """Demande a traiter, verrouillee : une annulation simultanee par le demandeur passe avant ou apres, jamais ecrasee."""
    demande = session.exec(select(PosteDemande).where(PosteDemande.id == demande_id).with_for_update()).first()
    if not demande:
        raise HTTPException(404, "Demande introuvable")
    return demande


@router.post("/demandes/{demande_id}/accepter", name="accepter_demande_poste")
def accepter(demande_id: int, data: AcceptationIn, taches: BackgroundTasks, session: Session = Depends(get_session),
             account: Account = Depends(get_current_account)):
    """Cree le poste et clot la demande ; le demandeur (compte) est prevenu. Jamais sa propre demande (403)."""
    demande = _demande(session, demande_id)
    try:
        postes_demandes.accepter(session, demande, account, libelle=data.libelle, code=data.code, alias=data.alias,
                                 commentaire=data.commentaire)
    except (ValueError, PermissionError) as exc:
        raise _erreur(exc) from exc
    session.commit()
    audit(account.username, "poste_demande_acceptee", target=f"poste_demandes/{demande.id}", detail=f"poste cree : {demande.code_poste_cree}")
    taches.add_task(postes_demandes.envoyer_mail_traitement, demande.id)
    return postes_demandes.vues_validateur(session, [demande], account)[0]


@router.post("/demandes/{demande_id}/refuser", name="refuser_demande_poste")
def refuser(demande_id: int, data: RefusIn, taches: BackgroundTasks, session: Session = Depends(get_session),
            account: Account = Depends(get_current_account)):
    demande = _demande(session, demande_id)
    try:
        postes_demandes.refuser(session, demande, account, data.commentaire)
    except (ValueError, PermissionError) as exc:
        raise _erreur(exc) from exc
    session.commit()
    audit(account.username, "poste_demande_refusee", target=f"poste_demandes/{demande.id}", detail="demande refusee")
    taches.add_task(postes_demandes.envoyer_mail_traitement, demande.id)
    return postes_demandes.vues_validateur(session, [demande], account)[0]


@router.post("/import", name="importer_postes")
def importer(data: ImportIn, session: Session = Depends(get_session), account: Account = Depends(get_current_account)):
    """Import d'une liste de postes : simulation d'abord (rien n'est ecrit), puis import reel du meme fichier (409 s'il a change).

    Creation seulement : une ligne dont le code existe deja est ignoree, jamais un poste n'est modifie ni desactive.
    L'ecran envoie le fichier tel quel (fichier) : le serveur le decode, ce que le navigateur ne sait pas faire pour un CSV
    Windows-1252 d'Excel (il remplacerait les accents par U+FFFD)."""
    if (data.fichier is None) == (data.contenu is None):
        raise HTTPException(422, "Transmettre le fichier (fichier) ou son texte (contenu), l'un des deux")
    encodage = None
    try:
        if data.fichier is not None:
            texte, encodage = postes.texte_du_fichier(data.fichier)
        else:
            texte = data.contenu
        if not data.simulation and data.empreinte != postes.empreinte_import(texte):
            raise HTTPException(409, "Le fichier a changé depuis la simulation : simulez de nouveau")
        rapport = postes.importer(session, texte, data.simulation)
    except postes.PosteInvalide as exc:
        raise HTTPException(422, exc.motif) from exc
    if encodage:
        rapport["encodage"] = encodage
        mention = mention_encodage(encodage)
        if mention:
            rapport["mention_encodage"] = mention
    if data.simulation:
        session.rollback()
        return rapport
    session.commit()
    resume = rapport["resume"]
    audit(account.username, "postes_import", target="postes",
          detail=f"{resume.get('cree', 0)} cree(s), {resume.get('ignore', 0)} ignore(s), {resume.get('refuse', 0)} refuse(s)")
    return rapport


@router.get("", name="liste_postes")
def lister(session: Session = Depends(get_session)):
    """Tous les postes (actifs et desactives), avec le nombre de salaries rattaches (nombre seulement)."""
    compte = postes.salaries_par_code(session)
    rows = sorted(session.exec(select(Poste)).all(), key=lambda p: (postes.cle(p.libelle), p.code))
    return [postes.vue(p, compte.get(p.code, 0)) for p in rows]


@router_lecture.get("", name="postes_fiche")
def postes_fiche(session: Session = Depends(get_session)):
    """Postes pour la fiche salarie : actifs (proposes) et desactives (affiches sur les fiches qui les portent encore)."""
    rows = sorted(session.exec(select(Poste)).all(), key=lambda p: (postes.cle(p.libelle), p.code))
    return [{"code": p.code, "libelle": p.libelle, "alias": list(p.alias or []), "actif": p.actif} for p in rows]


@router.post("", status_code=201, name="creer_poste")
def creer(data: PosteIn, session: Session = Depends(get_session), account: Account = Depends(get_current_account)):
    try:
        poste = postes.creer(session, data.libelle, data.code, data.alias)
    except ValueError as exc:
        raise _erreur(exc) from exc
    session.commit()
    session.refresh(poste)
    audit(account.username, "parametrage", target=f"postes/{poste.id}", detail=f"ajout : {poste.code}")
    return postes.vue(poste, 0)


@router.put("/{poste_id}", name="modifier_poste")
def modifier(poste_id: int, data: PosteMaj, session: Session = Depends(get_session),
             account: Account = Depends(get_current_account)):
    poste = _poste(session, poste_id)
    etait_actif = poste.actif
    try:
        champs = postes.modifier(session, poste, data.libelle, data.alias, data.actif)
    except ValueError as exc:
        raise _erreur(exc) from exc
    session.commit()
    session.refresh(poste)
    if etait_actif != poste.actif:
        audit(account.username, "parametrage", target=f"postes/{poste.id}",
              detail=f"{'reactivation' if poste.actif else 'desactivation'} : {poste.code}")
    autres = [c for c in champs if c != "actif"]
    if autres:
        audit(account.username, "modification", target=f"postes/{poste.id}", detail="champs : " + ", ".join(autres))
    return postes.vue(poste, postes.nombre_salaries(session, poste.code))


@router.put("/{poste_id}/code", name="changer_code_poste")
def changer_code(poste_id: int, data: CodeIn, session: Session = Depends(get_session),
                 account: Account = Depends(get_current_account)):
    """Changement de code : d'abord apercu (nombre de salaries a annoncer), puis confirmation avec ce nombre.

    Les salaries rattaches prennent le nouveau code ; l'ancien reste reconnu comme alias (API, imports, script AD)."""
    poste = _poste(session, poste_id)
    try:
        if data.apercu:
            ch = postes.preparer_changement_code(session, poste, data.code)
            return {"apercu": True, "ancien": ch.ancien, "nouveau": ch.nouveau, "salaries": ch.salaries}
        if data.salaries is None:
            raise postes.PosteInvalide("Confirmation requise : indiquez le nombre de salariés annonce par l'aperçu")
        ch = postes.changer_code(session, poste, data.code, data.salaries)
    except ValueError as exc:
        raise _erreur(exc) from exc
    session.commit()
    session.refresh(poste)
    audit(account.username, "poste_code_change", target=f"postes/{poste.id}",
          detail=f"{ch.ancien} -> {ch.nouveau} ; {ch.salaries} salarie(s) mis a jour ; ancien code garde en alias")
    return {"apercu": False, "ancien": ch.ancien, "nouveau": ch.nouveau, "salaries": ch.salaries,
            "poste": postes.vue(poste, postes.nombre_salaries(session, poste.code))}
