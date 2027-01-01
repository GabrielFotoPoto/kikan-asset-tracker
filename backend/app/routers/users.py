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

from collections import Counter
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from ..audit import audit_en_file, audit_scelle, sceller, trace
from ..auth import get_current_account, require_roles, writer_guard
from .. import integration, ordre_verrous, postes, premiere_liaison
from ..catalogs import canonical_service
from ..db import get_session
from ..derniere_activite import avec_derniere_activite
from ..docname import acronyme_defaut, assurer_acronyme, jour_local
from ..models import (
    Account,
    Assignment,
    Besoin,
    EmployeeStatus,
    Entite,
    Role,
    User,
    Service,
    UserApplication,
    UserBase,
)
from ..scope import Scope, require_in_scope, scope_dep, visible_user
from ..rules import CHAMPS_D_ACCES, audit_change, changed_fields, count, detail_champs, refuse_delete, taken
from ..vue_salarie import ROLES_DERNIERE_ACTIVITE, UserListeLu, UserLu, colonnes_liste_salarie, salarie_lu, salaries_listes

class UserSaisie(UserBase):
    """Fiche saisie dans l'interface : champs du salarie et poste (code de la liste fermee, facultatif)."""
    code_poste: str | None = Field(default=None, max_length=100)


def _poste(session: Session, valeur: str | None, actuel: str | None) -> str | None:
    try:
        return postes.code_saisi(session, valeur, actuel)
    except postes.PosteInvalide as exc:
        raise HTTPException(422, postes.MOTIF_POSTE_INCONNU) from exc


router = APIRouter(
    prefix="/users", tags=["users"],
    dependencies=[Depends(writer_guard("rh", "informatique"))],
)


@router.get("", response_model=list[UserListeLu], response_model_exclude_unset=True)
def list_users(
    session: Session = Depends(get_session),
    entite_id: int | None = None,
    statut: EmployeeStatus | None = None,
    premiere_liaison_a_valider: bool = False,
    q: str | None = Query(default=None, include_in_schema=False),
    scope: Scope = Depends(scope_dep),
    account: Account = Depends(get_current_account),
):
    """Salaries du perimetre. La recherche par nom, prenom ou matricule se fait dans le navigateur, sur cette liste deja
    autorisee : le terme ne passe ni dans l'adresse ni dans les journaux d'acces. Un ?q= est refuse plutot qu'ignore, pour
    qu'un ancien client ne recoive pas toute la liste en la croyant filtree (puis la coche en entier).
    Champs renvoyes selon le role : voir app/vue_salarie.py. Le filtre premiere_liaison_a_valider est reserve a l'informatique."""
    if premiere_liaison_a_valider and account.role != Role.informatique:
        raise HTTPException(403, "Droits insuffisants")
    if q is not None:
        raise HTTPException(400, "La recherche de salariés se fait dans le navigateur : le terme ne doit pas figurer dans l'adresse")
    stmt = scope.users(select(*[getattr(User, c) for c in colonnes_liste_salarie(account.role)]))
    if entite_id is not None:
        stmt = stmt.where(User.entite_id == entite_id)
    if statut is not None:
        stmt = stmt.where(User.statut == statut)
    if account.role in ROLES_DERNIERE_ACTIVITE:
        lignes = session.exec(avec_derniere_activite(stmt)).all()
        dates = {x.id: jour_local(x.dernier_evenement) for x in lignes if x.dernier_evenement is not None}
        if account.role != Role.informatique:
            return salaries_listes(lignes, account, dates)
        regle_active = premiere_liaison.regle_active(session)
        liaisons = premiere_liaison.etats(session) if regle_active or premiere_liaison_a_valider else {}
        if premiere_liaison_a_valider:
            lignes = [x for x in lignes if x.id in liaisons and liaisons[x.id].a_valider]
        return salaries_listes(lignes, account, dates, liaisons if regle_active else None)
    return salaries_listes(session.exec(stmt.order_by(User.id)).all(), account)


def _identifiants_libres(session: Session, data: UserSaisie, actuel: User | None = None) -> None:
    """Matricule et e-mail libres (409 sinon), sous le verrou d'unicite. Un e-mail inchange (casse comprise) n'est pas
    controle : une fiche qui partage deja son e-mail avec une autre (doublon ancien) reste modifiable."""
    integration.verrouiller_identifiants(session, [{"email": data.email, "matricule": data.matricule}])
    taken(session, User, User.matricule, data.matricule, actuel.id if actuel else None, "Matricule")
    if actuel is None or (data.email or "").lower() != (actuel.email or "").lower():
        taken(session, User, User.email, data.email, actuel.id if actuel else None, "E-mail")


def _check_entite(session: Session, entite_id: int | None) -> None:
    if entite_id is not None and not session.get(Entite, entite_id):
        raise HTTPException(400, "Entité inconnue")


@router.post("", response_model=User, status_code=201)
def create_user(data: UserSaisie, session: Session = Depends(get_session), scope: Scope = Depends(scope_dep),
                account: Account = Depends(get_current_account)):
    require_in_scope(scope, data.entite_id)
    _identifiants_libres(session, data)
    _check_entite(session, data.entite_id)
    data.service = canonical_service(session, data.service)
    data.code_poste = _poste(session, data.code_poste, None)
    obj = User.model_validate(data)
    assurer_acronyme(obj)
    session.add(obj)
    session.flush()
    audit_en_file(session, account.username, "salarie_creation", target=f"users/{obj.id}")
    session.commit()
    session.refresh(obj)
    return obj


@router.get("/catalogue/services", response_model=list[str], dependencies=[Depends(require_roles("rh", "informatique"))])
def catalogue_services(session: Session = Depends(get_session)):
    """Services actifs (liste de parametrage) pour les menus de saisie. Roles rh et informatique : le role lecture ne
    recoit plus le service des salaries (app/vue_salarie.py) et n'a aucun ecran qui s'en sert (403, moindre privilege)."""
    rows = session.exec(select(Service.nom).where(Service.actif == True)).all()  # noqa: E712
    return sorted(rows, key=str.lower)


@router.get("/{user_id}", response_model=UserLu, response_model_exclude_unset=True)
def get_user(user_id: int, session: Session = Depends(get_session), scope: Scope = Depends(scope_dep),
             account: Account = Depends(get_current_account)):
    return salarie_lu(visible_user(session, scope, user_id), account)


def _garder_les_champs_absents(data: UserSaisie, actuel: User, saisis: set[str] | None = None) -> None:
    """Un champ absent de la requete garde sa valeur en base ; un null explicite (`"email": null`) l'efface.

    GET /users ne renvoie ni l'e-mail ni l'acronyme : un client qui renverrait une ligne
    de cette liste telle quelle ne doit pas effacer ces champs en silence. La protection est cote serveur, pas seulement
    dans le formulaire de l'interface."""
    saisis = set(data.model_fields_set) if saisis is None else saisis   # setattr l'agrandit
    for champ in UserSaisie.model_fields:
        if champ not in saisis:
            setattr(data, champ, getattr(actuel, champ))


@router.put("/{user_id}", response_model=User)
def update_user(
    user_id: int, data: UserSaisie,
    session: Session = Depends(get_session), account: Account = Depends(get_current_account),
    scope: Scope = Depends(scope_dep),
):
    obj = visible_user(session, scope, user_id)
    saisis = set(data.model_fields_set)
    _garder_les_champs_absents(data, obj, saisis)
    require_in_scope(scope, data.entite_id)  # ni sortir un salarie du perimetre, ni y en introduire un hors perimetre
    _identifiants_libres(session, data, obj)
    _check_entite(session, data.entite_id)
    service_lu = obj.service
    if not ordre_verrous.verrouiller_salaries(session, User.id == obj.id):   # avant d'ajouter un service absent de la liste
        raise HTTPException(404, "Utilisateur introuvable")
    session.refresh(obj)
    visible_user(session, scope, user_id)   # la portee est relue apres l'attente
    _garder_les_champs_absents(data, obj, saisis)   # recopies avant l'attente, ils effaceraient l'ecriture d'un autre
    require_in_scope(scope, data.entite_id)
    if obj.service != service_lu:   # renomme pendant l'attente : ecrire la saisie recreerait l'ancien service
        raise HTTPException(409, "Le service de ce salarié vient de changer : rechargez la fiche")
    data.service = canonical_service(session, data.service)
    data.code_poste = _poste(session, data.code_poste, obj.code_poste)
    new = data.model_dump()
    new["acronyme"] = new["acronyme"] or obj.acronyme or acronyme_defaut(data.prenom, data.nom)
    # Le depart passe par la page Sorties (restitution du materiel) ; un salarie sorti n'est pas reactive.
    if new["statut"] != obj.statut:
        if obj.statut == EmployeeStatus.sorti:
            raise HTTPException(409, "Un salarié sorti ne peut pas être réactivé")
        if new["statut"] in (EmployeeStatus.en_depart, EmployeeStatus.sorti):
            raise HTTPException(409, "Le départ se déclare depuis la page Sorties (restitution du matériel)")
    fields = changed_fields(obj, new)
    for key, value in new.items():
        setattr(obj, key, value)
    obj.maj_le = datetime.utcnow()
    session.add(obj)
    donne_un_acces = bool(CHAMPS_D_ACCES.intersection(fields))
    if donne_un_acces:
        audit_scelle(session, account.username, "modification", target=f"users/{obj.id}", detail=detail_champs(fields))
    session.commit()
    session.refresh(obj)
    if not donne_un_acces:
        audit_change(account.username, "users", obj.id, fields)
    return obj


class SuppressionLot(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=500)
    simulation: bool = True   # vrai : ne supprime rien, annonce seulement ce qui serait supprime ou refuse


class PremiereLiaisonLot(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=500)


@router.post("/premiere-liaison", dependencies=[Depends(require_roles("informatique"))])
def autoriser_premiere_liaison(
    data: PremiereLiaisonLot, session: Session = Depends(get_session),
    scope: Scope = Depends(scope_dep), account: Account = Depends(get_current_account),
):
    """Autorise pendant la duree reglee (7 jours par defaut) la premiere connexion par l'annuaire d'une ou plusieurs fiches
    actives, une fois la personne verifiee. Les fiches ignorees sont listees avec leur motif ; les autres sont autorisees et
    tracees ensemble."""
    ids = list(dict.fromkeys(data.ids))
    ordre_verrous.verrouiller_salaries(session, User.id.in_(ids))
    visibles = scope.users(select(User.id).where(User.id.in_(ids)))
    motifs = premiere_liaison.motifs_sans_autorisation(session, User.id.in_(visibles))
    motif_de = {i: motifs[i][0] if i in motifs else "introuvable" for i in ids}
    autorises = [i for i in ids if motif_de[i] is None]
    ignores = [{"id": i, "motif": motif_de[i]} for i in ids if motif_de[i]]
    jusqu_au = premiere_liaison.autoriser(session, autorises) if autorises else None
    if autorises:   # meme transaction : aucune autorisation sans sa trace
        sceller(session, [trace(account.username, "premiere_liaison_autorisee", target=f"users/{user_id}",
                                detail=f"jusqu'au {jusqu_au.isoformat()}") for user_id in autorises])
    session.commit()
    return {"nb_autorises": len(autorises), "nb_ignores": len(ignores), "jusqu_au": jusqu_au, "autorises": autorises,
            "ignores": ignores, "ignores_par_motif": Counter(x["motif"] for x in ignores)}


def _usages_user(session: Session, user_id: int) -> dict[str, int]:
    from .. import preparations_service

    return {
        "affectation(s) de matériel": count(session, Assignment, Assignment.user_id == user_id),
        "accès applicatif(s)": count(session, UserApplication, UserApplication.user_id == user_id),
        "besoin(s) de matériel": count(session, Besoin, Besoin.user_id == user_id),
        "préparation(s) à signer": preparations_service.nb_preparations_actives_salarie(session, user_id),
    }


def supprimer_salarie_dans_transaction(session: Session, obj: User) -> int:
    """Supprime un salarie et ses dependances (tickets, compte portail, preparations closes, liens) dans la transaction courante sans commit."""
    from .. import edr_socle, preparations_service, revue_acces, tickets as tickets_svc
    from ..auth import supprimer_compte_salarie

    nb_tkt = tickets_svc.purger_tickets_salarie(session, obj.id)
    supprimer_compte_salarie(session, obj.id)
    revue_acces.effacer_lignes_salaries(session, [obj.id])
    edr_socle.effacer_dernier_utilisateur_salaries(session, [obj.id])
    preparations_service.supprimer_preparations_salarie(session, obj.id)
    integration.retirer_liens(session, "user", obj.id)
    session.flush()
    session.delete(obj)
    session.flush()
    return nb_tkt


@router.post("/suppression-lot", dependencies=[Depends(require_roles("informatique"))])
def delete_users_batch(
    data: SuppressionLot, session: Session = Depends(get_session),
    scope: Scope = Depends(scope_dep), account: Account = Depends(get_current_account),
):
    """Suppression de plusieurs salaries en une fois, avec les memes garde-fous que la suppression unitaire.

    Un salarie ayant un historique (affectations, acces applicatifs, besoins) ou hors du perimetre du compte est refuse
    et liste avec sa raison ; les autres sont supprimes ensemble (une seule validation). En simulation (par defaut), rien
    n'est supprime : la reponse sert de recapitulatif."""
    ids = list(dict.fromkeys(data.ids))
    supprimables: list[User] = []
    refuses: list[dict] = []
    # Verrou des salaries (ordre des identifiants : pas d'interblocage) : une remise ou une restitution simultanee attend,
    # puis l'usage est relu avant de supprimer. Pas de verrou en simulation : l'apercu ne bloque personne.
    stmt = select(User).where(User.id.in_(ids)).order_by(User.id)
    if not data.simulation:
        ordre_verrous.verrouiller_salaries_et_comptes(session, ids)   # comptes avant les confirmations videes avec les tickets
        stmt = stmt.with_for_update()
    locked = {u.id: u for u in session.exec(stmt).all()}
    for user_id in ids:
        obj = locked.get(user_id)
        if not obj or not scope.allows(obj.entite_id):
            refuses.append({"id": user_id, "raison": "Salarié introuvable"})
            continue
        used = [f"{n} {label}" for label, n in _usages_user(session, obj.id).items() if n]
        if used:
            refuses.append({
                "id": user_id,
                "raison": f"Suppression impossible : ce salarié est utilisé(e) par {', '.join(used)}. "
                          "Un salarié avec historique se conserve (statut sorti via la page Sorties) ; "
                          "son effacement définitif relève de la purge RGPD.",
            })
        else:
            supprimables.append(obj)
    supprimes_ids = [o.id for o in supprimables]
    apercu = [
        {"id": o.id, "matricule": o.matricule, "nom": o.nom, "prenom": o.prenom}
        for o in supprimables
    ]
    if not data.simulation:
        from .. import purge as purge_svc
        nb_tkt = 0
        ordre_verrous.verrouiller_tickets_salaries(session, supprimes_ids)
        ordre_verrous.verrouiller_lignes_revue_salaries(session, supprimes_ids)
        for obj in supprimables:
            nb_tkt += supprimer_salarie_dans_transaction(session, obj)
        sceller(session, [trace(account.username, "suppression", target=f"users/{user_id}", detail="suppression en lot")
                          for user_id in supprimes_ids])
        session.commit()
        if nb_tkt:
            purge_svc.deplacer_en_attente(session, account.username)
    return {
        "simulation": data.simulation,
        "supprimes": supprimes_ids,
        "refuses": refuses,
        "apercu": apercu if data.simulation else [],
    }


@router.delete("/{user_id}", status_code=204, dependencies=[Depends(require_roles("informatique"))])
def delete_user(user_id: int, session: Session = Depends(get_session), account: Account = Depends(get_current_account)):
    ordre_verrous.verrouiller_salaries_et_comptes(session, [user_id])   # comptes avant les confirmations videes avec les tickets
    obj = session.exec(select(User).where(User.id == user_id).with_for_update()).first()
    if not obj:
        raise HTTPException(404, "Utilisateur introuvable")
    refuse_delete(
        "ce salarié",
        _usages_user(session, obj.id),
        "Un salarié avec historique se conserve (statut sorti via la page Sorties) ; "
        "son effacement définitif relève de la purge RGPD.",
    )
    from .. import purge as purge_svc
    nb_tkt = supprimer_salarie_dans_transaction(session, obj)
    audit_scelle(session, account.username, "suppression", target=f"users/{user_id}")
    session.commit()
    if nb_tkt:
        purge_svc.deplacer_en_attente(session, "informatique")
