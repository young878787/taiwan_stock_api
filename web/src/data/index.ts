/** 資料層的公開介面：其他資料夾一律從這裡取資料（ESLint 禁止直接用 fetch／IndexedDB）。 */
export * from "./account/legacy";
export * from "./account/local_json";
export * from "./account/preferences";
export * from "./account/remembered";
export * from "./adjust";
export * from "./api";
export * from "./cache";
export * from "./columns";
export { ApiError, type HttpOptions } from "./http";
export { decodeKbr, KbrError, MISSING_PRICE, type KbrErrorCode } from "./kbr1";
export * from "./events";
export * from "./loader";
export * from "./outbox";
export type * from "./types/account";
export type * from "./types/market";
export type * from "./types/research";
export type * from "./types/system";
export type * from "./types/user";
