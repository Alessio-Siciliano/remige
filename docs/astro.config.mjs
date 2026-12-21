import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { defineConfig } from 'astro/config';
import { satteri } from '@astrojs/markdown-satteri';
import starlight from '@astrojs/starlight';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(__dirname, '..');
const contentRoot = path.resolve(__dirname, 'src/content/docs');
const siteBase = (process.env.ASTRO_BASE ?? '/remige').replace(/\/$/, '');

function readRemigeVersion() {
  const initPath = path.join(repoRoot, 'src/remige/__init__.py');
  const m = fs.readFileSync(initPath, 'utf-8').match(/^__version__\s*=\s*"([^"]+)"/m);
  if (!m) throw new Error('Could not find __version__ in src/remige/__init__.py');
  return m[1];
}

function renderEnvExample() {
  const stubPath = path.join(repoRoot, 'src/remige/scaffold/stubs/env.example.stub');
  const template = fs.readFileSync(stubPath, 'utf-8');
  return template
    .replace(/\{\{\s*title\s*\}\}/g, 'Shop')
    .replace(/\{\{\s*database_name\s*\}\}/g, 'shop')
    .trimEnd();
}

// Markdown plugins, for Astro's Sätteri processor. A visitor gets every node of its type.

// `--8<-- "CHANGELOG.md"` alone in a paragraph becomes that file of the repository, minus its title.
const includeRepoFile = {
  name: 'remige-include-repo-file',
  paragraph(node) {
    const text = node.children.map((child) => child.value ?? '').join('').trim();
    // smart punctuation has already turned `--` into `–` and the quotes into curly ones
    const match = text.match(/^[-–—]{1,2}8<[-–—]{1,2}\s+["“”](CHANGELOG\.md|CONTRIBUTING\.md)["“”]$/);
    if (!match) return;
    const raw = fs.readFileSync(path.join(repoRoot, match[1]), 'utf-8').replace(/^# [^\n]+\n+/, '');
    return { raw };
  },
};

// The page's folder, relative to the docs: links like `../modules/mail.md` start from it.
function pageDir(ctx) {
  const filePath = ctx.fileURL ? fileURLToPath(ctx.fileURL) : '';
  if (!filePath.startsWith(contentRoot)) return '';
  const dir = path.posix.dirname(path.relative(contentRoot, filePath).split(path.sep).join('/'));
  return dir === '.' ? '' : dir;
}

// `page.md#anchor` → `/remige/page/#anchor`, as the site serves it.
function resolveMdLink(url, dir) {
  if (!url || /^(https?:|mailto:|#|\w+:)/.test(url)) return url;
  const [rawPath, hash] = url.split('#');
  if (!rawPath.endsWith('.md')) return url;
  let slug = path.posix.normalize(path.posix.join(dir, rawPath)).replace(/\.md$/, '');
  if (slug === 'index') slug = '';
  else if (slug.endsWith('/index')) slug = slug.slice(0, -'/index'.length);
  const outPath = slug ? `${siteBase}/${slug}/` : `${siteBase}/`;
  return hash ? `${outPath}#${hash}` : outPath;
}

// `{{ remige_version }}` → the version in src/remige/__init__.py, in text and code.
function withVersion(node, ctx) {
  if (node.value.includes('{{')) {
    ctx.setProperty(node, 'value', node.value.replace(/\{\{\s*remige_version\s*\}\}/g, readRemigeVersion()));
  }
}

const remigeMarkdown = {
  name: 'remige-markdown',
  text: withVersion,
  inlineCode: withVersion,
  html(node) {
    // `<!-- .env.example -->` becomes the scaffold's .env.example, always up to date
    if (node.value.trim() !== '<!-- .env.example -->') return;
    return {
      type: 'code',
      lang: 'ini',
      meta: 'title=".env.example"',
      value: renderEnvExample(),
      data: { hProperties: { 'data-title': '.env.example', 'data-language': 'ini' } },
    };
  },
  code(node, ctx) {
    withVersion(node, ctx);
    // the language and the title on the <pre>, for the code block's header
    const title = (node.meta ?? '').match(/title="([^"]+)"/)?.[1];
    ctx.setProperty(node, 'data', {
      ...(node.data ?? {}),
      hProperties: {
        ...(node.data?.hProperties ?? {}),
        'data-language': node.lang || 'text',
        ...(title ? { 'data-title': title } : {}),
      },
    });
  },
  link(node, ctx) {
    ctx.setProperty(node, 'url', resolveMdLink(node.url, pageDir(ctx)));
  },
  image(node, ctx) {
    if (node.url.startsWith('../assets/images/')) {
      ctx.setProperty(node, 'url', `${siteBase}/assets/images/${node.url.slice('../assets/images/'.length)}`);
    }
  },
};

// A heading's id without accents too (`perché` → also `perche`), so links typed without them work.
const accentFreeAnchors = {
  name: 'remige-accent-free-anchors',
  element: {
    filter: ['h1', 'h2', 'h3', 'h4', 'h5', 'h6'],
    visit(node, ctx) {
      const id = node.properties?.id;
      if (!id) return;
      const alias = String(id)
        .normalize('NFKD')
        .replace(/[\u0300-\u036f]/g, '')
        .replace(/-+/g, '-')
        .replace(/^-|-$/g, '');
      if (alias && alias !== String(id)) {
        ctx.insertChildAt(node, 0, { type: 'element', tagName: 'span', properties: { id: alias }, children: [] });
      }
    },
  },
};

export default defineConfig({
  site: 'https://alessio-siciliano.github.io',
  base: process.env.ASTRO_BASE ?? '/remige',
  // scoped styles as :where(.astro-…), zero specificity: our styles keep winning over Starlight's (Astro 7's default is attributes)
  scopedStyleStrategy: 'where',
  markdown: {
    syntaxHighlight: false,
    processor: satteri({
      mdastPlugins: [includeRepoFile, remigeMarkdown],
      hastPlugins: [accentFreeAnchors],
    }),
  },
  integrations: [
    starlight({
      title: 'Remige',
      expressiveCode: false,
      defaultLocale: 'root',
      locales: {
        root: {
          label: 'English',
          lang: 'en',
        },
        it: {
          label: 'Italiano',
          lang: 'it',
        },
      },
      components: {
        Head: './src/components/AuroraHead.astro',
        PageFrame: './src/components/AuroraPageFrame.astro',
        TwoColumnContent: './src/components/AuroraPassthrough.astro',
        ContentPanel: './src/components/AuroraPassthrough.astro',
        MarkdownContent: './src/components/AuroraPassthrough.astro',
        PageTitle: './src/components/AuroraEmpty.astro',
        Footer: './src/components/AuroraEmpty.astro',
      },
    }),
  ],
});
