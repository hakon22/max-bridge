import { createPortal } from 'react-dom';

/**
 * Лист подтверждения удаления, как в клиенте: у всех или только у себя.
 *
 * @param onDeleteAll - Удалить у всех.
 * @param onDeleteMine - Удалить только у себя.
 * @param onClose - Закрыть лист без удаления.
 * @returns Портал поверх чата.
 */
export const DeleteConfirm = ({
  onDeleteAll,
  onDeleteMine,
  onClose,
}: {
  onDeleteAll: () => void;
  onDeleteMine: () => void;
  onClose: () => void;
}) => {
  return createPortal(
    <div className="delete-sheet-root" role="presentation">
      <button
        type="button"
        className="msg-menu-backdrop"
        aria-label="Закрыть"
        onClick={onClose}
      />
      <div className="delete-sheet" role="dialog" aria-label="Удалить сообщение">
        <p>Удалить сообщение?</p>
        <button
          type="button"
          className="delete-sheet-danger"
          onClick={onDeleteAll}
        >
          Удалить у всех
        </button>
        <button
          type="button"
          className="delete-sheet-danger"
          onClick={onDeleteMine}
        >
          Удалить у себя
        </button>
        <button type="button" onClick={onClose}>
          Отмена
        </button>
      </div>
    </div>,
    document.body,
  );
};
