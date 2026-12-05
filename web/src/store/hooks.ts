import { useDispatch, useSelector } from 'react-redux';

import type { AppDispatch, RootState } from '@/store';
import type { TypedUseSelectorHook } from 'react-redux';

/**
 * Диспетчер с типом этого стора.
 *
 * @returns Диспетчер.
 */
export const useAppDispatch = (): AppDispatch => useDispatch<AppDispatch>();

/** Селектор с типом корня стора. */
export const useAppSelector: TypedUseSelectorHook<RootState> = useSelector;
