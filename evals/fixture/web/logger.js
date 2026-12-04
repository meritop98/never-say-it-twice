// Project logger: use this instead of console.*.
export const logger = {
  debug: (...args) => { if (window.DEBUG) console.debug("[shop]", ...args); },
  error: (...args) => console.error("[shop]", ...args),
};
