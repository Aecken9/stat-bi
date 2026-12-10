// `resolveJsonModule` is not enabled in tsconfig.app.json; this keeps the committed results
// file importable without touching shared config. `results.ts` casts it to its real type.
declare module '*.json' {
  const value: unknown;
  export default value;
}
