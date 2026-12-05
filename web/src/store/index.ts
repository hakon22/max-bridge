import { configureStore } from '@reduxjs/toolkit';

import { bridgeApi } from '@/store/api';
import { deskReducer } from '@/store/deskSlice';

export const store = configureStore({
  reducer: {
    desk: deskReducer,
    [bridgeApi.reducerPath]: bridgeApi.reducer,
  },
  middleware: getDefaultMiddleware =>
    getDefaultMiddleware().concat(bridgeApi.middleware),
});

export type RootState = ReturnType<typeof store.getState>;
export type AppDispatch = typeof store.dispatch;
