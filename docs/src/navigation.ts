export interface NavPage {
  kind: 'page';
  slug: string; // e.g. 'getting-started/installation' or 'testing' for testing/index.md
  en: string;
  it: string;
  icon: string;
}

export interface NavGroup {
  kind: 'group';
  en: string;
  it: string;
  defaultOpen?: boolean;
  items: NavNode[];
}

export type NavNode = NavPage | NavGroup;

export interface NavSection {
  id: string;
  en: string;
  it: string;
  icon: string;
  firstSlug: string;
  items: NavNode[];
}

export const SECTIONS: NavSection[] = [
  {
    id: 'getting-started',
    en: 'Getting started',
    it: 'Per iniziare',
    icon: 'rocket',
    firstSlug: 'getting-started/installation',
    items: [
      { kind: 'page', slug: 'getting-started/installation', en: 'Installation', it: 'Installazione', icon: 'download' },
      { kind: 'page', slug: 'getting-started/first-project', en: 'Your first project', it: 'Il primo progetto', icon: 'rocket' },
      { kind: 'page', slug: 'getting-started/how-it-works', en: 'How Remige is used', it: 'Come si usa Remige', icon: 'compass' },
      { kind: 'page', slug: 'getting-started/configuration', en: 'Configuration', it: 'Configurazione', icon: 'sliders' },
      { kind: 'page', slug: 'getting-started/structure', en: 'Project structure', it: 'Struttura del progetto', icon: 'folder' },
      { kind: 'page', slug: 'testing', en: 'Testing an application', it: "Testare un'applicazione", icon: 'flask' },
      { kind: 'page', slug: 'getting-started/deployment', en: 'Deployment', it: 'Deploy', icon: 'cloud' },
    ],
  },
  {
    id: 'tutorial',
    en: 'Tutorial',
    it: 'Tutorial',
    icon: 'book',
    firstSlug: 'tutorial',
    items: [
      { kind: 'page', slug: 'tutorial', en: 'What we build', it: 'Cosa costruiamo', icon: 'flag' },
      { kind: 'page', slug: 'tutorial/project', en: 'Creating the project', it: 'Creare il progetto', icon: 'folder' },
      { kind: 'page', slug: 'tutorial/database', en: 'The subscribers table', it: 'La tabella degli iscritti', icon: 'table' },
      { kind: 'page', slug: 'tutorial/subscribe', en: 'Subscribing', it: 'Iscriversi', icon: 'userplus' },
      { kind: 'page', slug: 'tutorial/confirm', en: 'Confirming the address', it: "Confermare l'indirizzo", icon: 'check' },
      { kind: 'page', slug: 'tutorial/worker', en: 'Sending from a worker', it: 'Spedire da un worker', icon: 'mail' },
      { kind: 'page', slug: 'tutorial/events', en: 'Reacting to a confirmation', it: 'Reagire a una conferma', icon: 'bolt' },
      { kind: 'page', slug: 'tutorial/schedule', en: 'A weekly summary', it: 'Un riepilogo ogni settimana', icon: 'clock' },
      { kind: 'page', slug: 'tutorial/cache', en: 'Counting the subscribers', it: 'Contare gli iscritti', icon: 'hash' },
      { kind: 'page', slug: 'tutorial/import', en: 'Importing subscribers', it: 'Importare gli iscritti', icon: 'upload' },
      { kind: 'page', slug: 'tutorial/health', en: 'Logs and health checks', it: 'Log e controlli di salute', icon: 'heart' },
      { kind: 'page', slug: 'tutorial/deploy', en: 'Going to production', it: 'In produzione', icon: 'cloud' },
    ],
  },
  {
    id: 'modules',
    en: 'Modules',
    it: 'Moduli',
    icon: 'grid',
    firstSlug: 'digging-deeper/modules',
    items: [
      { kind: 'page', slug: 'digging-deeper/modules', en: 'Included modules', it: 'Moduli inclusi', icon: 'grid' },
      {
        kind: 'group',
        en: 'Running your code',
        it: 'Far partire il codice',
        defaultOpen: true,
        items: [
          { kind: 'page', slug: 'basics/console', en: 'Commands', it: 'Comandi', icon: 'terminal' },
          { kind: 'page', slug: 'basics/web', en: 'Web integration', it: 'Integrazione web', icon: 'globe' },
          { kind: 'page', slug: 'digging-deeper/queues', en: 'Queues and jobs', it: 'Code e job', icon: 'layers' },
          { kind: 'page', slug: 'digging-deeper/scheduling', en: 'Task scheduling', it: 'Attività pianificate', icon: 'clock' },
          { kind: 'page', slug: 'digging-deeper/events', en: 'Events', it: 'Eventi', icon: 'bolt' },
        ],
      },
      {
        kind: 'group',
        en: 'Data',
        it: 'Dati',
        defaultOpen: true,
        items: [
          {
            kind: 'group',
            en: 'Database',
            it: 'Database',
            defaultOpen: false,
            items: [
              { kind: 'page', slug: 'database/getting-started', en: 'Connections and queries', it: 'Connessioni e query', icon: 'db' },
              { kind: 'page', slug: 'database/query-builder', en: 'Query builder', it: 'Query builder', icon: 'search' },
              { kind: 'page', slug: 'database/transactions', en: 'Transactions', it: 'Transazioni', icon: 'swap' },
              { kind: 'page', slug: 'database/schema', en: 'Schema builder', it: 'Schema builder', icon: 'table' },
              { kind: 'page', slug: 'database/migrations', en: 'Migrations', it: 'Migrazioni', icon: 'layers' },
              { kind: 'page', slug: 'database/seeding', en: 'Seeders', it: 'Seeder', icon: 'seed' },
              { kind: 'page', slug: 'database/import-export', en: 'SQL import and export', it: 'Import ed export in SQL', icon: 'upload' },
            ],
          },
          { kind: 'page', slug: 'digging-deeper/cache', en: 'Cache', it: 'Cache', icon: 'box' },
          { kind: 'page', slug: 'digging-deeper/storage', en: 'Storage', it: 'Storage', icon: 'folder' },
        ],
      },
      {
        kind: 'group',
        en: 'Services',
        it: 'Servizi',
        defaultOpen: true,
        items: [
          { kind: 'page', slug: 'digging-deeper/mail', en: 'Mail', it: 'Mail', icon: 'mail' },
          { kind: 'page', slug: 'digging-deeper/logging', en: 'Logging', it: 'Log', icon: 'list' },
          { kind: 'page', slug: 'digging-deeper/security', en: 'Passwords, signing and encryption', it: 'Password, firme e cifratura', icon: 'key' },
          { kind: 'page', slug: 'digging-deeper/health', en: 'Application health', it: "Salute dell'applicazione", icon: 'heart' },
        ],
      },
    ],
  },
  {
    id: 'under-the-hood',
    en: 'Under the hood',
    it: 'Dietro le quinte',
    icon: 'gear',
    firstSlug: 'architecture/lifecycle',
    items: [
      {
        kind: 'group',
        en: 'Concepts',
        it: 'Concetti',
        defaultOpen: true,
        items: [
          { kind: 'page', slug: 'architecture/lifecycle', en: 'Lifecycle', it: 'Ciclo di vita', icon: 'cycle' },
          { kind: 'page', slug: 'architecture/container', en: 'Service container', it: 'Container dei servizi', icon: 'cube' },
          { kind: 'page', slug: 'architecture/providers', en: 'Service providers', it: 'Service provider', icon: 'puzzle' },
          { kind: 'page', slug: 'architecture/scopes', en: 'Scopes and isolation', it: 'Scope e isolamento', icon: 'shield' },
        ],
      },
      {
        kind: 'group',
        en: 'Extending Remige',
        it: 'Estendere Remige',
        defaultOpen: true,
        items: [
          { kind: 'page', slug: 'database/new-database', en: 'Adding a SQL database', it: 'Aggiungere un database SQL', icon: 'db' },
          { kind: 'page', slug: 'database/internals', en: 'Inside the database module', it: "Com'è fatto il modulo database", icon: 'eye' },
        ],
      },
    ],
  },
];

export const EXTRA_PAGES: NavPage[] = [
  { kind: 'page', slug: 'prologue/changelog', en: 'Release notes', it: 'Novità', icon: 'doc' },
  { kind: 'page', slug: 'prologue/contributing', en: 'Contributing', it: 'Contribuire', icon: 'doc' },
];

export interface FlatEntry {
  slug: string;
  sectionId: string;
  crumbsEn: string[];
  crumbsIt: string[];
  en: string;
  it: string;
}

export function flattenNavigation(): FlatEntry[] {
  const result: FlatEntry[] = [];
  function walk(nodes: NavNode[], sectionId: string, crumbsEn: string[], crumbsIt: string[]) {
    for (const node of nodes) {
      if (node.kind === 'page') {
        result.push({
          slug: node.slug,
          sectionId,
          crumbsEn: [...crumbsEn, node.en],
          crumbsIt: [...crumbsIt, node.it],
          en: node.en,
          it: node.it,
        });
      } else {
        walk(node.items, sectionId, [...crumbsEn, node.en], [...crumbsIt, node.it]);
      }
    }
  }
  for (const sec of SECTIONS) {
    walk(sec.items, sec.id, [sec.en], [sec.it]);
  }
  for (const p of EXTRA_PAGES) {
    result.push({
      slug: p.slug,
      sectionId: 'getting-started',
      crumbsEn: ['Remige', p.en],
      crumbsIt: ['Remige', p.it],
      en: p.en,
      it: p.it,
    });
  }
  return result;
}
