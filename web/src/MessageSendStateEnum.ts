/** Состояние исходящего пузыря, пока MAX ещё не подтвердил отправку. */
export enum MessageSendStateEnum {
  PENDING = 'PENDING',
  FAILED = 'FAILED',
}
