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

// Tracés SVG 24x24 au trait (strokeWidth 1.7, currentColor) des entrées de la barre latérale (coque principale et portail
// salarié). Module pur sans JSX pour être vérifié directement par node --test (couverture complète de nav.js).
const TICKET = [
  ["path", { d: "M4 7a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v3a2 2 0 0 0 0 4v3a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-3a2 2 0 0 0 0-4z" }],
  ["path", { d: "M13 5v2m0 4v2m0 4v2" }],
];

export const ICONES_MENU = {
  "/": [
    ["path", { d: "M3 11.5 12 4l9 7.5M5.5 10v9.5h13V10M10 19.5v-5h4v5" }],
  ],
  "espace:parc": [
    ["path", { d: "M12 3l8 4v10l-8 4-8-4V7zM4 7l8 4 8-4M12 11v10" }],
  ],
  "espace:personnes": [
    ["circle", { cx: "9", cy: "8", r: "3.2" }],
    ["path", { d: "M3 20c0-3.3 2.7-5.5 6-5.5s6 2.2 6 5.5" }],
    ["circle", { cx: "17.5", cy: "9", r: "2.4" }],
    ["path", { d: "M17 14.2c2.4.2 4 1.9 4 4.8" }],
  ],
  "espace:support": [
    ["circle", { cx: "12", cy: "12", r: "8.5" }],
    ["circle", { cx: "12", cy: "12", r: "3.5" }],
    ["path", { d: "M6 6l3.5 3.5M14.5 14.5 18 18M18 6l-3.5 3.5M9.5 14.5 6 18" }],
  ],
  "espace:cyber": [
    ["path", { d: "M12 3l7 3v5.5c0 4.5-3 7.8-7 9.5-4-1.7-7-5-7-9.5V6z" }],
  ],
  "espace:admin": [
    ["path", { d: "M4 7h9M17 7h3M4 17h3M11 17h9" }],
    ["circle", { cx: "15", cy: "7", r: "2" }],
    ["circle", { cx: "9", cy: "17", r: "2" }],
  ],
  "/a-valider": [
    ["circle", { cx: "12", cy: "12", r: "9" }],
    ["path", { d: "M8.5 12.2l2.3 2.3 4.8-4.8" }],
  ],
  "/tickets": TICKET,
  "/vulnerabilites": [
    ["path", { d: "M12 3l7 3v5.5c0 4.5-3 7.8-7 9.5-4-1.7-7-5-7-9.5V6z" }],
    ["path", { d: "M12 8.5v4.5M12 16h.01" }],
  ],
  "/fuites-fournisseurs": [
    ["path", { d: "M12 3l7 3v5.5c0 4.5-3 7.8-7 9.5-4-1.7-7-5-7-9.5V6z" }],
    ["path", { d: "M12 8.5c1.5 2 2.5 3.3 2.5 4.7a2.5 2.5 0 0 1-5 0c0-1.4 1-2.7 2.5-4.7z" }],
  ],
  "/correctifs": [
    ["path", { d: "M12 3l7 3v5.5c0 4.5-3 7.8-7 9.5-4-1.7-7-5-7-9.5V6z" }],
    ["path", { d: "M9 12.2l2 2 4-4" }],
  ],
  "/materiel": [
    ["rect", { x: "5", y: "5.5", width: "14", height: "10", rx: "1.8" }],
    ["path", { d: "M3 19h18" }],
  ],
  "/machines-virtuelles": [
    ["rect", { x: "4", y: "4", width: "16", height: "7", rx: "1.8" }],
    ["rect", { x: "4", y: "13", width: "16", height: "7", rx: "1.8" }],
    ["path", { d: "M8 7.5h.01M8 16.5h.01" }],
  ],
  "/besoins": [
    ["path", { d: "M9 18h6M10 21h4" }],
    ["path", { d: "M12 3a6 6 0 0 1 4 10.5c-.8.7-1 1.5-1 2.5h-6c0-1-.2-1.8-1-2.5A6 6 0 0 1 12 3z" }],
  ],
  "/utilisateurs": [
    ["circle", { cx: "9", cy: "8", r: "3.2" }],
    ["path", { d: "M3.5 19c.6-3 2.8-4.5 5.5-4.5s4.9 1.5 5.5 4.5" }],
    ["circle", { cx: "17", cy: "9", r: "2.4" }],
    ["path", { d: "M16 14.6c2.3.2 3.9 1.6 4.4 4" }],
  ],
  "/entites": [
    ["path", { d: "M4 21V5a2 2 0 0 1 2-2h7a2 2 0 0 1 2 2v16" }],
    ["path", { d: "M15 9h3a2 2 0 0 1 2 2v10" }],
    ["path", { d: "M8 7h3m-3 4h3m-3 4h3M2 21h20" }],
  ],
  "/acces": [
    ["circle", { cx: "8", cy: "15", r: "4" }],
    ["path", { d: "M10.85 12.15L19 4m-1 1l2 2m-4 1l2 2" }],
  ],
  "/remises": [
    ["path", { d: "M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" }],
    ["path", { d: "M14 3v5h5M8 12h5" }],
    ["path", { d: "M8 17c1.4-1.4 2.8-1.4 4 0s2.6 1.4 4 0" }],
  ],
  "/sorties": [
    ["path", { d: "M14 4H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h8" }],
    ["path", { d: "M10 12h10m-3-3l3 3-3 3" }],
  ],
  "/chartes": [
    ["path", { d: "M6 3h9l4 4v13a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1z" }],
    ["path", { d: "M14 3v5h5M8 12h8M8 16h6" }],
  ],
  "/statistiques": [
    ["path", { d: "M4 20V10m6 10V4m6 16v-7m4 7H2" }],
  ],
  "/rgpd": [
    ["rect", { x: "5", y: "11", width: "14", height: "10", rx: "2" }],
    ["path", { d: "M8 11V7a4 4 0 0 1 8 0v4" }],
    ["circle", { cx: "12", cy: "16", r: "1" }],
  ],
  "/import": [
    ["path", { d: "M12 4v11m-4-4l4 4 4-4" }],
    ["path", { d: "M4 16v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2" }],
  ],
  "/parametres": [
    ["path", { d: "M4 6h10m4 0h2M14 4v4M4 12h4m4 0h8M8 10v4M4 18h12m4 0h0M16 16v4" }],
  ],
  "/comptes": [
    ["rect", { x: "3", y: "5", width: "18", height: "14", rx: "2" }],
    ["circle", { cx: "9", cy: "11", r: "2.2" }],
    ["path", { d: "M6 16c.6-1.6 1.7-2.4 3-2.4s2.4.8 3 2.4M14 10h4m-4 4h3" }],
  ],
  "/stockage": [
    ["rect", { x: "3", y: "4", width: "18", height: "6", rx: "1.5" }],
    ["rect", { x: "3", y: "14", width: "18", height: "6", rx: "1.5" }],
    ["path", { d: "M7 7h.01M7 17h.01" }],
  ],
  "/journal": [
    ["rect", { x: "3", y: "4", width: "18", height: "16", rx: "2" }],
    ["path", { d: "M7 9l3 3-3 3m5 0h5" }],
  ],
  "/compte": [
    ["circle", { cx: "12", cy: "8", r: "3.5" }],
    ["path", { d: "M5 19.5c1-3.4 3.6-5 7-5s6 1.6 7 5" }],
  ],
  "/mes-tickets": TICKET,
  "/mon-materiel": [
    ["rect", { x: "4", y: "5", width: "16", height: "11", rx: "1.5" }],
    ["path", { d: "M2 19h20" }],
  ],
};

export function formesIconeMenu(to) {
  return ICONES_MENU[to] || null;
}

// Normalise un pourcentage entre 0 et 100 (entier) pour la classe CSS .k-arc-N de l'anneau SVG (aucun style en ligne).
export function pourcentageAnneau(pct) {
  const n = Math.round(Number(pct));
  if (!Number.isFinite(n)) return 0;
  return Math.max(0, Math.min(100, n));
}

// Texte masque lu a la suite du libelle : il reprend a l'identique le texte visible du SVG (« 79% »), sinon le nom accessible ne contient pas l'intitule visible (RGAA 6.1).
export function nomAccessibleAnneau(pct) {
  return `, ${pourcentageAnneau(pct)}%`;
}
