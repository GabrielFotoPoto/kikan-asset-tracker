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

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link, NavLink, Navigate, matchRoutes, useRoutes, useLocation } from "react-router-dom";
import { api, endSession, hasSession } from "./api.js";
import { AuthContext } from "./auth.jsx";
import AvertissementSession from "./components/AvertissementSession.jsx";
import { NotificationsProvider } from "./components/Notifications.jsx";
import AvisDemandesPoste from "./components/AvisDemandesPoste.jsx";
import { ConfirmProvider } from "./components/ConfirmDialog.jsx";
import { PaletteProvider } from "./components/Palette.jsx";
import NavPrincipale from "./components/NavPrincipale.jsx";
import { CompteursProvider } from "./compteurs.jsx";
import Breadcrumb from "./components/Breadcrumb.jsx";
import BarreLaterale from "./components/charte/BarreLaterale.jsx";
import BarreOutils from "./components/charte/BarreOutils.jsx";
import IconeMenu from "./components/charte/IconeMenu.jsx";
import { validationClavier } from "./raccourcis.js";
import Login from "./pages/Login.jsx";
import ForcePassword from "./pages/ForcePassword.jsx";
import SsoReturn from "./pages/SsoReturn.jsx";
import Comptes from "./pages/Comptes.jsx";
import Dashboard from "./pages/Dashboard.jsx";
import Entites from "./pages/Entites.jsx";
import MachinesVirtuelles from "./pages/MachinesVirtuelles.jsx";
import Users from "./pages/Users.jsx";
import Materiel from "./pages/Materiel.jsx";
import Assignments from "./pages/Assignments.jsx";
import Besoins from "./pages/Besoins.jsx";
import Policies from "./pages/Policies.jsx";
import Import from "./pages/Import.jsx";
import ResetPassword from "./pages/ResetPassword.jsx";
import Parametres from "./pages/Parametres.jsx";
import Departures from "./pages/Departures.jsx";
import RapportsStatistiques from "./pages/RapportsStatistiques.jsx";
import Rgpd from "./pages/Rgpd.jsx";
import AccesRevues from "./pages/AccesRevues.jsx";
import AValider from "./pages/AValider.jsx";
import Confirmation from "./pages/Confirmation.jsx";
import APropos from "./pages/APropos.jsx";
import { useBranding } from "./branding.js";
import PageIntrouvable from "./components/PageIntrouvable.jsx";
import { routeVisible, titreEcran } from "./nav.js";
import { t } from "./i18n.js";
import Renouveler from "./pages/Renouveler.jsx";
import Audit from "./pages/Audit.jsx";
import Compte from "./pages/Compte.jsx";
import StockageSauvegarde from "./pages/StockageSauvegarde.jsx";
import Sign from "./pages/Sign.jsx";
import Arrivant from "./pages/Arrivant.jsx";
import DepartParcours from "./pages/DepartParcours.jsx";
import TicketsVues from "./pages/TicketsVues.jsx";
import TicketsAvis from "./pages/TicketsAvis.jsx";
import FuitesFournisseurs from "./pages/FuitesFournisseurs.jsx";
import Correctifs from "./pages/Correctifs.jsx";
import TicketDetail from "./pages/TicketDetail.jsx";
import MesTickets from "./pages/MesTickets.jsx";
import MonTicketDetail from "./pages/MonTicketDetail.jsx";
import MonMateriel from "./pages/MonMateriel.jsx";

const CLE_ROLE = {
  informatique: "cadre.roles.informatique",
  rh: "cadre.roles.rh",
  lecture: "cadre.roles.lecture",
};
const libelleRole = (role) => (CLE_ROLE[role] ? t(CLE_ROLE[role]) : role);

const ROUTES_PORTAIL = [
  { path: "/", element: <Navigate to="/mes-tickets" replace /> },
  { path: "/mes-tickets", element: <MesTickets /> },
  { path: "/mes-tickets/:id", element: <MonTicketDetail /> },
  { path: "/mon-materiel", element: <MonMateriel /> },
  { path: "/compte", element: <Compte /> },
  { path: "/a-propos", element: <APropos /> },
];

const ROUTES_GESTION = [
  { path: "/", element: <Dashboard /> },
  { path: "/entites", element: <Entites /> },
  { path: "/utilisateurs", element: <Users /> },
  { path: "/materiel", element: <Materiel /> },
  { path: "/acces", element: <AccesRevues /> },
  { path: "/besoins", element: <Besoins /> },
  { path: "/machines-virtuelles", element: <MachinesVirtuelles /> },
  { path: "/tickets", element: <TicketsVues /> },
  { path: "/tickets/:id", element: <TicketDetail /> },
  { path: "/vulnerabilites", element: <TicketsAvis /> },
  { path: "/fuites-fournisseurs", element: <FuitesFournisseurs /> },
  { path: "/correctifs", element: <Correctifs /> },
  { path: "/remises", element: <Assignments /> },
  { path: "/chartes", element: <Policies /> },
  { path: "/sorties", element: <Departures /> },
  { path: "/signer/:mode/:id", element: <Sign /> },
  { path: "/arrivee/:id", element: <Arrivant /> },
  { path: "/depart/:id", element: <DepartParcours /> },
  // Page jumelle fusionnee en vue (lot B3) : l'ancienne adresse ouvre la vue Rapports de la page Rapports et statistiques.
  { path: "/rapports", element: <Navigate to="/statistiques?vue=rapports" replace /> },
  { path: "/statistiques", element: <RapportsStatistiques /> },
  // Pages jumelles fusionnees en vues (lot B2) : les anciennes adresses ouvrent la bonne vue de la page Matériel.
  { path: "/renouvellements", element: <Navigate to="/materiel?vue=renouvellements" replace /> },
  { path: "/previsions", element: <Navigate to="/materiel?vue=previsions" replace /> },
  { path: "/changements-edr", element: <Navigate to="/materiel?vue=changements-edr" replace /> },
  { path: "/renouveler", element: <Renouveler /> },
  // Page jumelle fusionnee en vue (lot B4) : l'ancienne adresse ouvre la vue Revue des acces de la page Acces et revues.
  { path: "/revues", element: <Navigate to="/acces?vue=revues" replace /> },
  { path: "/a-valider", element: <AValider /> },
  { path: "/confirmations/:id", element: <Confirmation /> },
  { path: "/rgpd", element: <Rgpd /> },
  { path: "/import", element: <Import /> },
  { path: "/parametres", element: <Parametres /> },
  { path: "/comptes", element: <Comptes /> },
  { path: "/stockage", element: <StockageSauvegarde /> },
  // Page jumelle fusionnee en vue (lot B5) : l'ancienne adresse ouvre la vue Sauvegarde de la page Stockage et sauvegarde.
  { path: "/sauvegarde", element: <Navigate to="/stockage?vue=sauvegarde" replace /> },
  { path: "/journal", element: <Audit /> },
  { path: "/compte", element: <Compte /> },
  { path: "/a-propos", element: <APropos /> },
];

export default function App() {
  const [user, setUser] = useState(null);
  const [checking, setChecking] = useState(true);
  const [portee, setPortee] = useState(null);
  const [deconnexion, setDeconnexion] = useState(false);
  const porteeChargee = useRef(null);
  const deconnexionEnCours = useRef(false);
  const icone = useBranding();
  const { pathname } = useLocation();
  const routes = user?.role === "demandeur" ? ROUTES_PORTAIL : ROUTES_GESTION.filter(({ path }) => routeVisible(path, user?.role));
  const introuvable = !matchRoutes(routes, pathname);
  const ecran = useRoutes([...routes, { path: "*", element: <PageIntrouvable /> }]);
  const [menuOuvert, setMenuOuvert] = useState(false);
  useEffect(() => { setMenuOuvert(false); }, [pathname]);
  // Page de signature : mode tablette (sans menu, grandes zones tactiles) pour faire signer l'employe en face.
  const enSignature = !introuvable && pathname.startsWith("/signer/");

  useEffect(() => {
    const onUnauth = () => {
      if (deconnexionEnCours.current) return;
      setUser(null);
    };
    window.addEventListener("kikan-unauth", onUnauth);
    if (hasSession()) {
      api.get("/auth/me")
        .then((a) => {
          porteeChargee.current = a.username;  // la portee arrive avec cette reponse : pas de second appel
          setPortee(a.portee);
          setUser({ username: a.username, role: a.role, mustChange: a.must_change_password });
        })
        .catch(() => {})  // seul un 401 ferme la session (api.js) : une page quittee ou une erreur passagere la garde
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
    let annule = false;
    api.get("/auth/me").then((a) => { if (!annule) setPortee(a.portee); }).catch(() => {});
    return () => { annule = true; };
  }, [user?.username]);

  // Ctrl Entree valide le formulaire qui a le focus, partout (meme effet que son bouton d'envoi).
  useEffect(() => {
    const surTouche = (e) => {
      const cible = validationClavier(e);
      if (cible) { e.preventDefault(); cible.form.requestSubmit(cible.bouton); }
    };
    window.addEventListener("keydown", surTouche);
    return () => window.removeEventListener("keydown", surTouche);
  }, []);

  // Titre de l'onglet propre a chaque ecran (historique, onglets multiples, lecteurs d'ecran). Pose avant les effets des pages,
  // pour qu'une page qui se declare introuvable apres coup (PageIntrouvable) garde le dernier mot.
  useLayoutEffect(() => {
    document.title = titreEcran(pathname, user, introuvable);
  }, [pathname, user, introuvable]);

  // Attend la reponse de POST /auth/logout (revocation du jeton et suppression du cookie) avant de basculer sur
  // l'ecran de connexion, pour que l'ecran de connexion ne precede pas la revocation. Si le serveur est injoignable ou ne
  // repond pas (endSession borne l'attente), la session locale est quand meme quittee : jamais de bouton bloque.
  const logout = async () => {
    if (deconnexionEnCours.current) return;
    deconnexionEnCours.current = true;
    setDeconnexion(true);
    try {
      await endSession();
    } finally {
      deconnexionEnCours.current = false;
      setDeconnexion(false);
      setUser(null);
    }
  };

  if (checking) return null;
  if (!user) {
    if (window.location.pathname === "/sso") return <SsoReturn onLogin={setUser} />;
    if (window.location.pathname === "/reinitialisation") return <ResetPassword />;
    return <Login onLogin={setUser} icone={icone} />;
  }
  if (user.mustChange) {
    return <ForcePassword user={user} onDone={() => setUser({ ...user, mustChange: false })} onLogout={logout} deconnexion={deconnexion} />;
  }

  if (user.role === "demandeur") {
    return (
      <AuthContext.Provider value={{ user }}>
       <NotificationsProvider>
        <ConfirmProvider>
        <div className="k-app">
          <a className="skip-link" href="#contenu">{t("cadre.app.aller_contenu")}</a>
          <AvertissementSession onDeconnexion={logout} deconnexion={deconnexion} />
          <BarreLaterale icone={icone} sousTitre={t("cadre.app.espace_salarie")} entete ouvert={menuOuvert} onBasculer={() => setMenuOuvert((o) => !o)} onFermer={() => setMenuOuvert(false)}>
            <nav aria-label={t("cadre.app.navigation_principale")}>
              <ul>
                <li><NavLink to="/mes-tickets"><IconeMenu to="/mes-tickets" /><span className="k-libelle-menu">{t("cadre.nav.mes_tickets")}</span></NavLink></li>
                <li><NavLink to="/mon-materiel"><IconeMenu to="/mon-materiel" /><span className="k-libelle-menu">{t("cadre.nav.mon_materiel")}</span></NavLink></li>
                <li><NavLink to="/compte"><IconeMenu to="/compte" /><span className="k-libelle-menu">{t("cadre.nav.mon_compte")}</span></NavLink></li>
              </ul>
            </nav>
            <div className="k-compte">
              <div className="qui">{user.username}</div>
              <button type="button" className="k-btn k-btn-secondaire" onClick={logout} disabled={deconnexion} aria-busy={deconnexion || undefined}>{t("cadre.app.se_deconnecter")}</button>
              <NavLink className="k-compte-lien" to="/a-propos">{t("cadre.app.a_propos")}</NavLink>
            </div>
          </BarreLaterale>
          <div className="k-principal">
          <main className="main" id="contenu" tabIndex={-1}>
            {ecran}
          </main>
          </div>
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
      <div className={enSignature ? "k-app mode-signature" : "k-app"}>
        <a className="skip-link" href="#contenu">{t("cadre.app.aller_contenu")}</a>
          <AvertissementSession onDeconnexion={logout} deconnexion={deconnexion} />
        {enSignature && (
          <header className="barre-signature">
            <div className="brand">
              <img className="brand-icon" src={icone} alt="" />
              <strong>Kikan</strong>
            </div>
            <Link to={pathname.startsWith("/signer/restitution") ? "/sorties" : "/remises"}>{t("cadre.app.quitter")}</Link>
          </header>
        )}
        <BarreLaterale icone={icone} sousTitre={t("cadre.app.suivi_actifs")} ouvert={menuOuvert} onBasculer={() => setMenuOuvert((o) => !o)} onFermer={() => setMenuOuvert(false)}>
          <NavPrincipale role={user.role} introuvable={introuvable} />
          <div className="k-compte">
            <div className="qui">{user.username}</div>
            <div className="role">
              {libelleRole(user.role)}
              {user.role !== "informatique" && portee && !portee.vide && `, ${portee.globale ? t("cadre.app.portee_globale") : t("cadre.app.portee_limitee")}`}
            </div>
            <button type="button" className="k-btn k-btn-secondaire" onClick={logout} disabled={deconnexion} aria-busy={deconnexion || undefined}>{t("cadre.app.se_deconnecter")}</button>
            <NavLink className="k-compte-lien" to="/a-propos">{t("cadre.app.a_propos")}</NavLink>
          </div>
        </BarreLaterale>
        <div className="k-principal">
        <BarreOutils>{!introuvable && <Breadcrumb />}</BarreOutils>
        <main className="main" id="contenu" tabIndex={-1}>
          {portee?.vide && (
            <div className="card" role="alert">
              <strong>{t("cadre.app.sans_perimetre_titre")}</strong>{" "}
              {t("cadre.app.sans_perimetre_texte")}
            </div>
          )}
          {(user.role === "rh" || user.role === "informatique") && <AvisDemandesPoste page={pathname} />}
          {ecran}
        </main>
        </div>
      </div>
      </PaletteProvider>
      </ConfirmProvider>
     </NotificationsProvider>
     </CompteursProvider>
    </AuthContext.Provider>
  );
}
