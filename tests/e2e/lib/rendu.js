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

// Retarde la planification React pour rendre visible une mise a jour de liste apres la fin du traitement.
export async function rendreLent(page) {
  await page.addInitScript(() => {
    const Native = window.MessageChannel;
    window.MessageChannel = class extends Native {
      constructor() {
        super();
        const poster = this.port2.postMessage.bind(this.port2);
        this.port2.postMessage = (message) => setTimeout(() => poster(message), 100);
      }
    };
  });
}
