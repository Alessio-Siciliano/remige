import { defineCollection, z } from 'astro:content';
import { docsLoader } from '@astrojs/starlight/loaders';
import { docsSchema } from '@astrojs/starlight/schema';

export const collections = {
  docs: defineCollection({
    loader: docsLoader(),
    schema: docsSchema({
      extend: z.object({
        head_title: z.string().optional(),
        eyebrow: z.string().optional(),
        hero_title: z.string().optional(),
        hero_tagline: z.string().optional(),
        primary_label: z.string().optional(),
        primary_link: z.string().optional(),
        secondary_label: z.string().optional(),
        secondary_link: z.string().optional(),
        install_hint: z.string().optional(),
        hide: z.array(z.string()).optional(),
      }),
    }),
  }),
};
