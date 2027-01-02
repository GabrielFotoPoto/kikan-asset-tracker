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
"""Changements EDR en lecture seule sur /v1 : memes propositions que l'ecran, sans aucune decision ni acceptation.

Importe en fin de api_v1.py : la route rejoint le meme routeur, donc le contrat OpenAPI et la garde des jetons. Le droit
edr_changements_lecture est refuse aux jetons assistant (absent des droits de tous les roles), aucune ecriture n'est
ouverte ici. Les genres rendus sont une liste fermee : un genre ajoute a l'ecran (il peut porter d'autres donnees) reste hors
de /v1 tant qu'il n'est pas declare ici.
"""
from collections import Counter
from typing import Literal, get_args

from fastapi import Depends, Query
from pydantic import BaseModel, Field
from sqlmodel import Session

from .. import edr_changements as svc
from ..apitoken import ApiAuth, api_auth
from ..db import get_session
from .api_v1 import (DROIT_INSUFFISANT, LECTURE_503, _auditer_lecture, _droit, _erreurs, _exiger_portee_globale, router)


GenreChangementV1 = Literal["nouvelle_machine", "nom_change", "serie_changee", "rattachement", "serie_double", "plus_vue"]
GENRES_V1 = frozenset(get_args(GenreChangementV1))


class ChangementEdrV1Out(BaseModel):
    """Sans identifiant de la source EDR ni empreinte : ils ne servent qu'a accepter, ce que /v1 ne permet pas."""
    genre: GenreChangementV1
    categorie: svc.CategorieMachine
    etat: svc.EtatNouvelle | None = Field(description="Nouvelle machine seulement")
    nom_hote: str = Field(description="Texte venu de l'EDR, non fiable")
    numero_serie: str | None
    os_nom: str | None
    os_type: str | None
    os_version: str | None
    asset_id: int | None = Field(description="Fiche materiel Kikan concernee")
    identifiant_interne_actuel: str | None
    candidats_asset_ids: list[int] = Field(description="Fiches possibles quand le rattachement est a confirmer")
    avant: str | None
    apres: str | None
    derniere_vue_le: str | None
    jours_absence: int | None
    masquee: bool
    decision: Literal["ignore", "plus_tard"] | None
    jusqu_au: str | None


class ChangementsEdrV1Out(BaseModel):
    source_active: bool
    source_injoignable: bool
    avertissement: str | None
    derniere_lecture_le: str | None
    total: int = Field(description="Nombre de changements apres filtres, toutes pages confondues")
    nb_masquees: int
    compteurs_par_genre: dict[str, int]
    compteurs_par_categorie: dict[str, int]
    limit: int
    offset: int
    propositions: list[ChangementEdrV1Out]


@router.get("/edr/changements", response_model=ChangementsEdrV1Out,
            summary="Lister les changements proposes par l'EDR (lecture tracee)",
            description="Jeton outil a portee globale, droit edr_changements_lecture. Lecture seule : accepter, ignorer ou reporter "
                        "reste a l'ecran.",
            responses=_erreurs({403: DROIT_INSUFFISANT, 422: "Parametre invalide", 503: LECTURE_503}),
            openapi_extra=_droit("edr_changements_lecture"))
def get_changements_edr_v1(genre: GenreChangementV1 | None = None, categorie: svc.CategorieMachine | None = None,
                           inclure_masquees: bool = False, limit: int = Query(100, ge=1, le=500),
                           offset: int = Query(0, ge=0, le=1_000_000), auth: ApiAuth = Depends(api_auth),
                           session: Session = Depends(get_session)):
    auth.need("edr_changements_lecture")
    _exiger_portee_globale(auth)
    ecran = svc.calculer_changements(session, auth.scope, genre_filtre=genre, categorie_filtre=categorie,
                                     inclure_masquees=inclure_masquees, genres_permis=GENRES_V1)
    reponse = ChangementsEdrV1Out(
        **ecran.model_dump(include=set(ChangementsEdrV1Out.model_fields) - {"propositions"}),
        total=ecran.total_propositions,
        compteurs_par_categorie=Counter(p.categorie for p in ecran.propositions),
        limit=limit,
        offset=offset,
        propositions=[p.model_dump(include=set(ChangementEdrV1Out.model_fields))
                      for p in ecran.propositions[offset:offset + limit]],
    )
    _auditer_lecture(auth, "api_edr_changements_lecture", "edr/changements",
                    f"lignes={len(reponse.propositions)} total={reponse.total}")
    return reponse
