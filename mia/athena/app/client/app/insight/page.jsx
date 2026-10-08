import InsightEmbed from '@/components/InsightEmbed';

// LAN-safe since review 2026-10-08 point 2: the embed is built from the browser's own location (components/InsightEmbed).
export default function InsightPage() {
  return <InsightEmbed />;
}
