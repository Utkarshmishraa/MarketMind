'use client';

import {cloneElement, useId} from 'react';

export default function WarningTooltip({warning, children, className, tooltipClassName}) {
  const id = useId();
  return <span className={className}>
    {cloneElement(children, {'aria-describedby': id})}
    <span id={id} role="tooltip" className={tooltipClassName}>{warning}</span>
  </span>;
}
