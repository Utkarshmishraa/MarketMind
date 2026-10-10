export default function DataState({ loading, error, rowCount }) {
  if (loading) {
    return <div className="data-state">Loading live data...</div>;
  }
  if (error) {
    return <div className="data-state error">{error}</div>;
  }
  if (!rowCount) {
    return <div className="data-state">No rows available yet from current feeds.</div>;
  }
  return null;
}
