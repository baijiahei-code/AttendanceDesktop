/**
 * 逻辑层统一出口。
 *
 * 约定：`core/` 里的代码不依赖 ArkUI / Node API，最终整目录拷进鸿蒙工程
 * `entry/src/main/ets/core/` 即可（改 import 路径后零改动）。
 */
export * from './num';
export * from './config';
export * from './model';
export * from './holidays';
export * from './units';
export * from './minwage.data';
export * from './paycatalog';
// model.ts 与 paycatalog.ts 同名导出，显式指定以消除 export * 歧义（TS2308）
export { PAYITEM_DEFAULT_NAME } from './paycatalog';
export * from './csv';
export * from './calc';
