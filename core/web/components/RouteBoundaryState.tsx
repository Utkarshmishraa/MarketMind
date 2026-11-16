type RouteBoundaryTone = 'neutral' | 'warning' | 'danger';

const TONE_STYLE: Record<RouteBoundaryTone, { border: string; background: string; accent: string }> = {
  // T-1070: the Desk / Dashboard meaning colours (info, action, critical) from app/globals.css, both themes
  neutral: { border: 'var(--border)', background: 'var(--infoBg)', accent: 'var(--info)' },
  warning: { border: 'var(--actL)', background: 'var(--actBg)', accent: 'var(--act)' },
  danger: { border: 'var(--critL)', background: 'var(--critBg)', accent: 'var(--crit)' },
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
        <div style={{ fontSize: 'var(--f12)', letterSpacing: '0.14em', color: style.accent, textTransform: 'uppercase' }}>{title}</div>
        <div style={{ fontSize: 'var(--f20)', fontWeight: 700, color: 'var(--text)' }}>{message}</div>
        {detail && <div style={{ fontSize: 'var(--f12)', color: 'var(--muted)' }}>{detail}</div>}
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