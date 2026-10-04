type RouteBoundaryTone = 'neutral' | 'warning' | 'danger';

const TONE_STYLE: Record<RouteBoundaryTone, { border: string; background: string; accent: string }> = {
  neutral: {
    border: 'rgba(154,181,167,0.20)',
    background: 'rgba(14,26,22,0.92)',
    accent: '#d2e9da',
  },
  warning: {
    border: 'rgba(250,204,21,0.28)',
    background: 'rgba(26,20,8,0.96)',
    accent: '#fbbf24',
  },
  danger: {
    border: 'rgba(248,113,113,0.30)',
    background: 'rgba(31,12,12,0.96)',
    accent: '#fca5a5',
  },
};

type RouteBoundaryStateProps = {
  title: string;
  message: string;
  detail?: string;
  tone?: RouteBoundaryTone;
  actionLabel?: string;
  onAction?: () => void;
};

export default function RouteBoundaryState({
  title,
  message,
  detail,
  tone = 'neutral',
  actionLabel,
  onAction,
}: RouteBoundaryStateProps) {
  const style = TONE_STYLE[tone];

  return (
    <main className="container">
      <section
        className="panel"
        style={{
          borderColor: style.border,
          background: style.background,
          display: 'grid',
          gap: 10,
          padding: 20,
        }}
      >
        <div style={{ fontSize: 12, letterSpacing: '0.14em', color: style.accent, textTransform: 'uppercase' }}>{title}</div>
        <div style={{ fontSize: 18, fontWeight: 700, color: 'var(--text)' }}>{message}</div>
        {detail && <div style={{ fontSize: 12, color: 'var(--muted)' }}>{detail}</div>}
        {actionLabel && onAction && (
          <div>
            <button className="load-btn" onClick={onAction}>
              {actionLabel}
            </button>
          </div>
        )}
      </section>
    </main>
  );
}