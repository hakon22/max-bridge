/** Шаг экрана входа в MAX. Совпадает с полем step в /api/auth/max. */
export enum LoginStepEnum {
  PHONE = 'PHONE',
  CODE = 'CODE',
  PASSWORD = 'PASSWORD',
  IDLE = 'IDLE',
}