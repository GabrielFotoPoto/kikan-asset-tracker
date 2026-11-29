/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Claude, Anthropic).
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with this program.  If not, see <https://www.gnu.org/licenses/>.
 */

import { useEffect, useRef, useState } from "react";
import { Link, NavLink, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { api, endSession, hasSession, setSession } from "./api.js";
import { AuthContext } from "./auth.jsx";
import { NotificationsProvider } from "./components/Notifications.jsx";
import AvisDemandesPoste from "./components/AvisDemandesPoste.jsx";
import { ConfirmProvider } from "./components/ConfirmDialog.jsx";
import { PaletteProvider } from "./components/Palette.jsx";
import NavPrincipale from "./components/NavPrincipale.jsx";
import { CompteursProvider } from "./compteurs.jsx";
import Breadcrumb from "./components/Breadcrumb.jsx";
import ThemeSwitch from "./components/ThemeSwitch.jsx";
import BarreMobile from "./components/BarreMobile.jsx";
import Login from "./pages/Login.jsx";
import ForcePassword from "./pages/ForcePassword.jsx";
import SsoReturn from "./pages/SsoReturn.jsx";
import Comptes from "./pages/Comptes.jsx";
import Dashboard from "./pages/Dashboard.jsx";
import Entites from "./pages/Entites.jsx";
import Users from "./pages/Users.jsx";
import Assets from "./pages/Assets.jsx";
import Assignments from "./pages/Assignments.jsx";
import Besoins from "./pages/Besoins.jsx";
import Policies from "./pages/Policies.jsx";
import Import from "./pages/Import.jsx";
import ResetPassword from "./pages/ResetPassword.jsx";
import Parametres from "./pages/Parametres.jsx";
import Departures from "./pages/Departures.jsx";
import Reports from "./pages/Reports.jsx";
import Rgpd from "./pages/Rgpd.jsx";
import Revues from "./pages/Revues.jsx";
import Acces from "./pages/Acces.jsx";
import AValider from "./pages/AValider.jsx";
import Confirmation from "./pages/Confirmation.jsx";
import Stats from "./pages/Stats.jsx";
import APropos from "./pages/APropos.jsx";
import { useBranding } from "./branding.js";
import { titreDocument } from "./nav.js";
import Previsions from "./pages/Previsions.jsx";
import Renouveler from "./pages/Renouveler.jsx";
import Renouvellements from "./pages/Renouvellements.jsx";
import Audit from "./pages/Audit.jsx";
import Compte from "./pages/Compte.jsx";
import Stockage from "./pages/Stockage.jsx";
import Sauvegarde from "./pages/Sauvegarde.jsx";
import Sign from "./pages/Sign.jsx";
import Arrivant from "./pages/Arrivant.jsx";
import DepartParcours from "./pages/DepartParcours.jsx";
import Tickets from "./pages/Tickets.jsx";
import TicketDetail from "./pages/TicketDetail.jsx";
import MesTickets from "./pages/MesTickets.jsx";
import MonTicketDetail from "./pages/MonTicketDetail.jsx";
import MonMateriel from "./pages/MonMateriel.jsx";

export default function App() {
  const [user, setUser] = useState(null);
  const [checking, setChecking] = useState(true);
  const [portee, setPortee] = useState(null);
  const porteeChargee = useRef(null);
  const icone = useBranding();
  const { pathname } = useLocation();
  const [menuOuvert, setMenuOuvert] = useState(false);
  useEffect(() => { setMenuOuvert(false); }, [pathname]);
  // Page de signature : mode tablette (sans menu, grandes zones tactiles) pour faire signer l'employe en face.
  const enSignature = pathname.startsWith("/signer");

  useEffect(() => {
    const onUnauth = () => setUser(null);
    window.addEventListener("kikan-unauth", onUnauth);
    if (hasSession()) {
      api.get("/auth/me")
        .then((a) => {
          porteeChargee.current = a.username;  // la portee arrive avec cette reponse : pas de second appel
          setPortee(a.portee);
          setUser({ username: a.username, role: a.role, mustChange: a.must_change_password });
        })
        .catch(() => setSession(false))
        .finally(() => setChecking(false));
    } else {
      setChecking(false);
    }
    return () => window.removeEventListener("kikan-unauth", onUnauth);
  }, []);

  // Portee effective du compte (relue apres connexion) : bandeau si aucun perimetre n'est defini.
  useEffect(() => {
    if (!user) { setPortee(null); porteeChargee.current = null; return; }
    if (porteeChargee.current === user.username) return;
    api.get("/auth/me").then((a) => setPortee(a.portee)).catch(() => {});
  }, [user?.username]);

  // Titre de l'onglet propre a chaque ecran (historique, onglets multiples, lecteurs d'ecran).
  useEffect(() => {
    document.title = user && !user.mustChange ? titreDocument(pathname) : "Connexion - Kikan";
  }, [pathname, user]);

  const logout = () => { endSession(); setUser(null); };

  if (checking) return null;
  if (!user) {
    if (window.location.pathname === "/sso") return <SsoReturn onLogin={setUser} />;
    if (window.location.pathname === "/reinitialisation") return <ResetPassword />;
    return <Login onLogin={setUser} icone={icone} />;
  }
  if (user.mustChange) {
    return <ForcePassword user={user} onDone={() => setUser({ ...user, mustChange: false })} onLogout={logout} />;
  }

  if (user.role === "demandeur") {
    return (
      <AuthContext.Provider value={{ user }}>
       <NotificationsProvider>
        <ConfirmProvider>
        <div className="layout">
          <a className="skip-link" href="#contenu">Aller au contenu</a>
          <aside className={"sidebar" + (menuOuvert ? " ouvert" : "")}>
            <div className="sidebar-tete">
              <div className="brand">
                <img className="brand-icon" src={icone} alt="" />
                <div>
                  <div className="brand-nom">Kikan</div>
                  <div className="sub">Mon espace salarie</div>
                </div>
              </div>
              <BarreMobile ouvert={menuOuvert} onBasculer={() => setMenuOuvert((o) => !o)} recherche={false} />
            </div>
            <div id="menu-principal" className="sidebar-corps">
              <nav aria-label="Navigation principale">
                <NavLink to="/mes-tickets">Mes tickets</NavLink>
                <NavLink to="/mon-materiel">Mon materiel</NavLink>
                <NavLink to="/compte">Mon compte</NavLink>
              </nav>
              <div className="account">
                <div className="who">{user.username}</div>
                <ThemeSwitch />
                <button className="ghost" onClick={logout}>Se deconnecter</button>
                <NavLink className="about-link" to="/a-propos">A propos</NavLink>
              </div>
            </div>
          </aside>
          <main className="main" id="contenu" tabIndex={-1}>
            <Routes>
              <Route path="/mes-tickets" element={<MesTickets />} />
              <Route path="/mes-tickets/:id" element={<MonTicketDetail />} />
              <Route path="/mon-materiel" element={<MonMateriel />} />
              <Route path="/compte" element={<Compte />} />
              <Route path="/a-propos" element={<APropos />} />
              <Route path="*" element={<Navigate to="/mes-tickets" />} />
            </Routes>
          </main>
        </div>
        </ConfirmProvider>
       </NotificationsProvider>
      </AuthContext.Provider>
    );
  }

  return (
    <AuthContext.Provider value={{ user }}>
     <CompteursProvider role={user.role}>
     <NotificationsProvider>
      <ConfirmProvider>
      <PaletteProvider>
      <div className={enSignature ? "layout mode-signature" : "layout"}>
        <a className="skip-link" href="#contenu">Aller au contenu</a>
        {enSignature && (
          <header className="barre-signature">
            <div className="brand">
              <img className="brand-icon" src={icone} alt="" />
              <strong>Kikan</strong>
            </div>
            <Link to={pathname.startsWith("/signer/restitution") ? "/sorties" : "/remises"}>Quitter</Link>
          </header>
        )}
        <aside className={"sidebar" + (menuOuvert ? " ouvert" : "")}>
          <div className="sidebar-tete">
            <div className="brand">
              <img className="brand-icon" src={icone} alt="" />
              <div>
                <div className="brand-nom">Kikan</div>
                <div className="sub">Suivi des actifs</div>
              </div>
            </div>
            <BarreMobile ouvert={menuOuvert} onBasculer={() => setMenuOuvert((o) => !o)} />
          </div>
          <div id="menu-principal" className="sidebar-corps">
          <NavPrincipale role={user.role} />
          <div className="account">
            <div className="who">{user.username}</div>
            <div className="role">{user.role}</div>
            {user.role !== "informatique" && portee && !portee.vide && (
              <div className="role" title="Perimetre de votre compte">{portee.globale ? "toute l'organisation" : "perimetre limite"}</div>
            )}
            <ThemeSwitch />
            <button className="ghost" onClick={logout}>Se deconnecter</button>
            <NavLink className="about-link" to="/a-propos">A propos</NavLink>
          </div>
          </div>
        </aside>
        <main className="main" id="contenu" tabIndex={-1}>
          {portee?.vide && (
            <div className="card" role="alert">
              <strong>Aucun perimetre n'est defini pour votre compte.</strong>{" "}
              Vous ne voyez aucune donnee : demandez a un administrateur informatique de definir vos entites.
            </div>
          )}
          {(user.role === "rh" || user.role === "informatique") && <AvisDemandesPoste page={pathname} />}
          <Breadcrumb />
          <Routes>
            <Route path="/" element={<Dashboard />} />
            <Route path="/entites" element={<Entites />} />
            <Route path="/utilisateurs" element={<Users />} />
            <Route path="/materiel" element={<Assets />} />
            <Route path="/acces" element={<Acces />} />
            <Route path="/besoins" element={<Besoins />} />
            <Route path="/tickets" element={user.role === "informatique" ? <Tickets /> : <Navigate to="/" />} />
            <Route path="/tickets/:id" element={user.role === "informatique" ? <TicketDetail /> : <Navigate to="/" />} />
            <Route path="/remises" element={<Assignments />} />
            <Route path="/chartes" element={<Policies />} />
            <Route path="/sorties" element={<Departures />} />
            <Route path="/signer/:mode/:id" element={<Sign />} />
            <Route path="/arrivee/:id" element={<Arrivant />} />
            <Route path="/depart/:id" element={<DepartParcours />} />
            <Route path="/rapports" element={<Reports />} />
            <Route path="/statistiques" element={<Stats />} />
            <Route path="/previsions" element={<Previsions />} />
            <Route path="/renouvellements" element={user.role === "informatique" ? <Renouvellements /> : <Navigate to="/" />} />
            <Route path="/renouveler" element={user.role === "informatique" ? <Renouveler /> : <Navigate to="/" />} />
            <Route path="/revues" element={<Revues />} />
            <Route path="/a-valider" element={<AValider />} />
            <Route path="/confirmations/:id" element={<Confirmation />} />
            <Route path="/rgpd" element={user.role === "informatique" ? <Rgpd /> : <Navigate to="/" />} />
            <Route path="/import" element={user.role === "informatique" ? <Import /> : <Navigate to="/" />} />
            <Route path="/parametres" element={user.role === "informatique" ? <Parametres /> : <Navigate to="/" />} />
            <Route path="/comptes" element={user.role === "informatique" ? <Comptes /> : <Navigate to="/" />} />
            <Route path="/stockage" element={<Stockage />} />
            <Route path="/sauvegarde" element={user.role === "informatique" ? <Sauvegarde /> : <Navigate to="/" />} />
            <Route path="/journal" element={<Audit />} />
            <Route path="/compte" element={<Compte />} />
            <Route path="/a-propos" element={<APropos />} />
            <Route path="*" element={<Navigate to="/" />} />
          </Routes>
        </main>
      </div>
      </PaletteProvider>
      </ConfirmProvider>
     </NotificationsProvider>
     </CompteursProvider>
    </AuthContext.Provider>
  );
}
