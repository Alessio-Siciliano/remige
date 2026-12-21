export interface NavPage {
  kind: 'page';
  slug: string; // e.g. 'getting-started/installation' or 'tutorial' for tutorial/index.md
  en: string;
  it: string;
  icon: string;
}

export interface NavGroup {
  kind: 'group';
  en: string;
  it: string;
  defaultOpen?: boolean;
  items: NavPage[];
}

export type NavNode = NavPage | NavGroup;

export interface NavSection {
  id: string;
  en: string;
  it: string;
  icon: string;
  inTopNav?: boolean;
  firstSlug: string;
  items: NavGroup[];
}

export const SECTIONS: NavSection[] = [
  {
    id: 'getting-started',
    en: 'Getting started',
    it: 'Per iniziare',
    icon: 'rocket',
    inTopNav: true,
    firstSlug: 'getting-started/installation',
    items: [
      {
        kind: 'group',
        en: 'First steps',
        it: 'Primi passi',
        defaultOpen: true,
        items: [
          { kind: 'page', slug: 'getting-started/installation', en: 'Installation', it: 'Installazione', icon: 'download' },
          { kind: 'page', slug: 'getting-started/first-project', en: 'Your first project', it: 'Il primo progetto', icon: 'rocket' },
          { kind: 'page', slug: 'getting-started/how-it-works', en: 'How Remige is used', it: 'Come si usa Remige', icon: 'compass' },
        ],
      },
      {
        kind: 'group',
        en: 'Project & production',
        it: 'Progetto e produzione',
        defaultOpen: true,
        items: [
          { kind: 'page', slug: 'getting-started/configuration', en: 'Configuration', it: 'Configurazione', icon: 'sliders' },
          { kind: 'page', slug: 'getting-started/structure', en: 'Project structure', it: 'Struttura del progetto', icon: 'folder' },
          { kind: 'page', slug: 'getting-started/testing', en: 'Testing an application', it: "Testare un'applicazione", icon: 'flask' },
          { kind: 'page', slug: 'getting-started/deployment', en: 'Deployment', it: 'Deploy', icon: 'cloud' },
        ],
      },
    ],
  },
  {
    id: 'database',
    en: 'Database',
    it: 'Database',
    icon: 'db',
    inTopNav: true,
    firstSlug: 'database/getting-started',
    items: [
      {
        kind: 'group',
        en: 'Queries & transactions',
        it: 'Query e transazioni',
        defaultOpen: true,
        items: [
          { kind: 'page', slug: 'database/getting-started', en: 'Connections and queries', it: 'Connessioni e query', icon: 'db' },
          { kind: 'page', slug: 'database/query-builder', en: 'Query builder', it: 'Query builder', icon: 'search' },
          { kind: 'page', slug: 'database/transactions', en: 'Transactions', it: 'Transazioni', icon: 'swap' },
        ],
      },
      {
        kind: 'group',
        en: 'Schema & migrations',
        it: 'Schema e migrazioni',
        defaultOpen: true,
        items: [
          { kind: 'page', slug: 'database/schema', en: 'Schema builder', it: 'Schema builder', icon: 'table' },
          { kind: 'page', slug: 'database/migrations', en: 'Migrations', it: 'Migrazioni', icon: 'layers' },
          { kind: 'page', slug: 'database/seeding', en: 'Seeders', it: 'Seeder', icon: 'seed' },
          { kind: 'page', slug: 'database/import-export', en: 'SQL import and export', it: 'Import ed export in SQL', icon: 'upload' },
        ],
      },
    ],
  },
  {
    id: 'modules',
    en: 'Modules',
    it: 'Moduli',
    icon: 'grid',
    inTopNav: true,
    firstSlug: 'modules',
    items: [
      {
        kind: 'group',
        en: 'Entry points',
        it: 'Punti di ingresso',
        defaultOpen: true,
        items: [
          { kind: 'page', slug: 'modules', en: 'Included modules', it: 'Moduli inclusi', icon: 'grid' },
          { kind: 'page', slug: 'modules/console', en: 'Commands', it: 'Comandi', icon: 'terminal' },
          { kind: 'page', slug: 'modules/web', en: 'Web integration', it: 'Integrazione web', icon: 'globe' },
        ],
      },
      {
        kind: 'group',
        en: 'Jobs, schedule & events',
        it: 'Job, pianificazione ed eventi',
        defaultOpen: true,
        items: [
          { kind: 'page', slug: 'modules/queues', en: 'Queues and jobs', it: 'Code e job', icon: 'layers' },
          { kind: 'page', slug: 'modules/scheduling', en: 'Task scheduling', it: 'Attività pianificate', icon: 'clock' },
          { kind: 'page', slug: 'modules/events', en: 'Events', it: 'Eventi', icon: 'bolt' },
        ],
      },
      {
        kind: 'group',
        en: 'Services & storage',
        it: 'Servizi e storage',
        defaultOpen: true,
        items: [
          { kind: 'page', slug: 'modules/cache', en: 'Cache', it: 'Cache', icon: 'box' },
          { kind: 'page', slug: 'modules/storage', en: 'Storage', it: 'Storage', icon: 'folder' },
          { kind: 'page', slug: 'modules/archives', en: 'Archives', it: 'Archivi', icon: 'archive' },
          { kind: 'page', slug: 'modules/mail', en: 'Mail', it: 'Mail', icon: 'mail' },
          { kind: 'page', slug: 'modules/logging', en: 'Logging', it: 'Log', icon: 'list' },
          { kind: 'page', slug: 'modules/security', en: 'Passwords, signing and encryption', it: 'Password, firme e cifratura', icon: 'key' },
          { kind: 'page', slug: 'modules/health', en: 'Application health', it: "Salute dell'applicazione", icon: 'heart' },
        ],
      },
    ],
  },
  {
    id: 'under-the-hood',
    en: 'Under the hood',
    it: 'Dietro le quinte',
    icon: 'gear',
    inTopNav: true,
    firstSlug: 'under-the-hood/lifecycle',
    items: [
      {
        kind: 'group',
        en: 'Core concepts',
        it: 'Concetti chiave',
        defaultOpen: true,
        items: [
          { kind: 'page', slug: 'under-the-hood/lifecycle', en: 'Lifecycle', it: 'Ciclo di vita', icon: 'cycle' },
          { kind: 'page', slug: 'under-the-hood/container', en: 'Service container', it: 'Container dei servizi', icon: 'cube' },
          { kind: 'page', slug: 'under-the-hood/providers', en: 'Service providers', it: 'Service provider', icon: 'puzzle' },
          { kind: 'page', slug: 'under-the-hood/scopes', en: 'Scopes and isolation', it: 'Scope e isolamento', icon: 'shield' },
        ],
      },
      {
        kind: 'group',
        en: 'Extending Remige',
        it: 'Estendere Remige',
        defaultOpen: true,
        items: [
          { kind: 'page', slug: 'under-the-hood/new-database', en: 'Adding a SQL database', it: 'Aggiungere un database SQL', icon: 'db' },
          { kind: 'page', slug: 'under-the-hood/database-internals', en: 'Inside the database module', it: "Com'è fatto il modulo database", icon: 'eye' },
        ],
      },
    ],
  },
  {
    id: 'tutorial',
    en: 'Tutorial',
    it: 'Tutorial',
    icon: 'book',
    inTopNav: true,
    firstSlug: 'tutorial',
    items: [
      {
        kind: 'group',
        en: '1. Setup & database',
        it: '1. Setup e database',
        defaultOpen: true,
        items: [
          { kind: 'page', slug: 'tutorial', en: 'What we build', it: 'Cosa costruiamo', icon: 'flag' },
          { kind: 'page', slug: 'tutorial/project', en: 'Creating the project', it: 'Creare il progetto', icon: 'folder' },
          { kind: 'page', slug: 'tutorial/database', en: 'The subscribers table', it: 'La tabella degli iscritti', icon: 'table' },
        ],
      },
      {
        kind: 'group',
        en: '2. Web, jobs & events',
        it: '2. Web, job ed eventi',
        defaultOpen: true,
        items: [
          { kind: 'page', slug: 'tutorial/subscribe', en: 'Subscribing', it: 'Iscriversi', icon: 'userplus' },
          { kind: 'page', slug: 'tutorial/confirm', en: 'Confirming the address', it: "Confermare l'indirizzo", icon: 'check' },
          { kind: 'page', slug: 'tutorial/worker', en: 'Sending from a worker', it: 'Spedire da un worker', icon: 'mail' },
          { kind: 'page', slug: 'tutorial/events', en: 'Reacting to a confirmation', it: 'Reagire a una conferma', icon: 'bolt' },
        ],
      },
      {
        kind: 'group',
        en: '3. Operations & production',
        it: '3. Operatività e produzione',
        defaultOpen: true,
        items: [
          { kind: 'page', slug: 'tutorial/schedule', en: 'A weekly summary', it: 'Un riepilogo ogni settimana', icon: 'clock' },
          { kind: 'page', slug: 'tutorial/cache', en: 'Counting the subscribers', it: 'Contare gli iscritti', icon: 'hash' },
          { kind: 'page', slug: 'tutorial/import', en: 'Importing subscribers', it: 'Importare gli iscritti', icon: 'upload' },
          { kind: 'page', slug: 'tutorial/health', en: 'Logs and health checks', it: 'Log e controlli di salute', icon: 'heart' },
          { kind: 'page', slug: 'tutorial/deploy', en: 'Going to production', it: 'In produzione', icon: 'cloud' },
        ],
      },
    ],
  },
  {
    id: 'project',
    en: 'Project',
    it: 'Progetto',
    icon: 'doc',
    inTopNav: false,
    firstSlug: 'project/changelog',
    items: [
      {
        kind: 'group',
        en: 'Project',
        it: 'Progetto',
        defaultOpen: true,
        items: [
          { kind: 'page', slug: 'project/changelog', en: 'Release notes', it: 'Novità', icon: 'doc' },
          { kind: 'page', slug: 'project/contributing', en: 'Contributing', it: 'Contribuire', icon: 'doc' },
          { kind: 'page', slug: 'project/compatibility', en: 'Versions and compatibility', it: 'Versioni e compatibilità', icon: 'doc' },
          { kind: 'page', slug: 'project/upgrading', en: 'Upgrading Remige', it: 'Aggiornare Remige', icon: 'doc' },
        ],
      },
    ],
  },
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
  for (const sec of SECTIONS) {
    for (const grp of sec.items) {
      for (const page of grp.items) {
        result.push({
          slug: page.slug,
          sectionId: sec.id,
          crumbsEn: [sec.en, grp.en, page.en],
          crumbsIt: [sec.it, grp.it, page.it],
          en: page.en,
          it: page.it,
        });
      }
    }
  }
  return result;
}
