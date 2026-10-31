/** Create page-scoped Learn controls that share the same safe localStorage behavior. */
export function createLearnPreference(key, {enabledValue = 'on', disabledValue = 'off'} = {}) {
  return {
    readLearn(storage) {
      try { return (storage ?? globalThis.localStorage)?.getItem(key) === enabledValue; } catch { return false; }
    },
    writeLearn(on, storage) {
      try { (storage ?? globalThis.localStorage)?.setItem(key, on ? enabledValue : disabledValue); } catch { /* preference only */ }
    },
  };
}
