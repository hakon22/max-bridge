/** Подменяет @/ на файлы src, чтобы node --test видел те же модули, что Vite. */
export async function resolve(specifier, context, nextResolve) {
  if (!specifier.startsWith('@/')) {
    return nextResolve(specifier, context);
  }
  const bare = specifier.slice(2);
  try {
    return await nextResolve(new URL(`../src/${bare}.ts`, import.meta.url).href, context);
  } catch {
    return nextResolve(new URL(`../src/${bare}.tsx`, import.meta.url).href, context);
  }
}
