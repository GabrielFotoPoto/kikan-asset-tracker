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
"""Import d'un avis du CERT-FR (etape 3 des correctifs, lot T2) : apercu, creation d'un ticket de correctif, essai d'une
adresse. Service sans route : l'ecran, /v1 et la veille l'appellent.

L'appel sortant passe par certfr.py (netguard et DNS epingle a chaque appel, TLS verifie, ni proxy ni redirection, 10 s,
512 Ko). Il n'a lieu qu'apres la fin de la transaction de l'appelant : ni connexion ni verrou tenus pendant l'attente.
"""
from dataclasses import asdict, dataclass
import json

from fastapi import HTTPException
from sqlmodel import Session, select

from . import anti_flood, certfr, tickets as svc
from .audit import audit
from .certfr_veille import A_VALIDER, TICKET_CREE
from .models import Account, CertfrAvisPropose, Ticket, TicketCorrectif, TicketNature, utcnow

APPELS_PAR_HEURE = 60   # apercus, creations, actualisations et essais d'un meme auteur
REFERENCE_TEST = "CERTFR-2021-ALE-022"   # alerte ancienne et publique, lue pour essayer une adresse
TITRE_TICKET_MAX = 200

REFERENCE_REFUSEE = "Référence CERT-FR invalide : CERTFR-AAAA-AVI-NNNN, CERTFR-AAAA-ALE-NNN ou lien de l'avis. Si un lien est refusé, collez la référence seule."
NATURE_ABSENTE = "Aucune nature de ticket active avec suivi de correctif"
TROP_D_APPELS = "Trop d'appels au CERT-FR : réessayez dans une heure"
ESSAI_INTROUVABLE = "Aucun avis lu à cette adresse : vérifiez que c'est bien celle du CERT-FR"
ESSAI_INJOIGNABLE = "Adresse injoignable depuis le serveur Kikan : vérifiez le nom et l'accès à Internet"
ESSAI_REDIRECTION = "L'adresse du CERT-FR a peut-être changé : ce serveur renvoie vers un autre hôte"
ESSAI_FORMAT = "La réponse de cette adresse n'a pas le format du CERT-FR"
ESSAI_ADRESSE_REFUSEE = "Adresse refusée : ce nom pointe vers une adresse interne ou réservée"
_CODES_FORMAT = (certfr.CODE_TROP_VOLUMINEUX, certfr.CODE_TYPE_NON_JSON, certfr.CODE_JSON_INVALIDE,
                 certfr.CODE_REFERENCE_INCOHERENTE)


@dataclass(frozen=True)
class Preparation:
    """Ce qu'une creation a lu avant sa transaction. copie et erreur sont vides quand l'import est desactive."""

    reference: str
    lien: str
    copie: dict | None
    erreur: str | None


def analyser(session: Session, saisie: str) -> certfr.ReferenceCertFr:
    """Reference ou lien saisi ; 422 sans aucun appel sortant."""
    try:
        return certfr.analyser_reference(saisie, hote=svc.correctif_certfr_hote(session))
    except certfr.ReferenceCertFrInvalideError:
        raise HTTPException(422, REFERENCE_REFUSEE) from None


def avec_source(session: Session, reference: str | None, copie: dict | None) -> dict | None:
    """Copie d'un avis et son lien officiel, reconstruit sur l'adresse reglee au moment de l'affichage."""
    if copie is None or reference is None:
        return None
    return {**copie, "url_source": _lien(session, certfr.analyser_reference(reference))}


def lien_pour(session: Session, ref: certfr.ReferenceCertFr) -> str:
    return certfr.construire_url_page(ref, hote=svc.correctif_certfr_hote(session))


_lien = lien_pour


def _code_echec(exc: certfr.ErreurCertFr) -> str:
    if exc.code == certfr.CODE_REDIRECTION:
        # Sur le meme hote, le CERT-FR renvoie une reference inconnue vers sa page d'erreur.
        return "redirection_hote" if exc.autre_hote else "introuvable"
    if exc.code in _CODES_FORMAT:
        return "format"
    if exc.code in (certfr.CODE_INTROUVABLE, certfr.CODE_ADRESSE_REFUSEE):
        return exc.code
    return "injoignable"


def _telecharger(session: Session, hote: str, reference: str, cle: str) -> tuple[dict | None, str | None]:
    """(copie de l'avis, None) ou (None, code d'echec). Termine la transaction avant l'appel."""
    if not anti_flood.consommer(f"certfr:{cle}", APPELS_PAR_HEURE):
        raise HTTPException(429, TROP_D_APPELS)
    session.commit()
    try:
        avis = certfr.recuperer_avis(reference, hote=hote)
    except certfr.ErreurCertFr as exc:
        return None, _code_echec(exc)
    copie = asdict(avis)
    for cle_hors_copie in ("reference", "type_doc", "url_source"):
        del copie[cle_hors_copie]
    return json.loads(json.dumps(copie)), None


def relire(session: Session, reference: str, *, cle: str) -> tuple[dict | None, str | None]:
    return _telecharger(session, svc.correctif_certfr_hote(session), reference, cle)


def apercu(session: Session, saisie: str, *, cle: str) -> dict:
    """Ce que la creation importerait, sans rien ecrire. Import desactive : aucun appel."""
    ref = analyser(session, saisie)
    lien, actif = _lien(session, ref), svc.correctif_import_certfr(session)
    copie, erreur = relire(session, ref.reference, cle=cle) if actif else (None, None)
    return {"reference": ref.reference, "type": ref.type_doc, "lien": lien, "import_actif": actif,
            "avis": avec_source(session, ref.reference, copie), "erreur": erreur}


def _nature_de_correctif(session: Session) -> TicketNature:
    nature = session.exec(select(TicketNature).where(TicketNature.suivi_correctif, TicketNature.actif)
                          .order_by(TicketNature.ordre, TicketNature.id)).first()
    if nature is None:
        raise HTTPException(409, NATURE_ABSENTE)
    return nature


def verifier_creation(session: Session, saisie: str) -> certfr.ReferenceCertFr:
    """Ce qui refuserait la creation avant tout appel : saisie (422), aucune nature avec suivi (409)."""
    ref = analyser(session, saisie)
    _nature_de_correctif(session)
    return ref


def preparer(session: Session, saisie: str, *, cle: str) -> Preparation:
    """Controles puis lecture de l'avis, avant la transaction de creation."""
    ref = verifier_creation(session, saisie)
    lien = _lien(session, ref)
    copie, erreur = relire(session, ref.reference, cle=cle) if svc.correctif_import_certfr(session) else (None, None)
    return Preparation(ref.reference, lien, copie, erreur)


def proposition_verrouillee(session: Session, reference: str) -> CertfrAvisPropose | None:
    """Avis propose par la veille pour cette reference. Verrouille avant le compteur des tickets : meme ordre pour toute
    creation, a la main comme depuis la veille."""
    return session.exec(select(CertfrAvisPropose).where(CertfrAvisPropose.reference == reference)
                        .with_for_update().execution_options(populate_existing=True)).first()


def rattacher_au_ticket(session: Session, proposition: CertfrAvisPropose, ticket: Ticket, account_id: int | None) -> None:
    proposition.statut, proposition.ticket_id = TICKET_CREE, ticket.id
    proposition.traite_par_account_id, proposition.traite_le = account_id, utcnow()
    session.add(proposition)


def creer_ticket_certfr(session: Session, account: Account | None, preparation: Preparation, *, titre: str | None = None,
                        canal: str = "it", actor_name: str | None = None) -> Ticket:
    """Ticket de la premiere nature active avec suivi, importance non renseignee. Sans commit ni trace : voir tracer_creation.
    Avis non lu : le lien et la reference sont gardes, l'import reste proposable par « Actualiser ». Un avis encore a
    valider dans la veille passe a ticket_cree dans la meme transaction."""
    proposition = proposition_verrouillee(session, preparation.reference)
    copie = preparation.copie
    titre_avis = svc.nettoyer_texte(copie["titre"][:TITRE_TICKET_MAX], TITRE_TICKET_MAX) if copie else None
    ticket = svc.creer_ticket(
        session, account, nature_code=_nature_de_correctif(session).code,
        titre=(titre or "").strip() or titre_avis or f"Avis {preparation.reference}",
        canal=canal, actor_name=actor_name, commit=False,
    )
    correctif = session.get(TicketCorrectif, ticket.id)
    correctif.reference_certfr, correctif.lien = preparation.reference, preparation.lien
    if copie:
        correctif.avis_copie, correctif.avis_copie_le = json.dumps(copie, ensure_ascii=False), utcnow()
    session.add(correctif)
    if proposition is not None and proposition.statut == A_VALIDER:
        rattacher_au_ticket(session, proposition, ticket, account.id if account else None)
    session.flush()
    return ticket


def tracer_creation(actor: str, ticket: Ticket, preparation: Preparation) -> None:
    """Apres le commit."""
    audit(actor, "ticket_creation", target=ticket.reference,
          detail=f"nature={ticket.nature_code} criticite={ticket.criticite} avis={preparation.reference}")
    if preparation.copie:
        audit(actor, "ticket_correctif_avis_import", target=ticket.reference, detail=preparation.reference)


def _refus_essai(erreur: str) -> HTTPException:
    if erreur == "introuvable":
        return HTTPException(422, ESSAI_INTROUVABLE)
    if erreur == "redirection_hote":
        return HTTPException(422, ESSAI_REDIRECTION)
    if erreur == "format":
        return HTTPException(422, ESSAI_FORMAT)
    if erreur == "adresse_refusee":
        return HTTPException(422, ESSAI_ADRESSE_REFUSEE)
    return HTTPException(422, ESSAI_INJOIGNABLE)


def tester_hote(session: Session, hote: str, *, cle: str) -> dict:
    """Lit un avis connu sur l'adresse saisie, sans rien enregistrer ; 422 si la reponse n'est pas celle du CERT-FR."""
    hote = svc.valider_hote_certfr(hote)
    copie, erreur = _telecharger(session, hote, REFERENCE_TEST, cle)
    if copie is not None and "titre" in copie["champs_manquants"]:
        erreur = "format"
    if erreur:
        raise _refus_essai(erreur)
    return {"reference": REFERENCE_TEST, "titre": copie["titre"]}
