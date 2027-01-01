import { splitHighlight } from '@/search';

/**
 * Текст с подсветкой совпадений поиска.
 *
 * @param text - Исходная строка.
 * @param query - Запрос пользователя.
 * @returns Узлы с mark на совпадениях.
 */
export const SearchHighlight = ({
  text,
  query,
}: {
  text: string;
  query: string;
}) => (
  <>
    {splitHighlight(text, query).map((part, index) =>
      part.match ? (
        <mark key={index} className="search-hit">
          {part.text}
        </mark>
      ) : (
        <span key={index}>{part.text}</span>
      ),
    )}
  </>
);
