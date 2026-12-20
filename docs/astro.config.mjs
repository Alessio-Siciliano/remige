import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { defineConfig } from 'astro/config';
import starlight from '@astrojs/starlight';
import { fromMarkdown } from 'mdast-util-from-markdown';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(__dirname, '..');
const contentRoot = path.resolve(__dirname, 'src/content/docs');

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

function remarkRemigeCodeAndEnv() {
  return (tree, file) => {
    const version = readRemigeVersion();
    const base = (process.env.ASTRO_BASE ?? '/remige').replace(/\/$/, '');
    const filePath = file?.history?.[0] ? path.resolve(file.history[0]) : '';
    const relFromDocs = filePath.startsWith(contentRoot)
      ? path.relative(contentRoot, filePath).split(path.sep).join('/')
      : '';
    const relDir = relFromDocs ? path.posix.dirname(relFromDocs) : '.';

    function resolveMdLink(url) {
      if (!url || /^(https?:|mailto:|#|\w+:)/.test(url)) return url;
      const [rawPath, hash] = url.split('#');
      if (!rawPath.endsWith('.md')) return url;
      const joined = path.posix.normalize(path.posix.join(relDir === '.' ? '' : relDir, rawPath));
      let slug = joined.replace(/\.md$/, '');
      if (slug === 'index') slug = '';
      else if (slug.endsWith('/index')) slug = slug.slice(0, -'/index'.length);
      const outPath = slug ? `${base}/${slug}/` : `${base}/`;
      return hash ? `${outPath}#${hash}` : outPath;
    }

    function walk(node) {
      if (!node || !Array.isArray(node.children)) return;
      for (let i = 0; i < node.children.length; i++) {
        const child = node.children[i];
        if (child.type === 'html' && child.value.trim() === '<!-- .env.example -->') {
          node.children[i] = {
            type: 'code',
            lang: 'ini',
            meta: 'title=".env.example"',
            value: renderEnvExample(),
            data: {
              hProperties: {
                'data-title': '.env.example',
                'data-language': 'ini',
              },
            },
          };
          continue;
        }
        if (child.type === 'paragraph' && Array.isArray(child.children)) {
          const paraText = child.children.map((c) => c.value ?? '').join('').trim();
          const m = paraText.match(/^(?:--8<--|—8<—)\s+["“](CHANGELOG\.md|CONTRIBUTING\.md)["”]$/);
          if (m) {
            const targetFile = path.join(repoRoot, m[1]);
            const raw = fs.readFileSync(targetFile, 'utf-8').replace(/^# [^\n]+\n+/, '');
            const parsed = fromMarkdown(raw);
            node.children.splice(i, 1, ...parsed.children);
            i--;
            continue;
          }
        }
        if (child.type === 'link' && child.url) {
          child.url = resolveMdLink(child.url);
        }
        if (child.type === 'image' && child.url && child.url.startsWith('../assets/images/')) {
          child.url = `${base}/assets/images/${child.url.replace('../assets/images/', '')}`;
        }
        if (typeof child.value === 'string' && child.value.includes('{{ remige_version }}')) {
          child.value = child.value.replace(/\{\{\s*remige_version\s*\}\}/g, version);
        }
        if (child.type === 'code') {
          const lang = child.lang || 'text';
          const meta = child.meta || '';
          const titleMatch = meta.match(/title="([^"]+)"/);
          const title = titleMatch ? titleMatch[1] : '';
          child.data = child.data || {};
          child.data.hProperties = {
            ...(child.data.hProperties || {}),
            'data-language': lang,
            ...(title ? { 'data-title': title } : {}),
          };
        } else {
          walk(child);
        }
      }
    }
    walk(tree);
  };
}

export default defineConfig({
  site: 'https://alessio-siciliano.github.io',
  base: process.env.ASTRO_BASE ?? '/remige',
  markdown: {
    syntaxHighlight: false,
    remarkPlugins: [remarkRemigeCodeAndEnv],
    rehypePlugins: [
      () => (tree) => {
        function walk(node) {
          if (!node || !Array.isArray(node.children)) return;
          for (const child of node.children) {
            if (child.type === 'element' && /^h[1-6]$/.test(child.tagName) && child.properties?.id) {
              const id = String(child.properties.id);
              const alias = id
                .normalize('NFKD')
                .replace(/[\u0300-\u036f]/g, '')
                .replace(/-+/g, '-')
                .replace(/^-|-$/g, '');
              if (alias && alias !== id) {
                child.children = child.children || [];
                child.children.unshift({
                  type: 'element',
                  tagName: 'span',
                  properties: { id: alias },
                  children: [],
                });
              }
            }
            walk(child);
          }
        }
        walk(tree);
      },
    ],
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
