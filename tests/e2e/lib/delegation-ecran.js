/*
 * Kikan - suivi des actifs et remise de materiel signee
 * Copyright (C) 2026 Gabriel Chollet
 * Developpe avec l'assistance d'une IA (Claude, Anthropic).
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 * Licence GPLv3 (voir LICENSE).
 */

// Etapes de l'ecran "Confier la conversation a un assistant" (issue #486) pour les captures de la documentation : un clic par
// etape, le dernier etat atteint est celui photographie. Elles s'appuient sur les reponses simulees de accessibilite/simulations.js (aucun vrai code n'est jamais genere).
import { couperDelegation } from "../accessibilite/simulations.js";

export async function delegationChoix(page) {
  await page.getByRole("button", { name: "Confier à un assistant" }).click();
  await page.getByRole("group", { name: "Choisissez l'assistant" }).waitFor();
}

export async function delegationCode(page) {
  await delegationChoix(page);
  await page.getByRole("button", { name: "Générer le code" }).click();
  await page.getByLabel("Code de délégation (à coller dans votre assistant)").waitFor();
}

export async function delegationCodeMasque(page) {
  await delegationCode(page);
  await page.getByRole("button", { name: "Masquer le code" }).click();
  await page.getByRole("heading", { name: "Code masqué" }).waitFor();
}

export async function delegationTerminee(page) {
  await page.getByRole("button", { name: "Mettre fin" }).click();
  await page.getByRole("button", { name: "Oui, mettre fin" }).click();
  await page.getByRole("heading", { name: "La délégation a pris fin" }).waitFor();
}

export async function delegationCoupee(page) {
  await page.getByRole("article").waitFor();
  await couperDelegation(page);
  await page.getByRole("heading", { name: "La délégation a été coupée" }).waitFor();
}

export async function delegationRefusee(page) {
  await delegationChoix(page);
  await page.getByRole("button", { name: "Générer le code" }).click();
  await page.getByRole("alert").filter({ hasText: "Cet assistant n'est pas disponible." }).waitFor();
}
