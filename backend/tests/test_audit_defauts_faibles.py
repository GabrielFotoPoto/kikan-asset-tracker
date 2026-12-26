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

"""Tests de non-regression pour les defauts faibles de l'audit de code (F1, F2, F3, F4, F8, F11)."""
import ast
import inspect
import re
import shutil
import subprocess
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from starlette.datastructures import QueryParams
from pydantic import ValidationError
from sqlmodel import Session, SQLModel, create_engine

from app import apitoken
from app.models import Account, ApiToken, AuditLog, RevueAcces, RevueLigne, Role, User
from app.routers import api_v1, audit_log, auth as auth_router, revues, tickets
from app.scope import Scope

MAX_OFFSET = 2_147_483_647
OVER_OFFSET = MAX_OFFSET + 1
HUGE_OFFSET = 99_999_999_999_999_999_999


# --- F1 : plafond offset (0 a 2_147_483_647) sur les routes ecran et /v1 ---

def test_f1_schemas_recherche_plafonnent_offset():
    assert revues.RechercheLignesIn(offset=0).offset == 0
    assert revues.RechercheLignesIn(offset=MAX_OFFSET).offset == MAX_OFFSET
    with pytest.raises(ValidationError):
        revues.RechercheLignesIn(offset=OVER_OFFSET)
    with pytest.raises(ValidationError):
        revues.RechercheLignesIn(offset=HUGE_OFFSET)

    assert tickets.RechercheTicketsIn(offset=0).offset == 0
    assert tickets.RechercheTicketsIn(offset=MAX_OFFSET).offset == MAX_OFFSET
    with pytest.raises(ValidationError):
        tickets.RechercheTicketsIn(offset=OVER_OFFSET)


def test_f1_parametres_offset_routes_ecran_et_v1_bornes():
    """Verifie que toutes les routes (ecran et /v1) ayant un parametre query offset rejettent > 2_147_483_647."""
    cibles = [
        (audit_log.router, "/audit"),
        (tickets.router, "/tickets"),
        (revues.router, "/revues/acces"),
        (api_v1.router, "/v1/assets"),
        (api_v1.router, "/v1/users"),
        (api_v1.router, "/v1/besoins"),
        (api_v1.router, "/v1/remises"),
        (api_v1.router, "/v1/applications"),
        (api_v1.router, "/v1/tickets"),
        (api_v1.router, "/v1/audit"),
        (api_v1.router, "/v1/revues/acces"),
        (api_v1.router, "/v1/revues/{revue_id}/rapport"),
        (api_v1.router, "/v1/rgpd/documents"),
        (api_v1.router, "/v1/comptes"),
        (api_v1.router, "/v1/jetons"),
    ]
    for router, path in cibles:
        route = next((r for r in router.routes if getattr(r, "path", None) == path), None)
        assert route is not None, f"route introuvable : {path}"
        param = next((p for p in route.dependant.query_params if p.name == "offset"), None)
        assert param is not None, f"parametre query offset absent de {path}"
        val, errs = param.validate(MAX_OFFSET, {}, loc=("query", "offset"))
        assert not errs and val == MAX_OFFSET, f"{path} doit accepter {MAX_OFFSET}"
        _, errs_over = param.validate(OVER_OFFSET, {}, loc=("query", "offset"))
        assert errs_over, f"{path} doit rejeter offset={OVER_OFFSET} (422)"
        _, errs_huge = param.validate(HUGE_OFFSET, {}, loc=("query", "offset"))
        assert errs_huge, f"{path} doit rejeter offset={HUGE_OFFSET} (422)"


# --- F2 : echappement des jokers LIKE (% et _) ---

def _sqlite_session():
    from sqlalchemy import event

    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def _on_connect(dbapi_conn, _rec):
        dbapi_conn.create_function(
            "translate", 3,
            lambda s, frm, to: s.translate(str.maketrans(frm, to)) if s is not None else None,
        )

    SQLModel.metadata.create_all(engine)
    return Session(engine)


def test_f2_echappement_jokers_revues_et_audit():
    from app.accents import echapper_like

    assert echapper_like("50%_!test") == "50!%!_!!test"

    with _sqlite_session() as s:
        s.add(AuditLog(actor="admin", action="compte_cree"))
        s.add(AuditLog(actor="admin", action="comptexcree"))
        s.add(AuditLog(actor="admin", action="remise_50%_ok"))
        s.add(AuditLog(actor="admin", action="remise_500_ok"))

        u1 = User(nom="Durand", prenom="Alice", matricule="M50%")
        u2 = User(nom="Martin", prenom="Bob", matricule="M500")
        u3 = User(nom="Petit", prenom="Clea", matricule="MA_B")
        u4 = User(nom="Petit", prenom="Dorian", matricule="MAXB")
        s.add_all([u1, u2, u3, u4])
        s.flush()
        r = RevueAcces(titre="Revue F2", statut="ouverte", cree_par="admin")
        s.add(r)
        s.flush()
        s.add_all([
            RevueLigne(revue_id=r.id, user_id=u1.id, matricule=u1.matricule, application="App 50%", decision="a_traiter"),
            RevueLigne(revue_id=r.id, user_id=u2.id, matricule=u2.matricule, application="App 500", decision="a_traiter"),
            RevueLigne(revue_id=r.id, user_id=u3.id, matricule=u3.matricule, application="Outil_A", decision="a_traiter"),
            RevueLigne(revue_id=r.id, user_id=u4.id, matricule=u4.matricule, application="OutilXA", decision="a_traiter"),
        ])
        s.commit()

        # Journal d'audit : % et _ traites litteralement
        total_pct, lignes_pct = audit_log.lire_journal(
            s, actor=None, action="%", confirme_par=None, confirmees=False, limit=50, offset=0, tri="id", sens="desc"
        )
        assert total_pct == 0 and lignes_pct == []

        total_us, lignes_us = audit_log.lire_journal(
            s, actor=None, action="compte_", confirme_par=None, confirmees=False, limit=50, offset=0, tri="id", sens="desc"
        )
        assert total_us == 1 and [x.action for x in lignes_us] == ["compte_cree"]

        total_50, lignes_50 = audit_log.lire_journal(
            s, actor=None, action="remise_50%", confirme_par=None, confirmees=False, limit=50, offset=0, tri="id", sens="desc"
        )
        assert total_50 == 1 and [x.action for x in lignes_50] == ["remise_50%_ok"]

        # Recherche des lignes de revue : 50% ne doit pas correspondre a 500, ni _ a un caractere quelconque
        t_rev_pct, rows_pct = revues.chercher_lignes(s, Scope(True), r.id, revues.RechercheLignesIn(q="50%"))
        assert t_rev_pct == 1 and [l.application for l, _ in rows_pct] == ["App 50%"]

        t_rev_us, rows_us = revues.chercher_lignes(s, Scope(True), r.id, revues.RechercheLignesIn(q="Outil_A"))
        assert t_rev_us == 1 and [l.application for l, _ in rows_us] == ["Outil_A"]


# --- F3 & F4 : configuration nginx (journaux sans query string, redirection HTTP durcie) ---

def _repo_root() -> Path | None:
    root = Path(__file__).resolve().parents[2]
    return root if (root / "frontend" / "nginx.conf").is_file() else None


def test_f3_nginx_journal_masque_parametres_url():
    root = _repo_root()
    if root is None:
        pytest.skip("execution dans le conteneur backend seul sans frontend/")
    conf = (root / "frontend" / "nginx.conf").read_text(encoding="utf-8")
    m = re.search(r"log_format\s+kikan_sans_query\s+([^;]+);", conf, re.S)
    assert m is not None, "log_format kikan_sans_query absent de frontend/nginx.conf"
    fmt = m.group(1)
    assert "$request " not in fmt and '"$request"' not in fmt, "le format journalise $request complet (query string exposee)"
    assert "$args" not in fmt and "$query_string" not in fmt
    assert "$kikan_uri" in fmt, "le format doit journaliser le chemin sans arguments ($kikan_uri)"
    assert "$http_referer" not in fmt, "Referer brut ne doit pas etre journalise (utiliser $kikan_referer)"
    assert "$kikan_referer" in fmt
    assert conf.count("access_log /var/log/nginx/access.log kikan_sans_query;") >= 2


def test_f4_nginx_redirection_http_sans_injection_host(tmp_path):
    root = _repo_root()
    if root is None:
        pytest.skip("execution dans le conteneur backend seul sans frontend/")
    conf = (root / "frontend" / "nginx.conf").read_text(encoding="utf-8")
    assert "return 301 https://$host:" not in conf, "redirection HTTP fondee sur $host sans validation"
    assert "map $host $kikan_valid_host" in conf
    assert "include /etc/nginx/kikan/http-redirect.conf;" in conf

    compose = (root / "docker-compose.yml").read_text(encoding="utf-8")
    web_section = compose.split("\n  web:\n", 1)[1].split("\n  mailpit:\n", 1)[0]
    assert "KIKAN_PUBLIC_URL" in web_section, "docker-compose.yml doit transmettre KIKAN_PUBLIC_URL au service web"

    script = root / "frontend" / "gen-redirect.sh"
    assert script.is_file(), "frontend/gen-redirect.sh absent"
    sh = shutil.which("sh") or shutil.which("bash")
    if not sh:
        pytest.skip("aucun shell disponible pour executer gen-redirect.sh")

    out_file = tmp_path / "http-redirect.conf"
    # 1. KIKAN_PUBLIC_URL valide -> redirection vers l'origine fixe (ignore Host client)
    res = subprocess.run(
        [sh, str(script)],
        env={"KIKAN_PUBLIC_URL": "https://kikan.exemple.fr/", "KIKAN_HTTPS_PORT": "3443", "KIKAN_REDIRECT_OUT": str(out_file)},
        capture_output=True, text=True, check=False,
    )
    assert res.returncode == 0, res.stderr
    txt = out_file.read_text(encoding="utf-8")
    assert "return 301 https://kikan.exemple.fr$request_uri;" in txt
    assert "$host" not in txt and "$kikan_valid_host" not in txt

    # 2. KIKAN_PUBLIC_URL absente -> validation stricte de $host via $kikan_valid_host
    res2 = subprocess.run(
        [sh, str(script)],
        env={"KIKAN_PUBLIC_URL": "", "KIKAN_HTTPS_PORT": "3543", "KIKAN_REDIRECT_OUT": str(out_file)},
        capture_output=True, text=True, check=False,
    )
    assert res2.returncode == 0, res2.stderr
    txt2 = out_file.read_text(encoding="utf-8")
    assert 'if ($kikan_valid_host = "")' in txt2
    assert "return 400;" in txt2
    assert "return 301 https://$kikan_valid_host:3543$request_uri;" in txt2

    # 3. KIKAN_PUBLIC_URL malveillante (injection nginx) -> refusee, repli sur validation stricte
    res3 = subprocess.run(
        [sh, str(script)],
        env={"KIKAN_PUBLIC_URL": "https://evil.fr; add_header X-Pwn 1", "KIKAN_HTTPS_PORT": "3443", "KIKAN_REDIRECT_OUT": str(out_file)},
        capture_output=True, text=True, check=False,
    )
    assert res3.returncode == 0, res3.stderr
    txt3 = out_file.read_text(encoding="utf-8")
    assert "evil.fr" not in txt3 and "X-Pwn" not in txt3
    assert "return 301 https://$kikan_valid_host:3443$request_uri;" in txt3


# --- F8 : verrou de ligne (SELECT FOR UPDATE) avant incrementation de token_epoch ---

def _calls_account_get_for_update(fn) -> bool:
    tree = ast.parse(inspect.getsource(fn))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get":
            if node.args and isinstance(node.args[0], ast.Name) and node.args[0].id == "Account":
                kws = {kw.arg: kw.value for kw in node.keywords}
                wfu = kws.get("with_for_update")
                pop = kws.get("populate_existing")
                if (isinstance(wfu, ast.Constant) and wfu.value is True
                        and isinstance(pop, ast.Constant) and pop.value is True):
                    return True
    return False


def test_f8_token_epoch_incremente_sous_verrou_for_update():
    for fn in (
        auth_router.change_password,
        auth_router.reset_password,
        auth_router.reset_password_with_token,
        auth_router.unlink_sso,
    ):
        assert _calls_account_get_for_update(fn), (
            f"{fn.__name__} doit verrouiller Account (with_for_update=True, populate_existing=True) avant token_epoch += 1"
        )


# --- F11 : hmac.compare_digest sur la verification du jeton /v1 ---

def test_f11_api_auth_utilise_hmac_compare_digest(monkeypatch):
    raw = apitoken.new_token()
    emp = apitoken.digest(raw)
    tok = ApiToken(
        id=42, nom="Jeton F11", prefixe=raw[:8], token_hash=emp,
        droits="assets_lecture", portee_globale=True, actif=True,
        expire_le=date.today() + timedelta(days=30),
    )

    class _FakeExec:
        def first(self):
            return tok

    class _FakeSession:
        def exec(self, _stmt):
            return _FakeExec()

        def add(self, _obj):
            pass

        def commit(self):
            pass

    appels = []
    real_compare = apitoken.hmac.compare_digest

    def spy_compare(a, b):
        appels.append((a, b))
        return real_compare(a, b)

    monkeypatch.setattr(apitoken.hmac, "compare_digest", spy_compare)
    req = SimpleNamespace(headers={"authorization": f"Bearer {raw}"}, client=SimpleNamespace(host="127.0.0.1"),
                          query_params=QueryParams(), path_params={}, method="GET", scope={})
    auth = apitoken.api_auth(req, session=_FakeSession(), x_kikan_delegation=None)
    assert auth.token.id == 42
    assert len(appels) >= 1, "api_auth doit appeler hmac.compare_digest sur l'empreinte du jeton"

    # Si compare_digest renvoie False, l'acces est refuse (401)
    monkeypatch.setattr(apitoken.hmac, "compare_digest", lambda _a, _b: False)
    with pytest.raises(HTTPException) as exc:
        apitoken.api_auth(req, session=_FakeSession(), x_kikan_delegation=None)
    assert exc.value.status_code == 401
