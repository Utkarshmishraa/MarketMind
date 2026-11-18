// Owner 16 Nov 2026 (Option chain item 9: "has a scroll bar too"): the one rule of an inner scroll box, for the one-design
// guard (tests/ui-one-design.test.js `innerScroll`) and the Option chain's own test. A CSS rule block scrolls inside a
// fixed height when its body sets overflow / overflow-y auto or scroll AND a px / vh / rem / em height or max-height.
// The chain matrix ([data-chain-scroll], its mirrored layout) is the one allowed inner scroll. Pure.

/** How many rule blocks of a stylesheet's source scroll inside a fixed height (the chain matrix's left out). */
export function innerScrollCount(src: unknown): number {
  let n = 0;
  for (const [, selector, body] of String(src).matchAll(/([^{}]*)\{([^{}]*)\}/g)) {
    if (/data-chain-scroll/.test(selector)) continue;
    if (/overflow(?:-y)?\s*:\s*(?:auto|scroll)/.test(body) && /(?:^|[;\s])(?:max-)?height\s*:\s*[\d.]+(?:px|vh|rem|em)\b/.test(body)) n += 1;
  }
  return n;
}
