// T-1473: the shared plain words (lib/plain-words) applied to every text piece of a React node: a string, an array, a
// fragment or an element's children, so an explanation built as JSX reads in words too. Elements keep their props.
import {Children, cloneElement, isValidElement} from 'react';
import {plainText} from '@/lib/plain-words';

export function plainNode(node) {
  if (typeof node === 'string') return plainText(node);
  if (Array.isArray(node)) return Children.map(node, plainNode);
  if (isValidElement(node) && node.props && node.props.children !== undefined) {
    return cloneElement(node, undefined, plainNode(node.props.children));
  }
  return node;
}
